"""
PRP hubs (prp/prp_ui, appendix B/C of doc/protokolle/prp.md) as UI stations on the radio channel model of
tests/funk_sim.py: real AX.25 UI frames (PID F0) through Medium (half duplex, CSMA, collisions, hidden stations,
noise), foreign traffic of the profile funk_cb_2212, a digipeater that sets the H bit, a forger that sends what the
test gives it. Virtual clock; every hub runs process() every HUB_STEP_S.

    with FunkPrp(['A', 'B'], hoeren='alle', fremd=None, seed=1) as net:
        net.key('A', 'B')
        net.hubs['A'].send_object(net.calls['A'], net.calls['B'], 0, data, 'x.bin', on_done=...)
        net.run_until(lambda: ..., 3600)

Station names A, B, C, D (hubs), R (digi), M (forger). Calls MD<n>xxx, invented.
"""
import os
import random
import shutil
import tempfile
from unittest import mock

from ax25.ax25_l2.ax25dec_enc import AX25Frame
from tests.funk_sim import Clock, ForeignTraffic, Medium, Radio, TICK

CALLS = dict(A='MD1AAA', B='MD2BBB', C='MD3CCC', D='MD4DDD', R='MD7DIG', M='MD6MMM')
HUB_STEP_S = 0.1
KISS = dict(kiss_txd=38, kiss_tail=15, kiss_pers=80, kiss_slot=40)


def ui_raw(frm, to, info, vias=(), h_bits=None):
    f = AX25Frame(dict(from_call_str=frm, to_call_str=to, via_calls=list(vias), axip_add=('', 0)))
    f.ctl_byte.UIcByte()
    f.ctl_byte.cmd = True
    f.pid_byte.text()
    f.payload = bytes(info)
    f.encode_ax25frame()
    for i, h in enumerate(h_bits or ()):
        if h:
            f.digi_check_and_encode(f.via_calls[i].call_str, h_bit_enc=True)
    return bytes(f.data_bytes)


def decode(raw):
    f = AX25Frame()
    f.decode_ax25frame(raw)
    return f


class Digi:
    """ repeats a UI frame whose next via is its call, with the H bit set (as a real digipeater) """

    def __init__(self, net, name):
        self.net, self.name, self.call = net, name, CALLS[name]
        self.repeated = 0

    def rx(self, raw):
        f = decode(raw)
        nxt = next((v for v in f.via_calls if not v.c_bit), None)
        if nxt is None or nxt.call_str != self.call:
            return
        if f.digi_check_and_encode(self.call, h_bit_enc=True):
            self.repeated += 1
            self.net.medium.radios[self.name].send(bytes(f.data_bytes))


class FunkPrp:
    """
    names     hub stations, e.g. ['A', 'B'] or ['A', 'B', 'C', 'D']
    hoeren    'alle' (everybody hears everybody) | 'versteckt' (receivers do not hear each other) |
              'digi' (A and the others hear only the digi R; frames of A go via R)
    loss      noise loss per frame: a number for all links or {('A', 'B'): 0.1, ...} (both directions)
    fremd     None | 'zeitplan' | 'poisson' | 'belegt' (foreign traffic, heard by everybody)
    cfg       prp_cfg for every hub (ui_obj_*), obj_cfg per hub: {'B': {...}}
    """

    def __init__(self, names, hoeren='alle', loss=0.0, fremd=None, seed=1, cfg=None, obj_cfg=None, mode='normal',
                 forger=False):
        self.names = list(names)
        self.calls = {n: CALLS[n] for n in self.names}
        self.clock = Clock()
        self.clock.now = 1000.0
        self.medium = Medium(self.clock, seed=seed)
        self.rng = random.Random(seed * 31 + 5)
        self.dir = tempfile.mkdtemp(prefix='funkprp_')
        self.cfg = dict(dict(ui_enabled=True, ui_obj_enabled=True, ui_obj_mode=mode), **(cfg or {}))
        self.obj_cfg = {n: dict(self.cfg, **((obj_cfg or {}).get(n, {}))) for n in self.names}
        self.mode = mode
        self.handed = []            # (station, sender, name, data, verified, mtime)
        self.notices = []           # (station, code, call, text)
        self.released = []          # (time, station, to, vias, info, quiet_for at release)
        self.drop = None            # drop(src_name, dst_name, raw) -> True: this copy is lost for dst
        self.last_heard = {}        # station -> time a foreign carrier was last heard
        self.hubs = {}
        self.digi = None
        self.vias = {}              # station -> via list for its sends
        self._next_hub = 0.0
        hub_names = list(self.names)
        for n in hub_names:
            self.medium.add(Radio(n, **KISS), self._sink(n))
            self.hubs[n] = self._hub(n)
        if hoeren == 'digi':
            self.digi = Digi(self, 'R')
            self.medium.add(Radio('R', **KISS), self.digi.rx)
            for n in hub_names:
                self._hear(n, 'R', loss)
                self.vias[n] = (CALLS['R'],)
        else:
            for i, x in enumerate(hub_names):
                for y in hub_names[i + 1:]:
                    if hoeren == 'versteckt' and 'A' not in (x, y):
                        continue        # receivers hidden from each other, all hear the sender A
                    self._hear(x, y, loss)
        if forger:
            self.medium.add(Radio('M', **KISS), None)
            for n in hub_names:
                if n != 'A':
                    self.medium.hear('M', n, 0.0, both=False)
        self.foreign = ForeignTraffic(self.medium, fremd, 1.0, seed) if fremd else None
        if self.foreign:
            for s in self.foreign.stations:
                for n in hub_names + (['R'] if self.digi else []):
                    self.medium.hear(self.foreign.names[s], n, 0.02)

    def _hear(self, x, y, loss):
        if isinstance(loss, dict):
            v = loss.get((x, y), loss.get((y, x), 0.0))
        else:
            v = loss
        self.medium.hear(x, y, v)

    def _sink(self, name):
        def sink(raw, _n=name):
            src = self._sender_of(raw)
            if self.drop is not None and self.drop(src, _n, raw):
                return
            conf = decode(raw).get_frame_conf()
            self.hubs[_n].rx(0, conf)
        return sink

    def _sender_of(self, raw):
        for tx in reversed(self.medium.log):
            if tx.raw == raw:
                return tx.sender
        return None

    def _hub(self, name):
        from prp.prp_ui.hub import PRPDatagramHub
        from prp.prp_ui.obj_store import ObjStore
        from prp.prp_ui.ui_sig import UISigStore
        store = UISigStore(os.path.join(self.dir, name + '.json'), clock=self.clock, security=lambda: mock.MagicMock())
        objs = ObjStore(os.path.join(self.dir, name + '_obj'),
                        budget=lambda _n=name: self.obj_cfg[_n].get('ui_obj_store_max', 50 * 1024 * 1024),
                        clock=self.clock)

        def handover(sender, fname, data, verified, mtime, _n=name):
            self.handed.append((_n, sender, fname, bytes(data), verified, mtime))
            return True

        def send_ui(port_id, own, peer, vias, info, _n=name):
            self.released.append((self.clock.now, _n, peer, tuple(vias), bytes(info), self.quiet_for(_n)))
            vias = tuple(vias) or self.vias.get(_n, ())
            self.medium.radios[_n].send(ui_raw(own, peer, info, vias))

        hrng = random.Random(self.rng.random())
        return PRPDatagramHub(store, send_ui, lambda port_id, _n=name: self.quiet_for(_n),
                              enabled=lambda: self.cfg.get('ui_enabled', True),
                              cfg=lambda: {'mode': self.mode}, clock=self.clock, rng=hrng.random,
                              own_calls=lambda _c=CALLS[name]: {_c},
                              obj_cfg=lambda _n=name: self.obj_cfg[_n], obj_store=objs, handover=handover,
                              notice=lambda *a, _n=name: self.notices.append((_n,) + tuple(a)))

    # -- keys and sending
    def key(self, x, y, key=None):
        key = key or bytes(self.rng.getrandbits(8) for _ in range(16))
        self.hubs[x]._store.set_key(self.calls[x], self.calls[y], key)
        self.hubs[y]._store.set_key(self.calls[y], self.calls[x], key)

    def forge(self, frm, to, info, vias=(), h_bits=None):
        """ the forger M puts a UI frame on the air with any source call """
        self.medium.radios['M'].send(ui_raw(frm, to, info, vias, h_bits))

    def replay(self, raw):
        self.medium.radios['M'].send(raw)

    # -- run
    def quiet_for(self, name):
        return self.clock.now - self.last_heard.get(name, -1e9)

    def step(self):
        now = self.clock.now
        self.medium.step()
        if self.foreign:
            self.foreign.step()
        for n in self.names:
            if self.medium.carrier(n, now):
                self.last_heard[n] = now
        if now >= self._next_hub:
            self._next_hub = now + HUB_STEP_S
            for hub in self.hubs.values():
                hub.process()
        self.clock.now += TICK

    def run_until(self, cond, max_s=3600.0):
        end = self.clock.now + max_s
        while not cond():
            if self.clock.now >= end:
                return False
            self.step()
        return True

    def run_for(self, seconds):
        end = self.clock.now + seconds
        while self.clock.now < end:
            self.step()

    # -- what was on the air
    def frames(self, sender=None):
        """ decoded frames on air: (time, sender radio, AX25Frame) """
        out = []
        for tx in self.medium.log:
            if sender is None or tx.sender == sender:
                out.append((tx.start, tx.sender, decode(tx.raw)))
        return out

    def bursts(self, sender):
        """ frames per keying of a radio """
        n = {}
        for tx in self.medium.log:
            if tx.sender == sender:
                n[tx.key_on] = n.get(tx.key_on, 0) + 1
        return n

    def close(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
        return False
