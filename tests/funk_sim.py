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
import itertools
import json
import logging
import os
import random
import threading
import time as _time
from collections import deque
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: F401  (import order in PoPT)
from ax25.ax25_l2.ax25dec_enc import AX25Frame, encode_frmr_info
from ax25.ax25_l3 import ax25Connection, ax25_L3_StateTab, ax25RTT
from ax25.ax25_l3.ax25Connection import AX25Conn
from tests.test_ax25_l2_two_station_sim import SimConn

PROFILE_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'data', 'funk_cb_2212.json')
TICK = 0.01
try:        # the port's N(R) at TX (AX25-50); None on a core before it: frames go out as built
    from ax25.ax25_ports.ax25Port import AX25Port as _AX25Port
    _PORT_NR_AT_TX = getattr(_AX25Port, '_nr_at_tx', None)
except ImportError:     # pragma: no cover
    _PORT_NR_AT_TX = None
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


class SyncThread:
    """ stands in for threading.Thread in the application modules: start() runs the target at once. The file
        transfer loads, packs and hashes in a thread; its wall clock time moved the virtual time where the result
        came, so one seed gave different runs (DIDADIT through the digi, 22.12.). """

    def __init__(self, group=None, target=None, name=None, args=(), kwargs=None, daemon=None):
        self._target, self._args, self._kwargs = target, args, kwargs or {}
        self.name, self.daemon, self._done = name, daemon, False

    def start(self):
        try:
            if self._target is not None:
                self._target(*self._args, **self._kwargs)
        finally:
            self._done = True

    def join(self, timeout=None):
        return None

    def is_alive(self):
        return False


class ThreadingProxy:
    """ the module 'threading' with Thread replaced by SyncThread (locks, events stay real) """
    Thread = SyncThread

    def __getattr__(self, name):
        return getattr(threading, name)


# application modules that read the clock (file transfer, BBS forward): they run on the virtual clock as well
APP_TIME_MODULES = ('ax25.ax25_ft.ax25FileTransfer', 'ax25.ax25_ft.ft_bin', 'ax25.ax25_ft.ft_didadit',
                    'ax25.ax25_ft.ft_yapp', 'ax25.ax25_ft.ft_resume', 'ax25.ax25_ft.ft_rx_guard',
                    'ax25.ax25_ft.ft_ask', 'ax25.ax25_ft.ft_status', 'bbs.bbs_fwd_connection',
                    'ax25.ax25_l3.rnr_courtesy')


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
        self.queue = deque()            # (raw, tag)
        self.key_on = self.key_off = -1.0
        self.next_try = 0.0
        self.on_burst = None            # callable(key_off, tags): a burst is keyed (its PTT-off time is known)
        self.clock = None               # set by Medium.add: for the waiting time of a frame at the TNC
        self.enq = deque()              # time each queued frame was handed to the TNC
        self.wait = []                  # waiting time per frame: handed to the TNC -> its burst keyed

    def send(self, raw: bytes, tag=None):
        self.queue.append((bytes(raw), tag))
        self.enq.append(self.clock.now if self.clock is not None else 0.0)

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
        radio.clock = self.clock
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
            burst, tags = [], []
            while radio.queue:
                raw, tag = radio.queue.popleft()
                if radio.enq:
                    radio.wait.append(now - radio.enq.popleft())
                tx = Tx(radio.name, raw, now, start, start + radio.airtime(raw))
                burst.append(tx)
                tags.append(tag)
                start = tx.end
            key_off = start + radio.tail_s
            for tx in burst:
                tx.key_off = key_off
            radio.key_on, radio.key_off = now, key_off
            if radio.on_burst is not None:
                radio.on_burst(key_off, tags)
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

def _ui_frame(src, dst, total_len, typ='UI'):
    """ a foreign frame of total_len byte: UI (default), or with typ the type of the capture: I and S frames
        (RR/RNR/REJ) of a link between two foreign stations, U frames (SABM/UA/DISC/DM) as such """
    f = AX25Frame(dict(uid=f'{src}:{dst}', from_call_str=src, to_call_str=dst, via_calls=[], axip_add=('', 0),
                       digi_call=''))
    if typ == 'I':
        f.ctl_byte.IcByte()
        f.pid_byte.text()
        f.payload = b'x' * max(0, total_len - 16)
    elif typ in ('RR', 'RNR', 'REJ'):
        getattr(f.ctl_byte, typ + 'cByte')()
    elif typ in ('SABM', 'UA', 'DISC', 'DM'):
        getattr(f.ctl_byte, typ + 'cByte')()
    else:
        f.ctl_byte.UIcByte()
        f.pid_byte.text()
        f.payload = b'x' * max(0, total_len - 16)
    f.ctl_byte.cmd = True
    f.encode_ax25frame()
    return bytes(f.data_bytes)


BELEGT_STATIONS = 2             # 'belegt': foreign carriers long and often (Plan-Protokoll 22.12., TX confirmation)
BELEGT_GAP_S = 35.0             # mean gap per station (exponential)
BELEGT_CARRIER_S = (3.0, 12.0)  # carrier length, even
APRS_STATIONS = 3               # 'aprs': steady UI traffic (RNR courtesy spec 5.3): three stations, one UI frame of
APRS_GAP_S = 15.0               # APRS_LEN byte every 15 s each on average (exponential): one every 5 s on the channel
APRS_LEN = 80


class ForeignTraffic:
    """ the other stations on the channel: 'zeitplan' (time table of the capture, looped), 'poisson', 'belegt'
        (long carriers often: BELEGT_STATIONS stations, a carrier of 3-12 s every 35 s each on average, the channel
        about 40 % busy) or 'aprs' (steady short UI frames, one every 5 s on the channel) """

    def __init__(self, medium, mode='zeitplan', factor=1.0, seed=1, offset=0.0, types=False):
        self.medium = medium
        # types: the frames carry the type of the capture (I, RR, ... for 'zeitplan' and 'poisson', I for the long
        # carriers of 'belegt', UI for 'aprs'); default all UI as before
        self.types = types
        self.mode = mode
        self.rng = random.Random(seed)
        prof = profile()
        self.duration = prof['dauer_s']
        self.frames = [(t, s, n) for t, s, n, _typ in prof['rahmen']]
        self._typ = [typ for _t, _s, _n, typ in prof['rahmen']]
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
        self._next_belegt = {s: self.start + self.rng.uniform(0, BELEGT_GAP_S) for s in self.stations}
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
                    self._send(s, n, self._typ[self._i])
                self._i += 1
                if self._i >= len(self.frames):
                    self._i, self._loop = 0, self._loop + 1
        elif self.mode == 'poisson':
            for s in self.stations:
                while self._next[s] <= now:
                    self._send(s, self.rng.choice(self._lens[s]))
                    self._next[s] += self._exp(s)
        elif self.mode == 'aprs':
            for s in self.stations[:APRS_STATIONS]:
                while self._next_belegt[s] <= now:
                    self._send(s, APRS_LEN)
                    self._next_belegt[s] += self.rng.expovariate(1.0 / APRS_GAP_S)
        elif self.mode == 'belegt':
            for s in self.stations[:BELEGT_STATIONS]:
                while self._next_belegt[s] <= now:
                    carrier = self.rng.uniform(*BELEGT_CARRIER_S)
                    self._send(s, int(carrier * 1200 / 8), 'I')
                    self._next_belegt[s] += carrier + self.rng.expovariate(1.0 / BELEGT_GAP_S)

    def _send(self, s, n, typ='UI'):
        typ = typ if self.types else 'UI'
        self.medium.radios[self.names[s]].send(_ui_frame(self.names[s], 'MD5ZZZ', n, typ))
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

class DiagCount:
    """ stands in for conn.diag (the diagnosis hooks of the state machine): counts the events. 't1_exp' comes every
        tick while an expired T1 is left standing (states without a T1 action); 't1_ablauf' counts it once per T1
        value, that is each real expiry """

    def __init__(self):
        self.counts = {}
        self.conn = None
        self._t1_seen = None

    def event(self, name, **_kw):
        self.counts[name] = self.counts.get(name, 0) + 1
        if name == 't1_hold':       # section 7a: the longest hold of one T1 start
            self.hold_max = max(getattr(self, 'hold_max', 0.0), float(_kw.get('held_s', 0.0)))
        if name == 't1_exp':
            t1 = getattr(self.conn, 't1', None)
            key = (t1, _kw.get('n2'))
            if key != self._t1_seen:
                self._t1_seen = key
                self.counts['t1_ablauf'] = self.counts.get('t1_ablauf', 0) + 1


class Station:
    """ one link end on the medium: conn (created on SABM for the called side), radio, answer delay """

    def __init__(self, sim, name, call, peer, conn_cls, conn_kw, delay=None, winbox_rej=False):
        self.sim, self.name, self.call, self.peer = sim, name, call, peer
        self.conn_cls, self.conn_kw = conn_cls, conn_kw
        self.conn = None
        self.delay = delay              # callable() -> seconds before the frames of one cron go to the TNC
        self.winbox_rej = winbox_rej
        self.out = deque()              # (release time, raw, frame object)
        self.slog = []                  # (time handed to the TNC, conf)
        self.dlog = []                  # (time received, conf)
        self.on_conn = None             # callable(conn) when the conn is made
        # TX confirmation (doc/protokolle/TX_BESTAETIGUNG.md): the port's part, played here
        self.txc_pending = {}           # frame_id -> [time limit, frozen s] (written, no burst yet)
        self.txc_due = []               # (due time, frame_id, t_end, source): calls on their way to the link
        self.txc_last_limit = 0.0
        self.txc_stats = dict(ptt=0, none=0, late=0)
        self.diag = DiagCount()
        # RNR channel courtesy (doc/protokolle/AX25_RNR_HOEFLICHKEIT.md, R43): None = off, else the overrides for
        # conn.set_courtesy(True, **courtesy). The station plays the port: every frame it hears that is not for
        # its link goes through rnr_courtesy.frame_is_ours / counts_for to conn.courtesy_heard (ax25Port).
        self.courtesy = None
        self.courtesy_heard = 0         # counting foreign frames handed to the link
        # start variants of spec 5217ff62 3 (R43, measured here before the core has them): None = every counting
        # frame may start it; 'n3' = only the 3rd counting frame within hold_s; 'versteckt' = only with a hint of a
        # hidden station within hold_s: a frame of the peer lost here by a collision, or an I frame of the peer out
        # of sequence. A running courtesy is restarted by every counting frame as before.
        self.courtesy_start = None
        self._counting_at = deque()
        self._hidden_hint_at = -1e9
        # model peer of spec 5.2: counts every poll against N2, also with a final RNR answer (no reset of RC)
        self.n2_every_poll = False
        self.n2_max = 0                 # highest RC seen
        # peer models of AX25-50 (tests/test_proto_funk_ax25_xid_nr.py): renew - a SABM(E) or an XID command to an
        # ended link object makes a new one, as the port does (S1); xid_mode - an XID to us goes unanswered
        # ('still', TNN 1.79mh05 before the link), gets DM ('dm') or FRMR with the frame reject state ('frmr', a
        # 2.0 station); frmr_on_i - FRMR Z on the n-th I frame, frmr_every_i - on every I frame (a broken peer);
        # nr_strict - an N(R) outside V(A)..V(S) gets FRMR Z (TNN 1.79, modulo 128). In the frame reject state
        # every I/S/XID frame gets FRMR again until SABM(E) or DISC.
        self.renew = False
        self.xid_mode = None
        self.frmr_on_i = None
        self.frmr_every_i = False
        self.frmr_every_s = None        # FRMR Z on the first I frame after each such interval, s
        self._frmr_last_s = -1e9
        self.nr_strict = False
        self.frrej = None               # None or the ZYXW of the FRMR the frame reject state repeats
        self.frmr_sent = []             # (time, ZYXW, rejected frame type)
        self.nr_invalid = []            # (time, frame type, N(R), V(A), V(S)) that nr_strict rejected
        self.i_seen = 0
        self.nr_stale = []              # (time, frame type, N(R), V(R)): handed to the TNC with N(R) != V(R)

    def make_conn(self, incoming):
        c = self.conn_cls(self.call, self.peer, incoming=incoming, **self.conn_kw)
        c.own_port.port_typ = 'KISSTCP'
        if self.sim.tx_confirm and self.sim.tx_confirm_pending:
            c.own_port.is_frame_pending = self.is_frame_pending     # section 7a (rule 6), pull by the link
        if hasattr(c, 'diag') and c.diag is None:
            c.diag = self.diag
            self.diag.conn = c
        r = self.sim.medium.radios[self.name]
        c._parm_Kiss_TXD, c._parm_Kiss_Tail = int(r.txd_s * 100), int(r.tail_s * 100)
        c.calc_irtt()
        if incoming:
            c.set_T1()
            c.set_T3()
        if self.courtesy is not None and hasattr(c, 'set_courtesy'):
            c.set_courtesy(True, **self.courtesy)
        self.conn = c
        if self.on_conn:
            self.on_conn(c)
        return c

    def rx(self, raw):
        f = AX25Frame()
        f.decode_ax25frame(raw)
        if f.to_call.call_str != self.call or f.from_call.call_str != self.peer:
            self._courtesy_notice(f)
            return
        if self.conn is not None and not self.conn.closed and self.conn.modulo == 128:
            f = AX25Frame()                 # the link's modulo (as AX25Conn._frame_for_modulo): logs, peer models
            f.decode_ax25frame(raw, modulo=128)
        conf = f.get_frame_conf()
        self.dlog.append((self.sim.clock.now, conf))
        if self._peer_model(f, conf):
            return
        flag = conf['ctl_flag']
        if self.renew and (flag in ('SABM', 'SABME') or (flag == 'XID' and conf['ctl_cmd'])) and (
                self.conn is None or self.conn.closed or self.conn.l3_state_id == 0):
            self.make_conn(incoming=True)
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
        if out_of_seq:
            self._hidden_hint_at = self.sim.clock.now
        rc_before = self.conn.n2
        self.conn.handle_rx(f)
        if self.n2_every_poll and conf['ctl_flag'] == 'RNR' and self.conn.n2 < rc_before:
            self.conn.n2 = rc_before            # a final RNR is no answer for this peer: RC stays (spec 5.2)
        self.n2_max = max(self.n2_max, int(self.conn.n2 or 0))
        if out_of_seq and self.winbox_rej and not any(
                fr.ctl_byte.flag == 'REJ' for fr in self.conn.tx_buf_ctl):
            self.conn.send_REJ(pf_bit=conf['ctl_pf'], cmd_bit=False)
            self.sim.winbox_rejs += 1

    def _courtesy_notice(self, f):
        """ the port's _courtesy_notice (ax25Port, R43) for the one link of this station """
        c = self.conn
        if c is None or c.closed or not hasattr(c, 'courtesy_heard'):
            return
        try:
            from ax25.ax25_l3 import rnr_courtesy
        except ImportError:
            return
        if c.l3_state_id not in rnr_courtesy.STATES or not c.courtesy_active():
            return
        own = {self.call}
        if rnr_courtesy.frame_is_ours(f, own):
            return
        cfg = c.courtesy_cfg()
        if rnr_courtesy.counts_for(f, c, own, cfg):
            self.courtesy_heard += 1
            now = self.sim.clock.now
            timer = c.__dict__.get('_courtesy')
            if self.courtesy_start and not (timer is not None and timer.holding) \
                    and not self._courtesy_may_start(now, cfg['rnr_courtesy_hold_s']):
                return
            c.courtesy_heard(now)

    def _courtesy_may_start(self, now, hold_s):
        if self.courtesy_start == 'n3':
            self._counting_at.append(now)
            while self._counting_at and now - self._counting_at[0] > hold_s:
                self._counting_at.popleft()
            return len(self._counting_at) >= 3
        if self.courtesy_start == 'versteckt':
            peer_radios = {n for n in self.sim.medium.radios if n in ('A', 'B', 'D') and n != self.name}
            for t, receiver, sender, reason in reversed(self.sim.medium.lost):
                if now - t > hold_s:
                    break
                if receiver == self.name and sender in peer_radios and reason == 'kollision':
                    return True
            return now - self._hidden_hint_at <= hold_s
        return True

    def _peer_model(self, f, conf) -> bool:
        """ the TNN-like peer models (see __init__); True = the frame is handled here, not by the link """
        flag = conf['ctl_flag']
        c = self.conn
        up = c is not None and not c.closed and c.l3_state_id >= 5
        if self.frrej is not None:
            if flag in ('SABM', 'SABME', 'DISC'):
                self.frrej = None
                return False
            if flag in ('I', 'RR', 'RNR', 'REJ', 'SREJ', 'XID'):
                self._send_frmr(f, self.frrej)
            return True
        if flag == 'XID' and conf['ctl_cmd'] and self.xid_mode:
            if self.xid_mode == 'dm':
                self._send_dm()
            elif self.xid_mode == 'frmr':
                self._send_frmr(f, 0x03)        # W + X: a U frame with an I field
            return True
        if flag == 'I' and up:
            self.i_seen += 1
            now = self.sim.clock.now
            spaced = self.frmr_every_s is not None and now - self._frmr_last_s >= self.frmr_every_s
            if spaced:
                self._frmr_last_s = now
            if spaced or self.frmr_every_i or (self.frmr_on_i and self.i_seen == self.frmr_on_i):
                self._send_frmr(f, 0x08)        # Z: N(R) wrong
                return True
        if self.nr_strict and up and flag in ('I', 'RR', 'RNR', 'REJ'):
            unack = list(c.tx_buf_unACK)
            va = unack[0] if unack else c.vs
            nr = int(conf['ctl_nr'])
            if c.seq_dist(va, nr) > c.seq_dist(va, c.vs):
                self.nr_invalid.append((self.sim.clock.now, flag, nr, va, c.vs))
                self._send_frmr(f, 0x08)
                return True
        return False

    def _send_frmr(self, f, zyxw):
        """ FRMR (cmd 0, F 0) with the rejected control field; the frame reject state repeats it """
        c = self.conn
        live = c is not None and not c.closed
        modulo = 128 if live and c.modulo == 128 else 8
        n_ctl = 1 if f.ctl_byte.flag in ('XID', 'SABM', 'SABME', 'UA', 'DM', 'DISC', 'UI') or modulo == 8 else 2
        raw = bytes(f.data_bytes)
        start = 14 + 7 * len(f.via_calls)
        fr = AX25Frame(dict(uid=f'{self.call}:{self.peer}', from_call_str=self.call, to_call_str=self.peer,
                            via_calls=[], axip_add=('', 0), digi_call=''))
        fr.ctl_byte.cmd, fr.ctl_byte.pf = False, False
        fr.ctl_byte.FRMRcByte()
        fr.payload = encode_frmr_info(raw[start:start + n_ctl], c.vs if live else 0, c.vr if live else 0, cr=False,
                                      w=bool(zyxw & 1), x=bool(zyxw & 2), y=bool(zyxw & 4), z=bool(zyxw & 8),
                                      modulo=modulo)
        fr.encode_ax25frame()
        self.frrej = zyxw
        self.frmr_sent.append((self.sim.clock.now, zyxw, f.ctl_byte.flag))
        self.out.append((max([self.sim.clock.now] + [o[0] for o in self.out]), bytes(fr.data_bytes), fr))

    def _send_dm(self):
        f = AX25Frame(dict(uid=f'{self.call}:{self.peer}', from_call_str=self.call, to_call_str=self.peer,
                           via_calls=[], axip_add=('', 0), digi_call=''))
        f.ctl_byte.DMcByte()
        f.encode_ax25frame()
        self.out.append((max([self.sim.clock.now] + [o[0] for o in self.out]), bytes(f.data_bytes), f))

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
                    if _PORT_NR_AT_TX is not None:
                        _PORT_NR_AT_TX(c, fr)   # the port: N(R) = V(R) right before encoding (AX25-50, 665e5dfe)
                    if fr.ctl_byte.flag in ('I', 'RR', 'RNR', 'REJ') and int(fr.ctl_byte.nr) != c.vr:
                        self.nr_stale.append((now, fr.ctl_byte.flag, int(fr.ctl_byte.nr), c.vr))
                    fr.encode_ax25frame()
                    raw = bytes(fr.data_bytes)
                    self.out.append((at, raw, fr))
        radio = self.sim.medium.radios[self.name]
        while self.out and self.out[0][0] <= now:
            _at, raw, fr = self.out.popleft()
            f = AX25Frame()
            f.decode_ax25frame(raw, modulo=128 if getattr(fr, 'modulo', 8) == 128 else 8)
            self.slog.append((now, f.get_frame_conf()))
            radio.send(raw, self._txc_note(fr, raw, radio))
        self._txc_tick(now)

    # -- TX confirmation, the port's part (tx_confirm_port + tracker): a new frame_id per write, 'ptt' at PTT off
    #    plus the measured latency, 'none' when the tracker's time limit runs out first
    def _txc_note(self, fr, raw, radio):
        if not self.sim.tx_confirm:
            return None
        fid = next(self.sim.txc_ids)
        setattr(fr, 'tx_frame_id', fid)         # a repeated frame object gets a new id per write
        now = self.sim.clock.now
        # time limit 5 s + 2 x air time, counted from the end of the limit of the frame before (section 5a)
        limit = max(now, self.txc_last_limit) + 5.0 + 2 * radio.airtime(raw)
        self.txc_last_limit = limit
        self.txc_pending[fid] = [limit, 0.0]
        return fid

    def is_frame_pending(self, frame_id):
        """ the port's is_frame_pending (tx_confirm_port, tracker is_waiting): True while the frame is written and
            its burst is not keyed yet (no '[kL]' line), False on the air with the end not yet reported, None after
            'ptt' / 'none' or for an unknown id """
        if frame_id in self.txc_pending:
            return True
        if any(item[1] == frame_id for item in self.txc_due):
            return False
        return None

    def txc_burst(self, key_off, tags):
        for fid in tags:
            if fid is None:
                continue
            if self.txc_pending.pop(fid, None) is None:
                self.txc_stats['late'] += 1         # 'none' came already; sent later, nothing more
                continue
            self.txc_due.append((key_off + self.sim.txc_latency(), fid, key_off, 'ptt'))

    def _txc_tick(self, now):
        if not self.txc_pending and not self.txc_due:
            return
        if self.txc_pending and self.sim.tx_confirm_dcd_hold and self.sim.medium.carrier(self.name, now):
            # DCD hold: while another station's carrier is heard no frame can go out: the limits stand still,
            # at most 120 s per frame
            for entry in self.txc_pending.values():
                if entry[1] < 120.0:
                    entry[0] += TICK
                    entry[1] += TICK
            self.txc_last_limit += TICK
        for fid, entry in list(self.txc_pending.items()):
            if now >= entry[0]:
                del self.txc_pending[fid]
                self.txc_due.append((now, fid, None, 'none'))
        if not self.txc_due:
            return
        keep = []
        for item in self.txc_due:
            at, fid, t_end, source = item
            if at > now:
                keep.append(item)
                continue
            self.txc_stats[source] += 1
            c = self.conn
            if c is not None and not c.closed and hasattr(c, 'on_frame_transmitted'):
                c.on_frame_transmitted(fid, t_end, source)
        self.txc_due = keep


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
      courtesy    None or the overrides of the RNR courtesy at B (doc/protokolle/AX25_RNR_HOEFLICHKEIT.md)
      n2_every_poll  A counts every poll against N2, also with a final RNR (model peer of spec 5.2)
      fremd_typen  foreign frames with the frame types of the capture (default: all UI)
      courtesy_start  None | 'n3' | 'versteckt': start variants of the courtesy at B (see Station)
    """

    def __init__(self, seed=1, hoeren='alle', fremd='zeitplan', fremd_faktor=1.0, peer='winbox', rauschen=0.02,
                 conn_cls=AppConn, paclen=128, maxframe=3, n2=20, baud=1200, kiss=None, fremd_offset=0.0,
                 tx_confirm=False, tx_confirm_dcd_hold=True, tx_confirm_pending=True, courtesy=None,
                 n2_every_poll=False, fremd_typen=False, courtesy_start=None):
        self.seed = seed
        # TX confirmation: the port reports PTT off per frame (tx_confirm=True, as parm_tx_confirm 'ptt')
        self.tx_confirm = tx_confirm
        self.tx_confirm_dcd_hold = tx_confirm_dcd_hold
        # section 7a: the port answers is_frame_pending, the link holds T1 while its anchor waits at the TNC
        self.tx_confirm_pending = tx_confirm_pending
        self.txc_ids = itertools.count(1)
        self._txc_rng = random.Random(seed * 104729 + 7)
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
        self._patches += [mock.patch.object(m, 'threading', ThreadingProxy()) for m in mods
                          if getattr(m, 'threading', None) is threading]
        for p in self._patches:
            p.start()
        logging.disable(logging.WARNING)
        delay = peer_delay_from_profile(self.rng) if peer == 'winbox' else None
        self.a = Station(self, 'A', CALL_A, CALL_B, conn_cls, conn_kw)
        self.b = Station(self, 'B', CALL_B, CALL_A, conn_cls, conn_kw, delay=delay, winbox_rej=peer == 'winbox')
        self.medium.add(Radio('A', baud=baud, **kiss), self.a.rx)
        self.medium.add(Radio('B', baud=baud, **kiss), self.b.rx)
        self.b.courtesy = courtesy          # RNR courtesy at the receiving end B (it holds A, the sender)
        self.b.courtesy_start = courtesy_start
        self.a.n2_every_poll = n2_every_poll
        self.medium.radios['A'].on_burst = self.a.txc_burst
        self.medium.radios['B'].on_burst = self.b.txc_burst
        self.repeater = None
        self.foreign = ForeignTraffic(self.medium, fremd, fremd_faktor, seed, fremd_offset,
                                      types=fremd_typen) if fremd else None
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

    def txc_latency(self):
        """ PTT off -> on_frame_transmitted, as DEV-Direwolf measured with a real Dire Wolf (22.12.): port round
            0-20 ms + reading 0-10 ms; now and then (5 %) up to 40 ms under load """
        r = self._txc_rng
        lat = r.uniform(0.0, 0.020) + r.uniform(0.0, 0.010)
        if r.random() < 0.05:
            lat = r.uniform(lat, 0.040)
        return lat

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
                    i_rahmen=len(ia) + len(ib), wiederholungen=rep,
                    rahmen_ab=len(self.a.slog) + len(self.b.slog), sendezeit_s=round(air, 2), winbox_rej=self.winbox_rejs,
                    vor_t1=sum('T1 lower bound' in e for e in early), ohne_poll=sum('without poll' in e for e in early),
                    fremd=self.foreign.sent if self.foreign else 0, link_reset_l2=self.link_resets(),
                    rej=sum(c['ctl_flag'] == 'REJ' for st in (self.a, self.b) for _t, c in st.slog),
                    abfragen=sum(bool(c['ctl_pf']) and bool(c['ctl_cmd']) and c['ctl_flag'] in ('RR', 'RNR', 'I')
                                 for st in (self.a, self.b) for _t, c in st.slog),
                    t1_ablaeufe=sum(st.diag.counts.get('t1_ablauf', 0) for st in (self.a, self.b)),
                    txc_ptt=sum(st.txc_stats['ptt'] for st in (self.a, self.b)),
                    t1_halt=sum(st.diag.counts.get('t1_hold', 0) for st in (self.a, self.b)),
                    txc_none=sum(st.txc_stats['none'] for st in (self.a, self.b)),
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
