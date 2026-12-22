"""
Radio channel model "funk_cb_2212" for end-to-end tests of two real PoPT link ends on air (order of
DEV-Koordination 22.12., user: "Bedingungen auf Funk simulieren", "Halbduplex mit Kollisionen").

Basis: the anonymised channel profile tests/data/funk_cb_2212.json (numbers only: time, sender number, frame
length, frame type of a 29 min capture on CB, 1200 Bd AFSK). Calls in this module are free inventions (MD<n>xxx).

The model, all on a virtual clock (no threads, no sleeps):
- Shared medium, half duplex. A station that keys its transmitter hears nothing; a frame that reaches it while
  it sends (also during its TXD and tail) is lost for it.
- Air time: TXD once per transmission, then every frame of the burst len * 8 / baud, then the tail. For the
  profile values (1200 Bd, TXD 0.38 s) this gives the measured 0.48 s for 15 byte; 215 byte frames inside a
  burst take the measured 1.5 s.
- Channel access like a KISS TNC: DCD (carrier of a station this one hears, seen only after a detection delay),
  p-persistence and slot time from the port settings (parm_kiss_Pers / parm_kiss_Slot), TXD and tail from
  parm_kiss_TXD / parm_kiss_Tail.
- Collision at the receiver: two transmissions that overlap there (and the receiver hears both) are both lost
  at this receiver. CSMA does not prevent this: same slot, detection delay, TXD window, hidden stations.
- Hearing matrix: not every station hears every other one. Variants: 'alle' (all hear all), 'versteckt' (part of
  the foreign stations is heard by B but not by A and does not hear A: collisions at B that A cannot see),
  'digi' (A and C do not hear each other, a repeater D in the middle hears both).
- Foreign traffic from the profile: the capture's time table played again (looped for longer runs), or Poisson
  with the same rate per foreign station. Foreign frames are UI frames between invented calls, so the stations
  decode them and drop them.
- Peer like the capture: answer delay from the profile (response times minus a channel share), REJ on every
  frame out of sequence (like the WinBox in the capture), extra noise loss per link.

The link ends are real AX25Conn state machines (tests/test_ax25_l2_two_station_sim.SimConn, or AppConn below
with the real application hooks: file transfer, BBS forward, CLI). Not a test module itself.
"""
import importlib
import json
import logging
import os
import random
import time as _time
from collections import deque
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: F401  (import order in PoPT)
from ax25.ax25_l2.ax25dec_enc import AX25Frame
from ax25.ax25_l3 import ax25Connection, ax25_L3_StateTab, ax25RTT
from ax25.ax25_l3.ax25Connection import AX25Conn
from tests.test_ax25_l2_two_station_sim import SimConn

PROFILE_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'data', 'funk_cb_2212.json')
TICK = 0.01
CALL_A, CALL_B, CALL_D = 'MD1AAA', 'MD2BBB', 'MD4DIG'

_PROFILE = None


def profile():
    global _PROFILE
    if _PROFILE is None:
        with open(PROFILE_PATH, encoding='utf-8') as f:
            _PROFILE = json.load(f)
    return _PROFILE


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now

    def time(self):
        return self.now


class TimeProxy:
    """ the module 'time' with the virtual clock for time() and monotonic(); everything else is the real module """

    def __init__(self, clock):
        self._clock = clock

    def time(self):
        return self._clock.now

    def monotonic(self):
        return self._clock.now

    def __getattr__(self, name):
        return getattr(_time, name)


# application modules that read the clock (file transfer, BBS forward): they run on the virtual clock as well
APP_TIME_MODULES = ('ax25.ax25_ft.ax25FileTransfer', 'ax25.ax25_ft.ft_bin', 'ax25.ax25_ft.ft_didadit',
                    'ax25.ax25_ft.ft_yapp', 'ax25.ax25_ft.ft_resume', 'ax25.ax25_ft.ft_rx_guard',
                    'ax25.ax25_ft.ft_ask', 'ax25.ax25_ft.ft_status', 'bbs.bbs_fwd_connection')


# ---------------------------------------------------------------- radio and medium

class Radio:
    """ TNC + transmitter of one station (KISS parameters as the port settings: TXD/Tail in 10 ms,
        persistence 0..255, slot time in 10 ms) """

    def __init__(self, name, baud=1200, kiss_txd=38, kiss_tail=15, kiss_pers=80, kiss_slot=40, dcd_s=0.06):
        self.name = name
        self.baud = baud
        self.txd_s = kiss_txd / 100
        self.tail_s = kiss_tail / 100
        self.persist = (kiss_pers + 1) / 256
        self.slot_s = kiss_slot / 100
        self.dcd_s = dcd_s
        self.queue = deque()
        self.key_on = self.key_off = -1.0
        self.next_try = 0.0

    def send(self, raw: bytes):
        self.queue.append(bytes(raw))

    def airtime(self, raw) -> float:
        return len(raw) * 8 / self.baud

    def keyed(self, t0, t1) -> bool:
        return self.key_on < t1 and t0 < self.key_off


class Tx:
    __slots__ = ('sender', 'raw', 'key_on', 'start', 'end', 'key_off', 'done')

    def __init__(self, sender, raw, key_on, start, end):
        self.sender, self.raw, self.key_on, self.start, self.end = sender, raw, key_on, start, end
        self.key_off = end
        self.done = False


class Medium:
    """ shared half duplex channel; hears[(src, dst)] = noise loss probability (missing = does not hear) """

    def __init__(self, clock, seed=1):
        self.clock = clock
        self.rng = random.Random(seed)
        self.radios = {}
        self.sinks = {}
        self.hears = {}
        self.log = []               # every Tx
        self._recent = []
        self.stats = dict(gesendet=0, zugestellt=0, kollision=0, halbduplex=0, rauschen=0)
        self.lost = []              # (time, receiver, sender, reason)

    def add(self, radio, sink=None):
        self.radios[radio.name] = radio
        self.sinks[radio.name] = sink
        return radio

    def hear(self, src, dst, loss=0.0, both=True):
        self.hears[(src, dst)] = loss
        if both:
            self.hears[(dst, src)] = loss

    def carrier(self, name, now) -> bool:
        for tx in self._recent:
            if tx.sender != name and (tx.sender, name) in self.hears \
                    and tx.key_on + self.radios[name].dcd_s <= now < tx.key_off:
                return True
        return False

    def busy(self, now) -> bool:
        return any(tx.key_on <= now < tx.key_off for tx in self._recent)

    def step(self):
        now = self.clock.now
        keep = []
        for tx in self._recent:
            if not tx.done and tx.end <= now:
                self._finish(tx)
                tx.done = True
            if tx.key_off > now - 10.0:
                keep.append(tx)
        self._recent = keep
        for radio in self.radios.values():
            if not radio.queue or now < radio.key_off or now < radio.next_try:
                continue
            if self.carrier(radio.name, now) or self.rng.random() >= radio.persist:
                radio.next_try = now + radio.slot_s
                continue
            start = now + radio.txd_s
            burst = []
            while radio.queue:
                raw = radio.queue.popleft()
                tx = Tx(radio.name, raw, now, start, start + radio.airtime(raw))
                burst.append(tx)
                start = tx.end
            key_off = start + radio.tail_s
            for tx in burst:
                tx.key_off = key_off
            radio.key_on, radio.key_off = now, key_off
            self.log += burst
            self._recent += burst
            self.stats['gesendet'] += len(burst)

    def _finish(self, tx):
        for (src, dst), loss in self.hears.items():
            if src != tx.sender or self.sinks.get(dst) is None:
                continue                # foreign stations only take part as senders
            reason = None
            if any(o.sender == dst and o.key_on < tx.end and tx.start < o.key_off for o in self._recent):
                reason = 'halbduplex'
            elif any(o.sender not in (tx.sender, dst) and (o.sender, dst) in self.hears
                     and o.key_on < tx.end and tx.start < o.key_off for o in self._recent):
                reason = 'kollision'
            elif loss and self.rng.random() < loss:
                reason = 'rauschen'
            if reason:
                self.stats[reason] += 1
                self.lost.append((self.clock.now, dst, tx.sender, reason))
                continue
            self.stats['zugestellt'] += 1
            self.sinks[dst](tx.raw)

    def airtime_of(self, senders):
        """ keyed time of these senders (TXD + frames + tail, bursts counted once) """
        spans = {}
        for tx in self.log:
            if tx.sender in senders:
                spans[(tx.sender, tx.key_on)] = tx.key_off - tx.key_on
        return sum(spans.values())


# ---------------------------------------------------------------- foreign traffic

def _ui_frame(src, dst, total_len):
    f = AX25Frame(dict(uid=f'{src}:{dst}', from_call_str=src, to_call_str=dst, via_calls=[], axip_add=('', 0),
                       digi_call=''))
    f.ctl_byte.UIcByte()
    f.ctl_byte.cmd = True
    f.pid_byte.text()
    f.payload = b'x' * max(0, total_len - 16)
    f.encode_ax25frame()
    return bytes(f.data_bytes)


class ForeignTraffic:
    """ the other stations on the channel: 'zeitplan' (time table of the capture, looped) or 'poisson' """

    def __init__(self, medium, mode='zeitplan', factor=1.0, seed=1, offset=0.0):
        self.medium = medium
        self.mode = mode
        self.rng = random.Random(seed)
        prof = profile()
        self.duration = prof['dauer_s']
        self.frames = [(t, s, n) for t, s, n, _typ in prof['rahmen']]
        self.stations = sorted({s for _t, s, _n in self.frames})
        self.names = {s: f'MD5F{s:02d}'[:6] for s in self.stations}
        self.start = medium.clock.now - offset
        self._i = 0
        self._loop = 0
        self.factor = factor
        lens = {}
        for _t, s, n in self.frames:
            lens.setdefault(s, []).append(n)
        self._lens = lens
        self._rate = {s: len(v) / self.duration * factor for s, v in lens.items()}
        self._next = {s: self.start + self._exp(s) for s in self.stations}
        self.sent = 0
        for s in self.stations:
            medium.add(Radio(self.names[s]))

    def _exp(self, s):
        return self.rng.expovariate(self._rate[s]) if self._rate[s] else 1e12

    def step(self):
        now = self.medium.clock.now
        if self.mode == 'zeitplan':
            while True:
                t, s, n = self.frames[self._i]
                at = self.start + self._loop * self.duration + t
                if at > now:
                    break
                if self.factor >= 1.0 or self.rng.random() < self.factor:
                    self._send(s, n)
                self._i += 1
                if self._i >= len(self.frames):
                    self._i, self._loop = 0, self._loop + 1
        elif self.mode == 'poisson':
            for s in self.stations:
                while self._next[s] <= now:
                    self._send(s, self.rng.choice(self._lens[s]))
                    self._next[s] += self._exp(s)

    def _send(self, s, n):
        self.medium.radios[self.names[s]].send(_ui_frame(self.names[s], 'MD5ZZZ', n))
        self.sent += 1


# ---------------------------------------------------------------- link ends with the application side

class AppConn(SimConn):
    """ SimConn with the real application hooks of AX25Conn: _process_recv_data (BBS forward, file transfer,
        CLI order), the FT queue and cron, the BBS forward cron, conn_disco with the wait for an empty buffer.
        Replaced: GUI (rx_data collects what the QSO window would show), PRP (passes data through), the CLI is
        given by the test (app_rx / app_cron). """

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.app_bind = None
        self.ft_queue = []
        self.rx_buf_last_data = bytearray()
        self.rx_buf_rawData = bytearray()
        self.link_holder_on = False
        self.app_rx = None
        self.app_cron = None
        self.cli = SimpleNamespace(cli_conn_cleanup=lambda: None)
        self.port_id = 0
        self.via_calls = []
        self.app_tx = bytearray()       # everything the application gave to send_data
        self.app_rx_all = bytearray()   # every received payload byte, before the application hooks

    def _process_recv_data(self, data):
        self.app_rx_all += bytes(data)
        AX25Conn._process_recv_data(self, data)

    _bbsFwd_disc = AX25Conn._bbsFwd_disc
    conn_disco = AX25Conn.conn_disco

    @property
    def get_tx_buff_len(self):
        return len(self.tx_raw)

    @property
    def get_tx_buff(self):
        return bytes(self.tx_raw)

    def _tx_pending_bytes(self):
        """ as AX25Conn._tx_pending_bytes (R41b), but the user data waits in tx_raw here, not in tx_buf_rawData:
            without this a disconnect with a full buffer sees no progress and is cut after DISCO_FLUSH_S """
        return (len(self.tx_raw) + sum(len(data) for _pid, data in self._tx_buf_l3)
                + sum(len(frame.payload) for frame in self.tx_buf_unACK.values()))

    def send_data(self, data, gui_echo=True, file_trans=False, use_prp=False):
        """ the path of AX25Conn.send_data without GUI echo and PRP """
        if self._await_disco:
            return False
        if self.ft_obj is not None and not file_trans:
            return bool(data) and self.ft_obj.send_chat(data)
        if not data:
            return False
        self.tx_raw += bytes(data)
        self.app_tx += bytes(data)
        return True

    def _del_pipe(self):
        pass

    def _prp_rx(self, data):
        return data

    def _send_gui_QSO_rx(self, data):
        self.rx_data += bytes(data)

    def _set_dest_call_fm_data_inp(self, data):
        pass

    def exec_cli(self, inp=b''):
        if self.app_rx is not None:
            self.app_rx(bytes(inp))
        return True

    def _app_cron(self):
        if self._ft_cron():
            return True
        if self._bbsFwd_cron():
            return True
        if self.app_cron is not None:
            self.app_cron()
        return True


# ---------------------------------------------------------------- the stations and the run

class Station:
    """ one link end on the medium: conn (created on SABM for the called side), radio, answer delay """

    def __init__(self, sim, name, call, peer, conn_cls, conn_kw, delay=None, winbox_rej=False):
        self.sim, self.name, self.call, self.peer = sim, name, call, peer
        self.conn_cls, self.conn_kw = conn_cls, conn_kw
        self.conn = None
        self.delay = delay              # callable() -> seconds before the frames of one cron go to the TNC
        self.winbox_rej = winbox_rej
        self.out = deque()              # (release time, raw)
        self.slog = []                  # (time handed to the TNC, conf)
        self.dlog = []                  # (time received, conf)
        self.on_conn = None             # callable(conn) when the conn is made

    def make_conn(self, incoming):
        c = self.conn_cls(self.call, self.peer, incoming=incoming, **self.conn_kw)
        c.own_port.port_typ = 'KISSTCP'
        r = self.sim.medium.radios[self.name]
        c._parm_Kiss_TXD, c._parm_Kiss_Tail = int(r.txd_s * 100), int(r.tail_s * 100)
        c.calc_irtt()
        if incoming:
            c.set_T1()
            c.set_T3()
        self.conn = c
        if self.on_conn:
            self.on_conn(c)
        return c

    def rx(self, raw):
        f = AX25Frame()
        f.decode_ax25frame(raw)
        if f.to_call.call_str != self.call or f.from_call.call_str != self.peer:
            return
        conf = f.get_frame_conf()
        self.dlog.append((self.sim.clock.now, conf))
        if self.conn is None:
            if conf['ctl_flag'] != 'SABM':
                return
            self.make_conn(incoming=True)
        if self.conn.closed:
            if conf['ctl_flag'] == 'DISC':
                # a real port takes a frame of no link into a new link in S1, which answers a DISC with DM
                # (ax25Port, S1). Before the model dropped it: a lost UA to the DISC kept the peer sending DISC
                # up to N2 (R41c, seed 1 of the FBB forward: 800 s)
                self._send_dm()
            return
        out_of_seq = conf['ctl_flag'] == 'I' and conf['ctl_ns'] != self.conn.vr and self.conn.l3_state_id >= 5
        self.conn.handle_rx(f)
        if out_of_seq and self.winbox_rej and not any(
                fr.ctl_byte.flag == 'REJ' for fr in self.conn.tx_buf_ctl):
            self.conn.send_REJ(pf_bit=conf['ctl_pf'], cmd_bit=False)
            self.sim.winbox_rejs += 1

    def _send_dm(self):
        f = AX25Frame(dict(uid=f'{self.call}:{self.peer}', from_call_str=self.call, to_call_str=self.peer,
                           via_calls=[], axip_add=('', 0), digi_call=''))
        f.ctl_byte.DMcByte()
        f.encode_ax25frame()
        self.out.append((max([self.sim.clock.now] + [at for at, _r in self.out]), bytes(f.data_bytes)))

    def tick(self):
        now = self.sim.clock.now
        c = self.conn
        if c is not None and not c.closed:
            c.exec_cron()
            if now >= c.t2 and (c.tx_buf_ctl or c.tx_buf_2send):
                frames = list(c.tx_buf_ctl) + list(c.tx_buf_2send)
                c.tx_buf_ctl, c.tx_buf_2send = [], []
                c.REJ_is_set = False
                at = now + (self.delay() if self.delay else 0.0)
                if self.out:
                    at = max(at, self.out[-1][0])
                for fr in frames:
                    fr.encode_ax25frame()
                    raw = bytes(fr.data_bytes)
                    self.out.append((at, raw))
        radio = self.sim.medium.radios[self.name]
        while self.out and self.out[0][0] <= now:
            _at, raw = self.out.popleft()
            f = AX25Frame()
            f.decode_ax25frame(raw)
            self.slog.append((now, f.get_frame_conf()))
            radio.send(raw)


class Repeater:
    """ 'digi' variant: D repeats every frame of A or B once (a plain repeater in the middle; the real PoPT digi
        is in tests/digi_sim.py). A and B hear only D. """

    def __init__(self, sim, name):
        self.sim, self.name = sim, name
        self.seen = set()

    def rx(self, raw):
        key = (bytes(raw), round(self.sim.clock.now, 1))
        if key in self.seen:
            return
        self.seen.add(key)
        f = AX25Frame()
        f.decode_ax25frame(raw)
        if f.from_call.call_str in (CALL_A, CALL_B):
            self.sim.medium.radios[self.name].send(raw)


def peer_delay_from_profile(rng, channel_share=1.5):
    """ answer delay of the peer: a response time of the profile minus the part the channel model adds itself """
    values = profile()['antwortzeit_s']
    return lambda: max(0.0, rng.choice(values) - channel_share)


class FunkSim:
    """
    A (MD1AAA, calls) <-> B (MD2BBB) on the medium "funk_cb_2212".
      hoeren      'alle' | 'versteckt' | 'digi'
      fremd       'zeitplan' | 'poisson' | None, fremd_faktor scales the rate
      peer        'winbox' (answer delay from the profile, REJ on frames out of sequence) | 'popt' (none)
      rauschen    loss per frame and link (noise) besides collisions
      conn_cls    SimConn or AppConn; conn_kw: paclen, maxframe, n2, baud
      kiss        dict(kiss_txd, kiss_tail, kiss_pers, kiss_slot) for all stations
    """

    def __init__(self, seed=1, hoeren='alle', fremd='zeitplan', fremd_faktor=1.0, peer='winbox', rauschen=0.02,
                 conn_cls=AppConn, paclen=128, maxframe=3, n2=20, baud=1200, kiss=None, fremd_offset=0.0):
        self.seed = seed
        self.clock = Clock()
        self.medium = Medium(self.clock, seed=seed)
        self.rng = random.Random(seed * 7919 + 1)
        self.winbox_rejs = 0
        kiss = dict(dict(kiss_txd=38, kiss_tail=15, kiss_pers=80, kiss_slot=40), **(kiss or {}))
        conn_kw = dict(paclen=paclen, maxframe=maxframe, n2=n2, baud=baud)
        mods = [ax25Connection, ax25_L3_StateTab, ax25RTT]
        for name in APP_TIME_MODULES:
            try:
                mods.append(importlib.import_module(name))
            except ImportError:
                pass
        self._patches = [mock.patch.object(m, 'time', TimeProxy(self.clock)) for m in mods if hasattr(m, 'time')]
        for p in self._patches:
            p.start()
        logging.disable(logging.WARNING)
        delay = peer_delay_from_profile(self.rng) if peer == 'winbox' else None
        self.a = Station(self, 'A', CALL_A, CALL_B, conn_cls, conn_kw)
        self.b = Station(self, 'B', CALL_B, CALL_A, conn_cls, conn_kw, delay=delay, winbox_rej=peer == 'winbox')
        self.medium.add(Radio('A', baud=baud, **kiss), self.a.rx)
        self.medium.add(Radio('B', baud=baud, **kiss), self.b.rx)
        self.repeater = None
        self.foreign = ForeignTraffic(self.medium, fremd, fremd_faktor, seed, fremd_offset) if fremd else None
        if hoeren == 'digi':
            self.repeater = Repeater(self, 'D')
            self.medium.add(Radio('D', baud=baud, **kiss), self.repeater.rx)
            self.medium.hear('A', 'D', rauschen)
            self.medium.hear('B', 'D', rauschen)
        else:
            self.medium.hear('A', 'B', rauschen)
        if self.foreign:
            for i, s in enumerate(self.foreign.stations):
                name = self.foreign.names[s]
                self.medium.hear(name, 'B', rauschen)
                if hoeren == 'versteckt' and i % 2:
                    continue            # hidden from A: A does not hear it, it does not hear A
                self.medium.hear(name, 'A', rauschen)
                if self.repeater:
                    self.medium.hear(name, 'D', rauschen)
        self.a.make_conn(incoming=False)

    # -- context
    def close(self):
        for p in self._patches:
            p.stop()
        logging.disable(logging.NOTSET)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
        return False

    # -- run
    def step(self):
        self.medium.step()
        if self.foreign:
            self.foreign.step()
        self.a.tick()
        self.b.tick()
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

    def connected(self):
        return self.b.conn is not None and self.a.conn.l3_state_id == 5 and self.b.conn.l3_state_id == 5

    def connect(self, max_s=600.0):
        return self.run_until(self.connected, max_s)

    # -- checks
    def t1_floor(self, st):
        return st.conn.IRTT * 3 / 1000 if st.conn else 0.0

    def early_repeats(self):
        """ repetitions of an I frame before the T1 lower bound (3 x IRTT) that the peer did not ask for (REJ or
            an answer with F), and T1 repetitions without a poll; as tests/test_proto_ax25_disturb._Run.repeats """
        res = []
        for st in (self.a, self.b):
            t1min = self.t1_floor(st)
            last, trig, polled = {}, {}, {}
            events = [(t, 1, 's', c) for t, c in st.slog] + [(t, 0, 'd', c) for t, c in st.dlog]
            # the clock steps in 0.05 s: a frame received and the answer sent in the same step can differ by float
            # noise; rounded, the reception always comes first (else a repeat asked for by REJ looks unasked)
            for t, _o, kind, c in sorted(events, key=lambda e: (round(e[0], 3), e[1])):
                typ = c['ctl_flag']
                if kind == 'd':
                    if typ in ('SABM', 'UA', 'DM', 'DISC'):
                        last.clear()
                    if typ == 'REJ' or (c['ctl_pf'] and not c['ctl_cmd'] and typ in ('RR', 'RNR', 'REJ', 'I')):
                        for k in last:
                            trig[k] = trig.get(k, 0) + 1
                    continue
                if typ in ('SABM', 'DISC'):
                    last.clear()
                if c['ctl_pf'] and c['ctl_cmd'] and typ in ('RR', 'RNR', 'I'):
                    for k in last:
                        polled[k] = True
                if typ != 'I':
                    continue
                k = (c['ctl_ns'], bytes(c['payload'] or b''))
                if k in last and not trig.get(k):
                    dt = t - last[k]
                    if dt < t1min * 0.95:
                        res.append(f'{st.name}: I ns={k[0]} repeated after {dt:.1f} s < T1 lower bound {t1min:.1f} s')
                    if not polled.get(k) and not c['ctl_pf']:
                        res.append(f'{st.name}: I ns={k[0]} repeated after {dt:.1f} s without poll or REJ')
                last[k] = t
                trig[k] = max(0, trig.get(k, 0) - 1)
                polled[k] = False
        return res

    def i_frames(self, st):
        return [c for _t, c in st.slog if c['ctl_flag'] == 'I']

    def figures(self, payload_bytes, t0):
        """ key figures of a run: duration, throughput, air time (A + B, keyed) per payload byte, repetitions """
        dur = self.clock.now - t0
        air = self.medium.airtime_of({'A', 'B'})
        ia, ib = self.i_frames(self.a), self.i_frames(self.b)
        rep = sum(len(x) - len({(c['ctl_ns'], bytes(c['payload'] or b'')) for c in x}) for x in (ia, ib))
        early = self.early_repeats()
        return dict(dauer_s=round(dur, 1), nutzbyte=payload_bytes,
                    durchsatz_Bps=round(payload_bytes / dur, 1) if dur else 0.0,
                    sendezeit_je_nutzbyte_ms=round(air / payload_bytes * 1000, 2) if payload_bytes else 0.0,
                    i_rahmen=len(ia) + len(ib), wiederholungen=rep, winbox_rej=self.winbox_rejs,
                    vor_t1=sum('T1 lower bound' in e for e in early), ohne_poll=sum('without poll' in e for e in early),
                    fremd=self.foreign.sent if self.foreign else 0, link_reset_l2=self.link_resets(),
                    **self.medium.stats)

    def link_resets(self):
        """ SABM sent by A or B after the link was up once (UA received): a reset of the running link (AX-D3) """
        n = 0
        for st in (self.a, self.b):
            ev = sorted([(t, 0, c) for t, c in st.dlog] + [(t, 1, c) for t, c in st.slog], key=lambda x: (x[0], x[1]))
            up = False
            for _t, sent, c in ev:
                if not sent and c['ctl_flag'] == 'UA':
                    up = True
                elif sent and up and c['ctl_flag'] == 'SABM':
                    n += 1
        return n
