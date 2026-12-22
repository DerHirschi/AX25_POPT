"""
Port group simulation on level 2 (DEV-AX25/berichte/ANALYSE_DUALPORT.md §4.2): station A is PoPT with a
port group of N real AX25Port objects (group filters, TX choice, TX lock, hold queues, one L2 thread on the
primary), station B a plain AX.25 station. Both sides run the real L2 (AX25Conn state machine via SimConn).

The radio channel is simulated with a virtual clock, no threads, no sleeps:
- every station/member has a TNC (Radio): FIFO, DCD (waits while it hears a carrier), p-persistence, and it
  sends all queued frames in one burst (one TXD). That is the buffer PoPT does not see.
- the medium delivers each frame to every receiver that can hear the sender, with its own delay, jitter and
  loss. Two transmissions that overlap at a receiver are both lost there (collision).
- own transmissions come back to the other members as echoes.

Not a test module itself (no test_ prefix): tests/test_ax25_portgroup_sim.py uses it.
Calls are free inventions (MD<n>xxx).
"""
import logging
import random
from collections import deque
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: F401  (import order: avoids circular imports)
from ax25.ax25_l2.ax25dec_enc import AX25Frame
from ax25.ax25_l3 import ax25Connection, ax25_L3_StateTab, ax25RTT
from ax25.ax25_ports import ax25Port as port_mod
from ax25.ax25_ports.ax25Port import AX25Port
from ax25.ax25_ports.ax25Port_Classes import RxBuf
from classes.CLbuffers import ListBuffer
from core import port_manager as pm_mod
from core.port_manager import PortManager
from test_ax25_l2_two_station_sim import SimConn

TICK = 0.01             # virtual seconds per step
CALL_A = 'MD1AAA'       # PoPT with the port group
CALL_B = 'MD2BBB'       # the other station


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now

    def time(self):
        return self.now


class Tx:
    __slots__ = ('sender', 'raw', 'start', 'end', 'hears')

    def __init__(self, sender, raw, start, end):
        self.sender, self.raw, self.start, self.end = sender, raw, start, end
        self.hears = {}             # receiver -> heard (loss decided when the frame starts)


class Radio:
    """ TNC of one station or group member (KISS-like channel access) """

    def __init__(self, name, baud=1200, txd_s=0.3, persist=0.25, slot_s=0.1, duplex=False):
        self.name = name
        self.duplex = duplex        # True: no shared channel at this receiver (AXIP/UDP, e.g. an MCast server):
                                    # it hears while it sends and frames of several senders do not collide
        self.baud = baud
        self.txd_s = txd_s
        self.persist = persist
        self.slot_s = slot_s
        self.queue = deque()
        self.tx_end = 0.0
        self.next_try = 0.0
        self.dead = False           # TNC gone: sends nothing, hears nothing (PoPT may not know it)

    def send(self, raw: bytes):
        if not self.dead:
            self.queue.append(bytes(raw))

    def airtime(self, raw: bytes) -> float:
        return len(raw) * 8 / self.baud


class Medium:
    def __init__(self, clock: Clock, seed=1):
        self.clock = clock
        self.rng = random.Random(seed)
        self.radios = {}            # name -> Radio
        self.links = {}             # (src, dst) -> dict(p, delay, jitter); p may be a function of the time
        self.sinks = {}             # receiver -> callable(raw)
        self.log = []               # every Tx in start order
        self._recent = []           # Tx that may still overlap others
        self._due = []              # (time, seq, receiver, raw)
        self._seq = 0
        self.collisions = 0         # frames lost at a receiver by a collision
        self.lost = 0               # frames lost at a receiver by the link loss

    def add(self, radio: Radio, sink):
        self.radios[radio.name] = radio
        self.sinks[radio.name] = sink
        return radio

    def link(self, src, dst, p=1.0, delay=0.0, jitter=0.0, both=True):
        self.links[(src, dst)] = dict(p=p, delay=delay, jitter=jitter)
        if both:
            self.links[(dst, src)] = dict(p=p, delay=delay, jitter=jitter)

    def _p(self, link, t):
        p = link['p']
        return p(t) if callable(p) else p

    def _carrier(self, name, now):
        for tx in self._recent:
            if tx.sender != name and tx.start <= now < tx.end and (tx.sender, name) in self.links:
                return True
        return False

    def step(self):
        now = self.clock.now
        # frames whose end passed: deliver where heard and not collided
        keep = []
        for tx in self._recent:
            if tx.end <= now and tx.hears is not None:
                self._finish(tx)
                tx.hears = None
            if tx.end > now - 5.0:
                keep.append(tx)
        self._recent = keep
        # TNCs: channel access
        for radio in self.radios.values():
            if radio.dead:
                radio.queue.clear()
                continue
            if not radio.queue or now < radio.tx_end or now < radio.next_try:
                continue
            if self._carrier(radio.name, now) or self.rng.random() > radio.persist:
                radio.next_try = now + radio.slot_s
                continue
            start = now + radio.txd_s          # one TXD, then the whole queue as a burst
            while radio.queue:
                raw = radio.queue.popleft()
                tx = Tx(radio.name, raw, start, start + radio.airtime(raw))
                for (src, dst), link in self.links.items():
                    if src == radio.name:
                        heard = self.rng.random() < self._p(link, start)
                        tx.hears[dst] = heard
                self.log.append(tx)
                self._recent.append(tx)
                start = tx.end
            radio.tx_end = start
        # deliveries
        due = [d for d in self._due if d[0] <= now]
        if due:
            self._due = [d for d in self._due if d[0] > now]
            for _t, _s, receiver, raw in sorted(due):
                if not self.radios[receiver].dead:
                    self.sinks[receiver](raw)

    def _finish(self, tx: Tx):
        for receiver, heard in tx.hears.items():
            if self.radios[receiver].dead:
                continue
            if self.radios[receiver].duplex:
                other = False
            else:
                other = any(o is not tx and o.start < tx.end and tx.start < o.end and (o.sender, receiver) in self.links
                            for o in self._recent)
            if other or (not self.radios[receiver].duplex and self._self_tx_overlap(receiver, tx)):
                self.collisions += 1
                continue
            if not heard:
                self.lost += 1
                continue
            link = self.links[(tx.sender, receiver)]
            at = tx.end + link['delay'] + self.rng.uniform(0, link['jitter'])
            self._seq += 1
            self._due.append((at, self._seq, receiver, tx.raw))

    def _self_tx_overlap(self, receiver, tx):
        """ half duplex: a TNC that sends does not hear """
        return any(o.sender == receiver and o.start < tx.end and tx.start < o.end for o in self._recent)

    def overlaps(self, senders) -> int:
        """ pairs of transmissions of different senders out of senders that overlap in time """
        txs = sorted((t for t in self.log if t.sender in senders), key=lambda t: t.start)
        n = 0
        for i, a in enumerate(txs):
            for b in txs[i + 1:]:
                if b.start >= a.end:
                    break
                if b.sender != a.sender:
                    n += 1
        return n

    def frames(self, sender=None):
        out = []
        for t in self.log:
            if sender is None or t.sender == sender:
                f = AX25Frame()
                f.decode_ax25frame(t.raw)
                out.append((t.sender, f))
        return out


def decode(raw: bytes):
    f = AX25Frame()
    f.decode_ax25frame(bytes(raw))
    return f


def _make_port(pid: int, baud: int):
    p = object.__new__(AX25Port)
    p.port_id = pid
    p.port_typ = 'KISSTCP'
    p.portname = f'SIM{pid}'
    p._logTag = ''
    p.dualPort_primaryPort = p.dualPort_secondaryPort = None
    p.dualPort_cfg = {}
    p.dualPort_monitor_buf = []
    p.dualPort_monitor_lock = __import__('threading').Lock()
    p.port_group = None
    p.portGroup_ports = {}
    p._group_hold = deque()
    p._group_rx_queue = deque(maxlen=500)
    p.tnc_channel = 0
    p.is_multi_ch_slave = lambda: False
    p._port_cfg = {'parm_TXD': 400, 'parm_baud': baud, 'parm_kiss_TXD': 30, 'parm_kiss_Tail': 15}
    p._parm_digi_TXD = 1600
    p._TXD = p._digi_TXD = 0.0
    p._digi_buf = ListBuffer()
    p._digi_frames = {'rx': 0, 'tx': 0, 'ui': 0}
    p._digi_connections = {}
    p._block_incoming_conn = 0
    p._port_cfg['parm_MaxFrame'] = 7
    p._mh_input = lambda conf, tx, copy=False: None
    p._update_monitor = lambda **kw: None
    p._rx_echo = lambda **kw: None
    p._mcast_server = None
    p.connections = {}
    p._loop_is_running = True
    p.ende = False
    return p


class GroupSim:
    """
    A (group, N members) <-> B over the medium. Scenario knobs:
      members      port ids, first one is the primary
      group        extra group config (tx_mode, rx_only, dedup_ms ...)
      hear_b       {member: dict(p, delay, jitter)} how member hears B (and B hears it, unless b_hears)
      b_hears      {member: p} how B hears a member (default: like hear_b)
      a_calls      True: A connects to B, else B connects to A
    """

    def __init__(self, members=(1, 2, 3), group=None, hear_b=None, b_hears=None, a_calls=True, baud=1200,
                 paclen=128, maxframe=7, n2=20, seed=1, members_hear_each_other=True, digi_call=None):
        self.clock = Clock()
        self.medium = Medium(self.clock, seed=seed)
        self.baud = baud
        self.members = list(members)
        self.primary_id = self.members[0]
        self._conn_kw = dict(paclen=paclen, maxframe=maxframe, n2=n2, baud=baud)
        self._patches = [mock.patch.object(m, 'time', SimpleNamespace(time=self.clock, monotonic=self.clock))
                         for m in (ax25Connection, ax25_L3_StateTab, ax25RTT, port_mod)]
        # A as a plain (not managed) digi under digi_call: the port's real digi path and digi buffer
        self.digi_call = digi_call
        if digi_call:
            digi_cfg = {digi_call: dict(digi_enabled=True, managed_digi=False)}
            self._patches += [mock.patch.object(port_mod.POPT_CFG, 'get_digi_CFG', lambda: dict(digi_cfg)),
                              mock.patch.object(port_mod.POPT_CFG, 'get_digi_is_enabled', lambda c: c in digi_cfg)]
        for p in self._patches:
            p.start()
        logging.disable(logging.WARNING)
        # station A: real ports, wired by the real port manager
        self.ports = {pid: _make_port(pid, baud) for pid in self.members}
        cfg = dict(dict(primary=self.primary_id, members=self.members), **(group or {}))
        pm = object.__new__(PortManager)
        pm.ax25_ports = self.ports
        with mock.patch.object(pm_mod, 'POPT_CFG', SimpleNamespace(get_portGroup_CFG=lambda: {1: cfg})):
            active = pm.set_portGroup_fm_cfg()
        assert list(active), 'group not active'
        self.primary = self.ports[self.primary_id]
        self.group = self.primary.port_group
        self.group._clock = self.clock
        self.a_rx_l2 = []           # frames the primary's L2 got (after the group filters)
        for pid, port in self.ports.items():
            name = f'A{pid}'
            self.medium.add(Radio(name, baud=baud), lambda raw, port=port: self._a_rx(port, raw))
            port.tx_out = lambda fr, ch=0, name=name: self.medium.radios[name].send(bytes(fr.data_bytes))
        self.primary.rx_handler = self._a_l2
        self.medium.add(Radio('B', baud=baud), self._b_rx)
        hear_b = hear_b or {pid: dict(p=1.0) for pid in self.members}
        b_hears = b_hears if b_hears is not None else {}
        for pid in self.members:
            link = dict(dict(p=1.0, delay=0.0, jitter=0.0), **hear_b.get(pid, dict(p=0.0)))
            self.medium.link('B', f'A{pid}', both=False, **link)
            self.medium.link(f'A{pid}', 'B', both=False, p=b_hears.get(pid, link['p']))
        if members_hear_each_other:
            for i, a in enumerate(self.members):
                for b in self.members[i + 1:]:
                    self.medium.link(f'A{a}', f'A{b}', p=1.0,
                                     delay=max(hear_b.get(a, {}).get('delay', 0.0), hear_b.get(b, {}).get('delay', 0.0)))
        # L2
        self.a = None
        self.b = None
        if a_calls:
            self.a = SimConn(CALL_A, CALL_B, incoming=False, **self._conn_kw)
            self.primary.connections[self.a.uid] = self.a
        else:
            self.b = SimConn(CALL_B, CALL_A, incoming=False, **self._conn_kw)

    def close(self):
        for p in self._patches:
            p.stop()
        logging.disable(logging.NOTSET)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
        return False

    # --- station A
    def _a_rx(self, port, raw):
        buf = RxBuf()
        buf.raw_data = bytes(raw)
        buf.tnc_channel = 0
        port._process_rx_buf(buf)

    def _a_l2(self, frame):
        self.a_rx_l2.append(frame)
        if self._a_digi(frame):
            return
        if frame.to_call.call_str != CALL_A:
            return
        if self.a is None:
            if frame.ctl_byte.flag != 'SABM':
                return
            self.a = SimConn(CALL_A, CALL_B, incoming=True, **self._conn_kw)
            self.primary.connections[self.a.uid] = self.a
            self.a.set_T1()
            self.a.set_T3()
        if not self.a.closed:
            self.a.handle_rx(frame)

    def _a_digi(self, frame) -> bool:
        if not self.digi_call or frame.is_digipeated or not frame.via_calls:
            return False
        return bool(self.primary._rx_digi_handler(ax25_frame=frame))

    # --- station B
    def _b_rx(self, raw):
        frame = decode(raw)
        if frame.to_call.call_str != CALL_B:
            return
        if self.b is None:
            if frame.ctl_byte.flag != 'SABM':
                return
            self.b = SimConn(CALL_B, CALL_A, incoming=True, **self._conn_kw)
            self.b.set_T1()
            self.b.set_T3()
        if not self.b.closed:
            self.b.handle_rx(frame)

    @staticmethod
    def _conn_frames(conn, may_send=True):
        """ L2 timers of the connection, then (port loop) its frames, as AX25Port._tx_connection_buf """
        if conn is None or conn.closed:
            return []
        conn.exec_cron()
        if not may_send or (conn.t2 and conn.t2 > conn_time(conn)):
            return []
        out = list(conn.tx_buf_ctl) + list(conn.tx_buf_2send)
        conn.tx_buf_ctl = []
        conn.tx_buf_2send = []
        conn.REJ_is_set = False
        for frame in out:
            frame.encode_ax25frame()
        return out

    def step(self):
        now = self.clock.now
        self.medium.step()
        # members' loops: held frames first (as _tx_handler), after the port's TXD
        for port in self.ports.values():
            if now >= port._TXD:
                port._group_drain_hold()
        # primary loop: member frames (B4), then its connections
        self.primary._group_rx_drain()
        for frame in self._conn_frames(self.a, may_send=now >= self.primary._TXD):
            self.primary.tx(frame)
        if self.digi_call:
            self.primary._tx_digi_buf()
        for frame in self._conn_frames(self.b):
            self.medium.radios['B'].send(bytes(frame.data_bytes))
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
        return (self.a is not None and self.b is not None and not self.a.closed and not self.b.closed
                and self.a.l3_state_id >= 5 and self.b.l3_state_id >= 5)

    # --- evaluation
    def members_on_air_together(self) -> int:
        return self.medium.overlaps({f'A{p}' for p in self.members})

    def flags_from(self, sender):
        return [f.ctl_byte.flag for _s, f in self.medium.frames(sender)]

    def flags_from_a(self):
        return [f.ctl_byte.flag for s, f in self.medium.frames() if s.startswith('A')]

    def senders_of_a(self):
        return [s for s, _f in self.medium.frames() if s.startswith('A')]


def conn_time(conn):
    """ virtual now as the connection sees it (time patched in ax25Connection) """
    return ax25Connection.time.time()
