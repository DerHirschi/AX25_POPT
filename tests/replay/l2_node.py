"""
PRIO 178 (KOORDINATION>CORE-213): replay of the AXUDP lines of a corpus into PoPT's real layer 2 - one port with
the station calls of the recorded node, real AX25Conn per link, the real ConnectionManager, the real POPT_CFG
(an own copy), a virtual clock. Built like tests/node_e2e_sim.NodeSim (its parts are imported).

    ReplayNode(own_calls, step_s=0.05, gap_s=1.0)
        .feed(line)                 one corpus line: 'in' frames go to the port's receive path at their time t;
                                    'out' lines (what the recorded node sent) only move the clock - PoPT answers
                                    with its own frames (counted in .tx)
        .drain(seconds)             the clock on without frames (T1/T3/N2 end the links whose peer fell silent)
        .stats()                    {'rx', 'dropped', 'tx', 'errors', 'exceptions', 'conns_max', 'conns_now', ...}
        .disc_late                  received DISCs to an own call PoPT answered with neither UA nor DM within 3 s
        .rss_mb()                   the process' resident memory (the test's cap: the corpus run stops above it)
        .close()                    the patches off (also as a context manager)
    own_calls_of(lines)             the calls the recorded node sent from (base call of most 'out' frames, all SSIDs)

What it checks is the test's: no ERROR log line and no exception on the receive path, the link table bounded,
every link ended after the drain (no hanging connection), the time per 100k frames. The recorded peers do not
answer PoPT's own frames - PoPT's state machine meets the recorded peer's frames as they came (a hard test: polls
unanswered, N(R) out of PoPT's window, I frames after PoPT's DISC).

Replaced: the radio (frames go straight to rx_handler, PoPT's frames to a counter), the GUI, MH (node_e2e_sim._MH),
the routing engine (none: NET/ROM frames go to layer 2 only), the QSO reader of the GUI (drained every 0.5 s).
Calls are the corpus' pseudonyms (MD5AAA..) or made up (MD<n>xxx).
"""
import collections
import copy
import gc
import os
import sys
import time as real_time
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: F401  import order of PoPT
from ax25.ax25_l3 import ax25Connection, ax25_L3_StateTab, ax25RTT, ax25Digi
from ax25.ax25_ports import ax25Port as port_mod
from axip_replay import decode_and_classify
from cfg.constant import CLI_TYP_NODE
from cfg.default_config import getNew_port_cfg, getNew_station_cfg
from cfg.logger_config import logger as popt_logger
from cfg.popt_config import POPT_CFG
from classes.CLbuffers import ListBuffer
from core.connection_manager import ConnectionManager
from node_e2e_sim import _Errors, _MH
from portgroup_sim import Clock, _make_port
from replay import ax25 as rax
from replay.corpus import call_str
from UserDB.UserDBmain import USER_DB

PORT_ID = 0
GUI_DRAIN_S = 0.5
DISC_ANSWER_S = 3.0     # a received DISC to an own call: UA or DM to that peer within this (KOORDINATION>CORE-222)
GC_EVERY = 2000         # frames: a full cyclic collection (see ReplayNode.feed)


def own_calls_of(lines) -> list:
    """ the base call the recorded node sent most 'out' frames from, with every SSID it used """
    base = collections.Counter()
    ssids = collections.defaultdict(set)
    for line in lines:
        ax25 = ((line.get('frame') or {}).get('ax25')) or {}
        src = ax25.get('src')
        if line.get('dir') == 'out' and isinstance(src, list) and src:
            base[src[0]] += 1
            ssids[src[0]].add(int(src[1]) if len(src) > 1 and str(src[1]).isdigit() else 0)
    if not base:
        return []
    top = base.most_common(1)[0][0]
    return [call_str([top, s]) for s in sorted(ssids[top])]


class ReplayNode:
    def __init__(self, own_calls, step_s=0.05, gap_s=1.0, baud=9600, paclen=128, maxframe=7, n2=10, netrom=None):
        self.clock = Clock()
        self.t0 = None
        self.step_s, self.gap_s = step_s, gap_s
        self.netrom = netrom
        self.errors = _Errors()
        self.own = list(own_calls)
        self.counts = collections.Counter()
        self.exceptions = []
        self.conns_max = 0
        self.sent_to = collections.Counter()    # (peer, 'UA'|'DM'|...) of PoPT's own frames
        self.out_types = collections.Counter()  # the recorded node's own frames by type ('out' lines)
        self._disc_wait = []                    # (deadline, peer, UA+DM sent to peer before)
        self.disc_late = []                     # (t, peer) of DISCs PoPT did not answer
        self._last_drain = self.clock.now
        cfg = copy.deepcopy(POPT_CFG._config)
        cfg['port_cfgs'] = {PORT_ID: dict(getNew_port_cfg(), parm_PortNr=PORT_ID, parm_PortName='REPLAY',
                                          parm_PortTyp='KISSTCP', parm_baud=baud, parm_PacLen=paclen,
                                          parm_MaxFrame=maxframe, parm_N2=n2, parm_TXD=400,
                                          parm_StationCalls=list(self.own))}
        cfg['stat_cfgs'] = {call: dict(getNew_station_cfg(), stat_parm_Call=call, stat_parm_cli=CLI_TYP_NODE)
                            for call in self.own}
        cfg['digi_cfg'] = {}
        cfg['block_list'] = {}
        cfg['pipe_cfgs'] = {}
        self.cfg = cfg
        self.handler = mock.MagicMock(name='popt_handler')
        self.handler.get_gui.return_value = None
        self.handler.get_MH = _MH({}, {})
        self.handler.userDB = USER_DB
        self.handler.get_userDB.return_value = USER_DB
        self.handler.get_routing_engine.return_value = None
        self.port = port = _make_port(PORT_ID, baud)
        ports = {PORT_ID: port}
        self.handler.port_manager = SimpleNamespace(ax25_ports=ports, get_port_by_id=ports.get, rx_echo={},
                                                    get_all_ports=lambda: dict(ports))
        self.handler.get_all_ports.side_effect = lambda: dict(ports)
        self.manager = ConnectionManager(self.handler)
        self.handler.connection_manager = self.manager
        self.handler.get_all_connections.side_effect = self.manager.get_all_connections
        clock = SimpleNamespace(time=self.clock, monotonic=self.clock)
        self._patches = [mock.patch.object(m, 'time', clock)
                         for m in (ax25Connection, ax25_L3_StateTab, ax25RTT, port_mod, ax25Digi)]
        self._patches += [mock.patch.object(POPT_CFG, '_config', cfg), mock.patch.object(USER_DB, 'db', {})]
        for p in self._patches:
            p.start()
        popt_logger.addHandler(self.errors)
        port._popt_handler = self.handler
        port._port_cfg = POPT_CFG.get_port_CFG_fm_id(PORT_ID)
        port._reset_ft_wait_timer = lambda frame: None
        port._rx_UI_handler = lambda ax25_frame: None
        port.multi_ch_tnc = SimpleNamespace(multi_ch_tx=lambda frame: False, multi_ch_slave_tasks=lambda: None)
        port.pipes = {}
        port._unProto_buf = ListBuffer()
        port.tx_out = self._tx
        self._started = real_time.perf_counter()

    # --- the context
    def close(self):
        popt_logger.removeHandler(self.errors)
        for p in self._patches:
            p.stop()
        self._patches = []

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
        return False

    # --- the run
    def _tx(self, frame, ch=0):
        flag = str(getattr(frame.ctl_byte, 'flag', '?'))
        self.counts['tx'] += 1
        self.counts['tx_' + flag] += 1
        self.sent_to[(frame.to_call.call_str, flag)] += 1

    def _answers(self, peer):
        return self.sent_to[(peer, 'UA')] + self.sent_to[(peer, 'DM')]

    def _check_discs(self, final=False):
        keep = []
        for deadline, peer, before, t in self._disc_wait:
            if self._answers(peer) > before:
                self.counts['disc_answered'] += 1
            elif final or self.clock.now >= deadline:
                self.counts['disc_unanswered'] += 1
                self.disc_late.append((t, peer))
            else:
                keep.append((deadline, peer, before, t))
        self._disc_wait = keep

    def _step(self):
        port = self.port
        try:
            port._task_Port()
            if self.clock.now > port._TXD:
                port._tx_handler()
        except Exception as ex:     # noqa: BLE001  collected: a finding of the replay
            self.exceptions.append(('task', round(self.clock.now - (self.t0 or self.clock.now), 3), repr(ex)[:200]))
        if self.clock.now - self._last_drain >= GUI_DRAIN_S:
            self._last_drain = self.clock.now
            self.handler.reset_mock()   # a MagicMock keeps every call: its args held each AX25Conn ever made
            for conn in list(port.connections.values()):
                conn.rx_tx_buf_guiData.buffer_read_all()
        self.conns_max = max(self.conns_max, len(port.connections))

    def _advance(self, until):
        """ the clock to until: steps of step_s right after a frame, gap_s in a quiet time """
        while self.clock.now < until:
            gap = until - self.clock.now
            self.clock.now += min(gap, self.step_s if gap <= 2 * self.gap_s else self.gap_s)
            self._step()
            if self._disc_wait:
                self._check_discs()

    def feed(self, line: dict):
        t = line.get('t')
        if not isinstance(t, (int, float)):
            return
        if self.t0 is None:
            self.t0 = self.clock.now - t
        self._advance(self.t0 + t)
        ax25 = (line.get('frame') or {}).get('ax25') or {}
        if line.get('dir') != 'in':
            self.counts['out_skipped'] += 1
            if ax25.get('type'):
                self.out_types[ax25['type']] += 1
            return
        try:
            raw = rax.datagram(line, self.netrom)
        except Exception as ex:     # noqa: BLE001  a corpus line the builder cannot rebuild: counted, not PoPT's
            self.counts['unbuilt'] += 1
            self.counts['unbuilt_' + type(ex).__name__] += 1
            return
        if raw is None:
            return
        verdict = decode_and_classify(raw)
        if not verdict.accepted:
            self.counts['dropped'] += 1
            self.counts['dropped_' + verdict.reason] += 1
            return
        self.counts['rx'] += 1
        if ax25.get('type') == 'DISC' and call_str(ax25.get('dst')) in self.own:
            peer = call_str(ax25.get('src'))
            self._disc_wait.append((self.clock.now + DISC_ANSWER_S, peer, self._answers(peer), t))
        if self.counts['rx'] % GC_EVERY == 0:
            # The test run switches the automatic GC off (tests/tk_main_thread_gc.py, TK-GC1) and collects only
            # between tests; the GUI collects in its own thread (gui/guiMain/tk_gc.py). One replay is one test:
            # without this the cycles of every link ever made stay - ~70 MB per 1000 lines, ws full (29.12.)
            gc.collect()
        try:
            self.port._set_rx_TXD()
            self.port.rx_handler(verdict.frame)
        except Exception as ex:     # noqa: BLE001  collected: a finding of the replay
            self.exceptions.append(('rx', round(t, 3), repr(ex)[:200]))
        self._step()

    def drain(self, seconds: float):
        self._advance(self.clock.now + seconds)
        self._check_discs(final=True)

    @staticmethod
    def rss_mb() -> float:
        """ the resident memory of this process now (Linux /proc), else its peak (ru_maxrss) """
        try:
            with open('/proc/self/statm') as f:
                return int(f.read().split()[1]) * os.sysconf('SC_PAGE_SIZE') / 1048576
        except (OSError, ValueError, IndexError):
            import resource
            peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
            return peak / (1048576 if sys.platform == 'darwin' else 1024)

    def open_links(self) -> list:
        return [(uid, getattr(c, 'l3_state_id', None)) for uid, c in self.port.connections.items()]

    def stats(self) -> dict:
        out = dict(self.counts)
        out.update({'out_' + k: v for k, v in self.out_types.items()})
        out.update(errors=len(self.errors.lines), exceptions=len(self.exceptions), conns_max=self.conns_max,
                   conns_now=len(self.port.connections), wall_s=round(real_time.perf_counter() - self._started, 2),
                   virtual_s=round(self.clock.now - (self.t0 or self.clock.now), 1))
        return out
