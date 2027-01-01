"""
RoutingEngine – the routing worker of PoPT.

Threads:
    port threads   -> claim_incoming_link(), on_l3_frame(), on_l3_link_up/down(), on_ui_frame()
                      only put events into the queue (and read the peer table under the lock)
    routing worker -> everything that changes routing state (DB, L3, L4)
    core thread    -> core_task(): creates/destroys AX.25 connections (touches GUI)
    GUI thread     -> want_snapshot() + latest_snapshot() (no lock: the worker publishes a
                      finished copy), get_trace(), l4_send(), l4_disconnect()

NET/ROM (N-, N, N+), INP (I) on the same code path, local links (L, L+),
FlexNet (F, ax25_flexnet/flexnet_l3.py).
"""
from __future__ import annotations
import functools
import logging
import os
import queue
import secrets
import threading
import time
from datetime import datetime
from collections import deque

from ax25.ax25_netrom import codec
from ax25.ax25_netrom.codec import norm_call, split_call
from ax25.ax25_netrom.l4 import NetRomL4, CONNECTED, LINK_SETUP
from ax25.ax25_netrom.netrom_l3 import NetRomL3
from ax25.ax25_netrom.nrr import NetRomNRR
from cfg.constant import VER, SERVICE_CH_START, CFG_data_path
from cfg.log_helpers import log_throttled
from cfg.logger_config import logger
from core.routing.bridge import RoutingBridge
from core.routing.status_beacon import StatusBeacon
from core.routing.config import resolve_node_call, get_node_stations, virtual_port_ids, ctext_hold_default
from core.routing.constants import (
    DEFAULT_PARAMS, LOCAL_TYPES, INP, TNN, THENET, FLEXNET, NETROM, THENETMOD, DG, VC_FAR, DONT_CHANGE_QUAL,
    L3_RTT_FAST_COUNT, L3_RTT_FAST_MAX, L3_RTT_FAST_WINDOW, is_netrom_class,
)
from core.routing.l3_heard import L3Heard
from core.routing.admin import RoutingAdmin
from core.routing.ip.ip_service import IpService
from core.routing.ip.ip_codec import PID_IP, PID_ARP, QST_CALL
from core.routing.link_manager import LinkManager, link_end_cause, mark_disco
from core.routing.local_measure import LocalMeasure
from core.routing import local_link
from ax25.ax25_flexnet.flexnet_l3 import FlexNetL3, FLEXNET_PID
from core.routing.debug_bundle import thread_dump
from core.routing.routing_db import CLI_WAIT, READ_WAIT, RoutingBusy, RoutingDB, read_lock, user_port_filter
from core.routing.traffic import TrafficMeter
from core.routing.route_check import RouteCheck
from core.routing.auto_route import AutoRoute
from core.routing.history import BestTracker, RoutingHistory
from core.routing.link_fault import LinkFault
from core.routing.axip_share import AxipShare, HINT_EN as AXIP_HINT
from core.routing.flap_damp import FlapDamp
from core.routing.stability import Stability
from core.routing.reach import RoutingReach
from core.routing.locks import LockSeen, build as build_locks
from core.routing.inventory_feed import InventoryFeed
from core.routing.debug_log import LOG as DEBUG_LOG, get as get_debug_log

TRACE_MAX = 2000
CORE_BUDGET_S = 0.2     # core_task: time budget of one round for L4 events and session crons
CORE_SLOW_S = 0.5       # core_task: a round this long logs its parts (WARNING, throttled)
# Parts of the published GUI snapshot (want_snapshot / latest_snapshot)
SNAP_PARTS = ('status', 'peers', 'nodes', 'circuits', 'l3heard', 'heard', 'changes', 'ip', 'nrr', 'ping',
              'traffic', 'check', 'auto', 'locks', 'stability')
SLOW_EVENT = 0.5          # s: worker event that takes longer is logged (category worker)
QUEUE_WARN = 500          # worker queue backlog that is logged (at most once a minute)
STOP_WAIT = 3.0           # s: stop() waits at most this long for db.lock
INVENTORY_IDLE = 600.0    # s: the inventory feed stops when nobody took a batch for this long
DX_FACTOR_MAX = 4         # DX mode: full NODES report to N+ neighbours at most this much rarer
PORT_WAIT = 1.0           # s: port threads wait at most this long for db.lock
WATCHDOG_EVERY = 1.0      # s: watchdog thread interval
STALL_WARN = 10.0         # s: worker loop not seen for this long -> warning with its stack
WLOG = get_debug_log('worker')
_fast_clock = time.monotonic   # clock of the fast L3RTT phase limit (tests replace it)
STATUS_LOG = get_debug_log('status')
SNAP_WANT_TTL = 3.0       # s: a part is built only while a reader asked for it within this time
L4_REFUSED_LOG_S = 600.0  # s: a refused (blocked) L4 caller is logged at most this often


class _Heard:
    """Minimal peer stand-in for trace() of unconfigured broadcasters."""
    __slots__ = ('call', 'port_id')

    def __init__(self, call, port_id):
        self.call = call
        self.port_id = port_id


def lock_owner(lock) -> str:
    """'free' or the name of the thread holding an RLock (CPython repr: owner=<ident> count=<n>)."""
    text = repr(lock)
    if 'unlocked' in text:
        return 'free'
    names = {t.ident: t.name for t in threading.enumerate()}
    try:
        ident = int(text.split('owner=')[1].split()[0])
        count = text.split('count=')[1].split()[0]
    except (IndexError, ValueError):
        return text
    return f'held by {names.get(ident, ident)} (count {count})'


def _busy(fallback):
    """Entry point for other threads: if db.lock stays busy (RoutingBusy), return
    fallback() instead of blocking the caller (GUI, CLI, port thread)."""
    def deco(fnc):
        @functools.wraps(fnc)
        def wrapper(*args, **kwargs):
            try:
                return fnc(*args, **kwargs)
            except RoutingBusy:
                return fallback()
        return wrapper
    return deco


NO_PORT = -1        # NetRomL4Session without a port (outgoing circuits, unclear incoming neighbour)


def _port_of(peer):
    """port_id of a link, None when there is no link or no valid port id."""
    port = getattr(peer, 'port_id', None) if peer is not None else None
    return port if isinstance(port, int) and not isinstance(port, bool) and port >= 0 else None


def _circuit_port(cir):
    """Port of an incoming circuit: the link its CONREQ came over (cir.rx_peer), not the route back to the
    origin node - that node is only as claimed as the user call. None when unclear (security bug hunt R42)."""
    return _port_of(getattr(cir, 'rx_peer', None))


def _incoming_alive(cir, key) -> bool:
    """Caller holds db.lock: the incoming circuit is still the one the event was about.
    key None: called directly, without the worker (tests)."""
    if key is None:
        return getattr(cir, 'session', None) is None
    return (getattr(cir, 'attach_pending', False) and cir.state == CONNECTED
            and (cir.my_id, cir.created) == key and cir.session is None)


def _event_name(kind: str, arg) -> str:
    """ PRP-120 (live 2.127.97: the part 'events' up to 2.5 s): an L4 event for the slow round log """
    if kind == 'call':
        method = arg[0] if isinstance(arg, tuple) else arg
        return f'call:{method}'
    return kind


def _event_session(session, kind: str, arg):
    """ the session an L4 event went to (cir_data: the circuit's, None when it was gone) """
    if kind == 'cir_data':
        return getattr(arg[0], 'session', None)
    return session


def _cli_cmd(session) -> str:
    """ name of the last CLI command of an L4 session ('' without a CLI or before the first command) """
    name = getattr(getattr(session, 'cli', None), 'last_cmd', '')
    return name if isinstance(name, str) else ''


def _cmd_text(name: str) -> str:
    return f' (command {name})' if name else ''


class RoutingEngine:
    def __init__(self, popt_handler):
        self.popt = popt_handler
        self.db = RoutingDB()
        self.params = dict(DEFAULT_PARAMS)
        self.enabled = False
        self.node_call = ''
        self.alias = ''
        self.version_str = 'POPT' + VER.split('.')[1] if '.' in VER else 'POPT'
        self.bridge = RoutingBridge()
        self.links = LinkManager(self)
        self.lplus = LocalMeasure(self)
        self.flex = FlexNetL3(self)
        self.l3 = NetRomL3(self)
        self.l4 = NetRomL4(self)
        self.status_beacon = StatusBeacon(self)
        self.nrr = NetRomNRR(self)
        self.check = RouteCheck(self)    # route check / stabilisation (Phase 7)
        self.auto = AutoRoute(self)      # autorouting (TNN L4AUTO) with distance filter
        self.lock_seen = LockSeen()      # first-seen times of the locks (snapshot part 'locks')
        self.inventory = InventoryFeed()  # NET/ROM side of the network inventory (pulled)
        self.best = BestTracker()         # route audit E2: change of the best neighbour per destination
        self.axip_share = AxipShare(self)   # NETROM-107: several node programs behind one AXIP address
        self.axip_share.resolve = self._share_resolve
        self.flap_damp = FlapDamp(self)     # NETROM-110: flap damping of wobbly links (off by default)
        self.db.flap_damp = self.flap_damp
        self.stability = Stability()        # PRIO 96 stages A/B (ROUTING_STABILITAET.md), mode observe by default
        self.best.on_change = self.stability.best_changed
        self.db.stability = self.stability  # stage C/D in the choice (find_best) and the route table
        self.link_fault = LinkFault()     # PRIO 64 A1: disturbed L2 links count as quality 0 (params link_fault)
        self.reach = RoutingReach()       # P181: N- and autorouting links count once they hear us (routing.reach)
        self._dx_factor_query = None      # DX mode (core/dx_mode, DEV-Core): port_id -> NODES interval factor
        self._guard_errors = set()       # (step, error) already logged by _guarded()
        self._l4_refused = {}            # blocked L4 caller -> last log (monotonic), accept_l4()
        self._inventory_wanted = None    # monotonic time of the last take_inventory()
        # data/routing history (Phase 7): written only with a PoPT core (not in tests)
        self.history = RoutingHistory(os.path.join(CFG_data_path, 'routing'), enabled=popt_handler is not None)
        self.db.change_hook = self.history.on_change
        self.db.lock_hook = self.history.on_lock            # NETROM-119 lock log
        self.status_text = 'stopped'
        self.status_code = ('stopped', {})     # GUI: translated text (rt_engine_<code>)
        self.counters = {}
        self._user_rows_errors = set()     # causes already logged by user_rows()
        self.services = {}                 # uid -> ServiceLink (L4 service circuits, core/routing/l4_service.py)
        self._shutting_down = False        # PoPT ends (l4_shutdown_begin): no new L4 circuits
        self._calls_lock = threading.Lock()
        self._calls_waiting = 0           # run_locked() changes queued for the worker
        self.trace_buf = deque(maxlen=TRACE_MAX)
        self.heard_nodes = {}     # NODES broadcasters that are no configured link (info only)
        self.rx_gate_index = {}   # PRIO 112 3.5: (base call, port_id) -> links with rx_gate (lplus.tick builds it)
        self.l3heard = L3Heard()  # TNN L3MHEARD
        self.admin = RoutingAdmin(self)     # CLI/GUI configuration changes
        self.ip = IpService(self)           # IP over NET/ROM / AX.25 (TNN IPROUTE)
        self.db.on_nodes_lost = self._on_nodes_lost
        self._trace_seq = 0
        self._q = queue.Queue()
        # L4 session events (worker -> core thread): the sessions (CLI, GUI, PRP, AX.25 partner) are
        # never called by the worker under db.lock. FIFO over all circuits keeps the order per circuit.
        self._sess_events = deque()
        self._sess_lock = threading.Lock()          # guards the deque only
        self._sess_dispatch = threading.RLock()     # one dispatcher at a time (core / shutdown thread)
        self._core_ident = None                     # thread id of the core tasker (core_task)
        self._thread = None
        self._running = False
        self._t0 = time.monotonic()
        self._local_calls = frozenset()
        self._own_calls = frozenset()    # own_calls(): replaced as a whole on load_config
        self.virtual_ports = frozenset()    # ports without radio (Telnet): no links, no autorouting
        self._claim_map = {}            # (node_call, peer_call, port) -> True (read by port threads)
        self._snap_want = {}            # part -> monotonic time of the last request (GUI threads)
        self._published = None          # last published GUI snapshot (replaced as a whole)
        self._publish_next = 0.0
        self._beat = time.monotonic()   # worker loop heartbeat (core_task watchdog)
        self._stall_reported = False
        self._status_next = time.monotonic() + 60       # first status block one minute after start
        self._started = time.time()
        self._queue_warned = 0.0
        self.rx_peer = None             # worker: link of the L3 frame being processed (transit lock)
        self.rx_origin = ''             # worker: its L3 origin (transit_self_only)
        self.traffic = TrafficMeter(self._port_byte_counters if popt_handler is not None else None,
                                    self._port_info if popt_handler is not None else None)

    # ================================================================ lifecycle
    def start(self):
        if self.popt is not None:
            DEBUG_LOG.start()
        self.load_config()
        with self.db.lock:
            self._guarded('locks', self._locks)    # locks of the config: 'since start', later ones timed
        if self.history.enabled:
            # NETROM-119 / R50-LL-5: load the lock log before the worker starts (newest first stays right);
            # entries of load_config() stay behind the loaded, older ones
            try:
                loaded = self.history.load_locks(self.db.lock_log.ring.maxlen)
                fresh = list(self.db.lock_log.ring)
                self.db.lock_log.ring.clear()
                self.db.lock_log.extend(loaded)
                self.db.lock_log.extend(fresh)
            except Exception as ex:     # a broken file must not stop the start
                logger.warning(f'Routing: lock log not loaded: {ex!r}')
        self._running = True
        self._thread = threading.Thread(target=self._worker, name='RoutingWorker', daemon=True)
        self._thread.start()
        # own thread: the core thread may be the one that waits for the worker (NETROM-50)
        self._wd_thread = threading.Thread(target=self._watchdog_loop, name='RoutingWatchdog', daemon=True)
        self._wd_thread.start()
        if self.history.enabled:
            self.history.start()
        logger.info(f'Routing: started (node={self.node_call or "-"}, enabled={self.enabled})')

    def stop(self):
        self._running = False
        self._q.put(('stop',))
        if self._thread is not None:
            self._thread.join(timeout=2)
        # L4 events still queued (the GUI core loop may have ended before us): hand them over here
        self.dispatch_sessions()
        try:
            with read_lock(self.db, 'stop', STOP_WAIT):
                self.ip.stop()
                self._close_hour(partial=True)
        except RoutingBusy:
            # worker hangs with the lock: release the kernel interface anyway, skip the hour record
            logger.error(f'Routing: stop without db.lock (worker still holds it after {STOP_WAIT:.0f} s)')
            self.ip.stop()
        self.history.stop()
        if not self.admin.saver.flush(5.0):
            logger.error('Routing: config save still pending at stop')
        logger.info('Routing: stopped')
        if self.popt is not None:
            get_debug_log('cfg').info('routing engine stopped')
            DEBUG_LOG.stop()

    def reload_config(self, wait: float = 0.0):
        """Called by the GUI/CLI after the routing config was saved. wait > 0: block (not in
        the worker) until the worker has loaded it, at most `wait` seconds."""
        if wait <= 0 or not self._running or threading.current_thread() is self._thread:
            self._q.put(('reload',))
            return
        done = threading.Event()
        self._q.put(('reload', done))
        done.wait(wait)

    def load_config(self):
        from cfg.popt_config import POPT_CFG
        routing = local_link.node_routing_cfg(POPT_CFG)     # + NODES alias of the converse station
        with self.db.lock:
            autoipr_before = int(self.params.get('autoipr', 3))
            self.params = dict(routing.get('params', DEFAULT_PARAMS))
            self.db.max_nodes = int(self.params.get('max_nodes', 500))
            self.bridge = RoutingBridge(routing.get('bridge', {}))
            node_call = resolve_node_call(POPT_CFG, routing)
            self.enabled = bool(routing.get('enabled', False)) and bool(node_call)
            if node_call != self.node_call:
                for peer in self.db.peers:
                    if peer.conn is not None:
                        self.links.disconnect(peer, 'node call changed')
                for call in list(self.db.nodes):
                    self.ip.node_removed(call)
                self.db.nodes.clear()
                for peer in self.db.peers:
                    peer.routes.clear()
            self.node_call = node_call
            self.alias = routing.get('alias', '') or (node_call.split('-')[0][:6] if node_call else '')
            self.virtual_ports = self._find_virtual_ports(POPT_CFG)
            self.auto.configure(routing.get('auto', {}))
            self.axip_share.configure(routing.get('axip_share', {}))
            self.flap_damp.configure(routing.get('flap_damp', {}))
            self.stability.configure(routing.get('stability', {}))
            self.reach.configure(routing.get('reach', {}))
            peers = self.links.build_peers(routing) if self.enabled else []
            if self.enabled:
                peers = self.auto.merge(peers)
            else:
                self.auto.peers.clear()
            for peer in self.db.peers:
                if peer not in peers and peer.conn is not None:
                    self.links.disconnect(peer, 'link no longer in the config' if self.enabled else 'routing off')
            self.reach.prime(peers)                 # P181: no checked link counts before its first 10 s round
            self.db.set_peers(peers)
            self._guarded('stab_mark', self.stability.mark, peers)     # B15: quarantine by hand acts at once
            self._local_calls = frozenset(p.call for p in peers if p.internal)
            self._own_calls = frozenset(c for c in (norm_call(x) for x in (node_call, *self._local_calls)) if c)
            self.refresh_claim_map()
            if self.enabled:
                self._auto_recheck()
            self.links.setup_static_routes()
            self.check.configure(routing.get('check', {}))
            DEBUG_LOG.configure(routing.get('debug', {}))
            self.status_beacon.configure(routing.get('beacon', {}))
            check_cfg = routing.get('check', {})
            self.history.keep_days = int(check_cfg.get('keep_days', 180))
            self.history.enabled = bool(check_cfg.get('history', True)) and self.popt is not None
            if not node_call:
                stations = ', '.join(get_node_stations(POPT_CFG)) or '-'
                self.status_text = f'no node call (stations with CLI NODE: {stations})'
                self.status_code = ('no_node_call', dict(stations=stations))
            elif not self.enabled:
                self.status_text = 'disabled'
                self.status_code = ('disabled', {})
            else:
                self.status_text = 'running'
                self.status_code = ('running', {})
            self.db.log_change('cfg', f'config loaded: node={node_call} alias={self.alias} '
                                      f'links={len(peers)} status={self.status_text}')
            if self.ip.load_config(routing, autoipr_before) and self.enabled:
                # ccpipa(): tell the INP neighbours about our new IP
                for peer in self.db.peers:
                    if peer.is_up and peer.typ == INP:
                        self.l3.send_inp_nodebeacon(peer)

    # ================================================================ helpers
    def tic10(self) -> int:
        return int((time.monotonic() - self._t0) * 100) + 1

    @staticmethod
    def peer_ident(peer) -> int:
        """Number in our L3RTT frames to recognise the echo of this neighbour. A random value per neighbour,
        not id(peer): that sent a memory address of the PoPT process over the air (S1 capture review)."""
        ident = getattr(peer, 'rtt_ident', 0)
        if not ident:
            ident = secrets.randbits(47) | 1
            peer.rtt_ident = ident
        return ident

    def is_local_station(self, call: str) -> bool:
        return norm_call(call) in self._local_calls

    def _find_virtual_ports(self, popt_cfg) -> frozenset:
        """load_config(): virtual ports (Telnet) from the port config and the running ports.
        Without a PoPT handler (tests, simulation) there are none."""
        if self.popt is None:
            return frozenset()
        try:
            running = dict(getattr(getattr(self.popt, 'port_manager', None), 'ax25_ports', None) or {})
        except (TypeError, ValueError, RuntimeError):
            running = {}
        return frozenset(virtual_port_ids(popt_cfg.get_port_CFGs(), running))

    def is_own_call(self, call: str) -> bool:
        call = norm_call(call)
        return call == self.node_call or call in self._local_calls

    def external_local_peer(self, call: str):
        """Configured L/L+ link to a real (non PoPT) station: L4 circuits to it become AX.25 downlinks."""
        call = norm_call(call)
        for peer in self.db.peers:
            if (peer.call == call and peer.enabled and not peer.internal
                    and peer.soll_typ in LOCAL_TYPES):
                return peer
        return None

    def downlink_route(self, call: str):
        """AX.25 target for a destination that is no NET/ROM node (TNN l3_find_route()):
        a configured L/L+ station or a FlexNet destination. Returns dict(call, peer, digis)
        or None. For FlexNet the neighbour is added to the via path unless the destination
        lies in its SSID range."""
        call = norm_call(call)
        peer = self.external_local_peer(call)
        if peer is not None:
            return dict(call=call, peer=peer, digis=list(peer.digis))
        node = self.db.find_node(call)
        if node is None:
            return None
        quality, best = self.db.find_best(node.call, VC_FAR)
        if best is None or not quality or best.typ != FLEXNET or not best.is_up:
            return None
        digis = list(best.digis)
        base, ssid = split_call(call)
        nbase, nssid = split_call(best.call)
        if base != nbase or ssid < nssid or ssid > max(nssid, best.ssid_high):
            digis.append(best.call)
        if len(digis) > 8:
            return None
        return dict(call=call, peer=best, digis=digis)

    @_busy(lambda: [])
    def ui_axip_targets(self, port_id: int) -> list:
        """Port thread: AXIP addresses of the routing links on an AXIP port, for UI frames without an address of their
        own (STATUS/MAIL beacons ...): TNN sends broadcasts over AXIP to its routes. Fixed and learned links alike,
        each address once; [] if routing is off or the port has no link with an address."""
        if not self.enabled:
            return []
        with read_lock(self.db, 'ui_axip_targets', PORT_WAIT):
            peers = [peer for peer in self.db.peers
                     if peer.port_id == port_id and peer.enabled and not getattr(peer, 'internal', False)]
        out = []
        for peer in peers:
            addr = tuple(self.links.resolve_axip(peer))
            if addr and addr[0] and addr not in out:
                out.append(addr)
        return out

    @_busy(lambda: None)
    def digi_route(self, next_call: str):
        """Port thread: L2 frame with our node call as next digi (TNN istomev() /
        conl2()): AX.25 target for `next_call` (FlexNet destination or L/L+ station).
        Returns dict(call, port_id, digis, axip) or None."""
        if not self.enabled or not self.node_call:
            return None
        with read_lock(self.db, 'digi_route', PORT_WAIT):
            target = self.downlink_route(next_call)
            if target is None:
                return None
            peer = target['peer']
            axip = self.links.resolve_axip(peer) if self.links.is_axip_port(peer.port_id) else ('', 0)
            return dict(call=target['call'], port_id=peer.port_id, digis=list(target['digis']), axip=axip)

    @_busy(lambda: '')
    def l4_target(self, call: str) -> str:
        """Port thread: NET/ROM node for an L2 connect via our node call (TNN conprm2() CP_L4CON),
        '' if `call` is no reachable NET/ROM node."""
        if not self.enabled or not self.node_call:
            return ''
        with read_lock(self.db, 'l4_target', PORT_WAIT):
            node = self.db.find_node(call)
            if node is None or node.call == self.node_call or self.is_own_call(node.call):
                return ''
            quality, best = self.db.find_best(node.call)
            return node.call if best is not None and quality else ''

    def l2_uplink_to_l4(self, conn, dest: str, uplink_via: list):
        """Port thread: link an accepted AX.25 connection 'USER > DEST via ... NODECALL' with a
        NET/ROM L4 circuit to DEST (routing bridge FlexNet/L2 -> NET/ROM)."""
        from ax25.ax25_netrom.l4_session import NetRomL4Session
        user = norm_call(conn.to_call_str)
        session = NetRomL4Session(self.popt, dest_call=dest, own_call=user, port_id=conn.port_id)
        session.cli_remote = False          # pure transfer, no CLI on either side
        session.l2_uplink = True
        self.popt.connection_manager.l4_sessions[session.uid] = session
        session.LINK_Connection, session.is_link = conn, True
        conn.LINK_Connection, conn.is_link = session, True
        self.db.log_change('l4', f'L2 uplink {user} via {self.node_call} -> L4 {dest}')
        self._q.put(('l4_connect', session, dest, user, list(uplink_via)))

    @_busy(lambda: (None, 'NET/ROM routing busy, try again'))
    def cli_l4_connect(self, conn, dest: str):
        """CLI thread: node CLI 'C <node|alias>' (TNN ccpcon() -> L4 connect): link the user's
        AX.25 connection with a new NET/ROM circuit. On the circuit's end the user is
        returned to the node CLI. Returns (session | None, error text).
        A user port with a port filter (Telnet: link_ports, user decision 2026-12-19 'never send
        on locked ports') gets the best way over an allowed port, for every frame of the circuit."""
        from ax25.ax25_netrom.l4_session import NetRomL4Session
        if not self.enabled or not self.node_call:
            return None, 'NET/ROM routing is disabled'
        from UserDB.rights_manager import fixed_rights_level
        if fixed_rights_level(conn):       # telnet guest: no circuit under the claimed call (CLI-55 (A))
            logger.warning(f'L4 connect for unproven guest {getattr(conn, "to_call_str", "")} refused')
            return None, 'Not allowed'
        port_ok = user_port_filter(conn)
        with read_lock(self.db, 'cli_l4_connect', PORT_WAIT):
            node = self.db.find_node(dest) or self.db.find_alias(dest)
            if node is None or node.call == self.node_call or self.is_own_call(node.call):
                return None, ''
            quality, peer = self.db.find_best(node.call, DG, port_ok=port_ok)
            if peer is None or not quality:
                if port_ok is not None and self.db.find_best(node.call, DG)[0]:
                    return None, f'No route to {node.call} over an allowed port'
                return None, ''
            node_call, node_alias = node.call, node.alias
        user = norm_call(conn.to_call_str)
        session = NetRomL4Session(self.popt, dest_call=node_call, own_call=user, port_id=peer.port_id)
        session.cli_remote = False
        session.cli_uplink = True
        session.dest_alias = node_alias
        session.via_call = peer.call
        session.port_ok = port_ok
        self.popt.connection_manager.l4_sessions[session.uid] = session
        session.LINK_Connection, session.is_link = conn, True
        conn.LINK_Connection, conn.is_link = session, True
        self.db.log_change('l4', f'CLI {user} -> L4 {node_call}')
        self._q.put(('l4_connect', session, node_call, user))
        return session, ''

    def local_stations(self) -> list:
        """Any thread: the PoPT stations of this host as local link targets (also without
        NET/ROM routing): dict(call, alias, cli, hidden, enabled)."""
        from cfg.popt_config import POPT_CFG
        return local_link.local_stations(POPT_CFG, local_link.node_routing_cfg(POPT_CFG), self.node_call,
                                         self.alias)

    def local_connect(self, conn, dest: str):
        """CLI thread: link the user connection `conn` to the local station `dest` (call or
        alias), no frame on a port. (session, '') linked, (None, text) refused,
        (None, '') `dest` is no local station."""
        return local_link.connect(self, conn, dest)

    @_busy(lambda: None)
    def user_rows(self, timeout: float = READ_WAIT):
        """Any thread, read only (CLI 'USER', TNN l7user circuit lines): one dict per L4
        circuit in use and per local link (its user side). timeout: s to wait for db.lock
        (0 = do not wait, GUI); None if the lock stayed busy (not read; [] = no circuits). Keys: session, kind ('l4'|'local'),
        node ('ALIAS:CALL'), user, st ('SET'|'CON'|'DRQ'), win, rx (out of sequence frames),
        tx (unacknowledged frames), rtt (s, smoothed), time (s), chain (local chain), hidden."""
        from ax25.ax25_netrom.l4 import LINK_SETUP, CONNECTED, DISC_REQUEST
        states = {LINK_SETUP: 'SET', CONNECTED: 'CON', DISC_REQUEST: 'DRQ'}
        now = time.time()
        rows = []
        with read_lock(self.db, 'user_rows', timeout, quiet=True):
            for cir in self.l4.circuits:
                st = states.get(cir.state)
                if st is None:
                    continue
                node = self.db.find_node(cir.l3node)
                alias = node.alias if node is not None else ''
                rows.append(dict(session=cir.session, kind='l4',
                                 node=f'{alias}:{cir.l3node}' if alias else cir.l3node,
                                 user=cir.user_call, st=st, win=int(cir.window), rx=len(cir.rx_os),
                                 tx=cir.numtx, rtt=cir.srtt / 100.0, time=int(now - cir.created),
                                 chain=(), hidden=bool(node is not None and node.hidden)))
        try:
            cm = getattr(self.popt, 'connection_manager', None)
            sessions = list(dict(getattr(cm, 'l4_sessions', None) or {}).values())
            locals_ = [s for s in sessions if getattr(s, 'is_local_link', None) and s.cli_uplink
                       and not s.is_disco()]
            if not locals_:
                return rows
            stations = {st['call']: st for st in self.local_stations()}
            for ses in locals_:
                target = ses._wire
                call = norm_call(ses.to_call_str)
                st = stations.get(call)
                started = getattr(ses, 'time_start', None)
                rows.append(dict(session=ses, kind='local',
                                 node=local_link.station_str(st) if st is not None else call,
                                 user=norm_call(ses.my_call_str), st='CON', win=None, rx=None, tx=None, rtt=None,
                                 time=int((datetime.now() - started).total_seconds()) if started else None,
                                 chain=tuple(getattr(target, 'local_chain', ()) or ()),
                                 hidden=bool(st is not None and st['hidden'])))
        except Exception as ex:
            # a broken local link must not take the circuit list with it; the CLI/GUI may ask
            # often, so log each cause once (NETROM-32)
            cause = f'{type(ex).__name__}: {ex}'
            if cause not in self._user_rows_errors:
                self._user_rows_errors.add(cause)
                logger.error(f'Routing: user_rows local links failed: {ex}', exc_info=True)
        return rows

    def accept_l4(self, local_call: str, user_call: str, port_id=None, station: str = '') -> bool:
        """Worker: CONREQ of a NET/ROM circuit (refused with a choked CONACK on False). A blocked
        station (global block list, user DB, base call too) gets no circuit: neither a session on
        an own station nor a downlink (review L9). Then the allow list of the L3 neighbour's port
        (port_id, security system, off by default): user_call is only what the frame says, the list
        keeps casual users out, it is no protection against forged calls. port_id None: no allow
        list check (old callers). station: the CONREQ's destination (own station or downlink)."""
        if not self.enabled or getattr(self, '_shutting_down', False):     # test doubles: no flag
            return False
        try:
            from UserDB.rights_manager import is_blocked
            blocked = is_blocked(user_call)
        except Exception as ex:
            logger.error(f'Routing: L4 block check for {user_call} failed: {ex!r}', exc_info=True)
            blocked = True          # fail closed
        if blocked:
            now = time.monotonic()
            if now - self._l4_refused.get(user_call, -1e9) >= L4_REFUSED_LOG_S:
                if len(self._l4_refused) >= 200:
                    self._l4_refused.clear()
                self._l4_refused[user_call] = now
                logger.info(f'Routing: L4 connect {user_call} > {local_call} refused, station blocked')
            return False
        if port_id is None:
            return True
        try:
            from core.security import get_security
            verdict = get_security().call_allowed(int(port_id), user_call, kind='l4', station=station or local_call)
        except Exception as ex:
            # the API never raises; if it does, refuse (an error never means 'accepted', B-0318)
            log_throttled(logger, logging.ERROR, ('l4_allow', type(ex).__name__),
                          f'Routing: L4 allow list check for {user_call} failed: {ex!r}')
            verdict = 'reject'
        if verdict:
            # 'reject' and 'ignore' alike: choked CONACK (silence would only make the far end repeat).
            # call_allowed writes the logbook line and the event itself, only counted here
            self.stat('l4_not_allowed')
            return False
        return True

    def stat(self, name: str):
        self.counters[name] = self.counters.get(name, 0) + 1

    @staticmethod
    def transit_blocked(in_peer, out_peer, origin: str = '', dest: str = '') -> bool:
        """PoPT transit lock between two links (symmetric, config no_transit_with; an auto link
        with lock_transit_all is locked against every other link). A link with transit_self_only
        passes only traffic of the neighbour itself: to it (L3 destination) and from it (L3 origin).
        origin / dest: L3 addresses of the frame (unknown: a link with transit_self_only locks)."""
        if in_peer is None or out_peer is None or in_peer is out_peer:
            return False
        internal = getattr(in_peer, 'internal', False) or getattr(out_peer, 'internal', False)
        if (getattr(in_peer, 'lock_transit_all', False) or getattr(out_peer, 'lock_transit_all', False)) \
                and not internal:
            return True     # PoPT-own stations (internal links) are part of the own node
        if not internal:
            if getattr(out_peer, 'transit_self_only', False) and dest != out_peer.call:
                return True     # into the network behind the neighbour
            if getattr(in_peer, 'transit_self_only', False) and origin != in_peer.call:
                return True     # from the network behind the neighbour
        return out_peer.call in in_peer.no_transit_with or in_peer.call in out_peer.no_transit_with

    def _axip_lost(self, peer) -> bool:
        """ P181 / PRIO 44: axip_watch finding C blocks the AXIP address of this link (port key
        parm_axip_watch_block, off by default): it answers only right after its own transmission """
        query = getattr(self.get_port(peer.port_id), 'axip_unreachable', None)
        if not callable(query):
            return False            # no AXIP port: there is no finding C
        axip = getattr(peer, 'axip', ('', 0)) or ('', 0)
        try:
            return bool(query(ip=str(axip[0] or ''), call=str(peer.call)))
        except Exception as e:
            log_throttled(logger, logging.WARNING, ('axip_lost', int(peer.port_id)),
                          f'Routing: axip_watch query {peer.call} port {peer.port_id}: {e}')
            return False            # one port's error must not stop the round; the proof itself still decides

    def get_port(self, port_id: int):
        try:
            return self.popt.port_manager.ax25_ports.get(int(port_id))
        except Exception:
            return None

    def post(self, *event):
        self._q.put(event)

    def run_locked(self, fnc, who: str) -> bool:
        """Any thread (admin changes after a config save): run fnc() under db.lock now; if the
        lock stays busy for CLI_WAIT s, hand it to the worker (runs there as soon as it is
        free) instead of blocking the caller. While an older change still waits in the worker
        queue, a new one is queued behind it as well: changes always apply in order (the last
        one saved is the one in effect). True = done now, False = queued."""
        with self._calls_lock:
            if self._calls_waiting:
                self._calls_waiting += 1
                self._q.put(('call', fnc))
                return False
        try:
            with read_lock(self.db, who, CLI_WAIT):
                with self._calls_lock:
                    queued = self._calls_waiting > 0     # one was queued while we waited
                if not queued:
                    fnc()
                    return True
        except RoutingBusy:
            pass
        with self._calls_lock:
            self._calls_waiting += 1
            self._q.put(('call', fnc))
        return False

    def _run_call(self, fnc):
        """Worker: a change handed over by run_locked()."""
        try:
            fnc()
        finally:
            with self._calls_lock:
                self._calls_waiting = max(0, self._calls_waiting - 1)

    def trace(self, direction: str, peer, frame: bytes, size: int | None = None, kind: str = ''):
        """Debug monitor ring buffer (short summary, decoded lazily by the GUI) and traffic
        monitor. size: real length when frame is shortened, kind: traffic kind if not NET/ROM."""
        self._trace_seq += 1
        self.trace_buf.append((self._trace_seq, time.time(), direction, peer.call, peer.port_id, bytes(frame[:256])))
        if DEBUG_LOG.frames_on:
            DEBUG_LOG.frame(direction, peer.call, peer.port_id, frame, size)
        self.traffic.count(direction, peer.call, peer.port_id, frame, size=size, kind=kind)

    def count_traffic(self, direction: str, call: str, port_id: int, size: int, kind: str):
        """Traffic without a trace entry (received NODES UI of links, IP/ARP over AX.25)."""
        self.traffic.count(direction, call, port_id, b'', size=size, kind=kind)

    def _port_byte_counters(self) -> dict:
        mh = getattr(self.popt, 'get_MH', None)
        return mh.get_port_byte_counters() if mh is not None else {}

    @staticmethod
    def _port_info(port_id: int) -> tuple[str, int]:
        from cfg.popt_config import POPT_CFG
        cfg = POPT_CFG.get_port_CFG_fm_id(port_id) or {}
        return str(cfg.get('parm_PortName', '') or ''), int(cfg.get('parm_baud', 0) or 0)

    # ================================================================ port thread API
    def refresh_claim_map(self):
        """Worker: links whose incoming L2 connections are interlinks (read by port threads,
        replaced as a whole)."""
        self._claim_map = {(p.call, p.port_id): p for p in self.db.peers
                           if self.links.needs_l2_link(p) or (p.enabled and is_netrom_class(p.soll_typ))
                           or (p.enabled and getattr(p, 'auto', False))}

    def ctext_hold(self, conn) -> float:
        """Port thread (AX25Conn, after the UA of an incoming connection): seconds to hold back
        identification, C-Text and prompt (U-6). On a port with auto routing a node that connects the
        node call gets no text, like TNN: the first I-frame decides (PID 0xCF/0xCE -> claim_auto_link,
        anything else -> a person, send now); without such a frame the text goes out after this time.
        0 = send at once: routing off, outgoing or claimed connection, not the node call, port without
        auto routing (or virtual), own call, configured link, or a hold of 0 s for the port. The time is the
        port's own value (auto.ctext_hold) or by the port type and baud rate (U-6a: IP 3 s, radio up to
        1200 Bd 15 s, faster 6 s). Only reads, never raises."""
        try:
            if not self.enabled or not getattr(conn, 'is_incoming_conn', False):
                return 0.0
            if getattr(conn, 'l3_link', None) is not None:
                return 0.0
            if norm_call(conn.my_call_str) != self.node_call:
                return 0.0
            port_id = int(conn.port_id)
            if port_id in getattr(self, 'virtual_ports', ()) or not self.auto.mode(port_id):
                return 0.0
            call = norm_call(conn.to_call_str)
            if not call or self.is_own_call(call) or (call, port_id) in self._claim_map:
                return 0.0
            return float(self.ctext_hold_port(port_id))
        except Exception as ex:
            log_throttled(logger, logging.ERROR, ('ctext_hold', type(ex).__name__),
                          f'Routing: C-Text hold check failed: {ex!r}')
            return 0.0

    def ctext_hold_port(self, port_id: int) -> int:
        """C-Text hold of a port in s: its own value, else by its type and baud rate (port config)."""
        own = (self.auto.cfg.get('ctext_hold') or {}).get(int(port_id))
        if own is not None:
            return max(0, int(own))
        from cfg.popt_config import POPT_CFG
        return ctext_hold_default(POPT_CFG.get_port_CFG_fm_id(int(port_id)) or {})

    def port_typ(self, port_id) -> str:
        """Type of a port (parm_PortTyp: 'AXIP', 'KISSTCP' ...): the running port, else its config;
        '' unknown. Only reads, never raises."""
        port = self.get_port(port_id)
        typ = getattr(port, 'port_typ', '') if port is not None else ''
        if typ:
            return str(typ)
        try:
            from cfg.popt_config import POPT_CFG
            return str((POPT_CFG.get_port_CFG_fm_id(int(port_id)) or {}).get('parm_PortTyp', '') or '')
        except Exception as ex:
            log_throttled(logger, logging.WARNING, ('port_typ', type(ex).__name__),
                          f'Routing: type of port {port_id} unknown: {ex!r}')
            return ''

    def link_max_sabm(self, conn) -> int:
        """B1, for the AX.25 connection: most SABM of one connect try. Only for a routing link we
        call (l3_link set, outgoing); 0 = the port's N2. Only reads, never raises."""
        try:
            if getattr(conn, 'is_incoming_conn', True) or getattr(conn, 'l3_link', None) is not self:
                return 0
            return max(0, int(self.params.get('link_sabm', 0) or 0))
        except Exception as ex:
            log_throttled(logger, logging.ERROR, ('link_max_sabm', type(ex).__name__),
                          f'Routing: SABM limit check failed: {ex!r}')
            return 0

    def claim_auto_link(self, conn, pid: int, data: bytes = b''):
        """Port thread (AX25Conn RX): first I-frame with PID 0xCF/0xCE on an incoming connection
        to the node call that is no configured link. Autorouting (TNN L4AUTO): the connection
        becomes an interlink if the port mode and the distance filter allow it.
        Returns self (claimed), False (refused: the frame is kept for a recheck after a config
        change and not given to the CLI) or None (no autorouting on this connection).
        Port mode 0 refuses too (reason 'mode'): NET/ROM binary data to the node call is logged
        and dropped, never processed by the CLI."""
        if not self.enabled or not getattr(conn, 'is_incoming_conn', False):
            return None
        if norm_call(conn.my_call_str) != self.node_call:
            return None
        call, port_id = norm_call(conn.to_call_str), int(conn.port_id)
        self._q.put(('share_heard', call, port_id, getattr(conn, 'axip_add', None)))     # port thread: to the worker
        if self.axip_share.locked_call(call, port_id, getattr(conn, 'axip_add', None)):
            # NETROM-107: address locked (two node programs behind it): no auto link, ended with the reason
            if not getattr(conn, 'l3_disco_why', ''):
                mark_disco(conn, f'locked: {AXIP_HINT}')
                self.links.request('disconnect_conn', conn)
            return False
        typ, reason, km = self.auto.decide(call, port_id, int(pid))
        if typ is None:
            self._q.put(('auto_refused', call, port_id, reason, km, 'link', conn, int(pid), bytes(data)))
            return False
        self._q.put(('auto_link', conn, typ, km))
        return self

    # ---- global AutoRoute switch (GUI-103) -------------------------------------------
    def autoroute_on(self) -> bool:
        """Global AutoRoute switch, as the running engine has it. A plain attribute read: any thread
        (Tk polls it every second), never waits for a lock."""
        return self.auto.on

    def set_autoroute(self, on: bool, by: str = 'GUI'):
        """Global AutoRoute switch on/off (routing['auto']['enabled'], saved like the rest of the
        routing config, survives a restart). Off: no new auto links on any port, existing auto links
        are removed (like port mode 0), the port modes stay stored. On: refused incoming links that
        are still connected are decided again. Returns at once (no wait for the worker); the switch
        reads the new state at once."""
        self.admin.auto_enable(bool(on), by)

    def _auto_recheck(self):
        """Worker, after a config load: refused incoming links that are still connected are
        decided again with the new settings. TNN sends one L3RTT after the connect and waits up
        to 180 s (TNN N+ behaviour): the kept frame is processed now, so the neighbour gets its answer."""
        for conn, pid, data, typ, km in self.auto.recheck():
            conn.l3_link = self
            if self.auto.add(conn.to_call_str, int(conn.port_id), typ, km, 'link') is not None:
                mark = getattr(conn, 'hist_claimed', None)      # PRIO 118b: its CONN entry gets ROUTER
                if callable(mark):
                    mark()
                self._link_up(conn)
                if data:
                    self._handle(('rx', conn, pid, data))

    def claim_incoming_link(self, conn):
        """AX25Conn.__init__ (port thread): is this incoming connection a node interlink?"""
        if not self.enabled:
            return None
        if norm_call(conn.my_call_str) != self.node_call:
            return None
        peer = self._claim_map.get((norm_call(conn.to_call_str), int(conn.port_id)))
        if peer is None or not peer.enabled:
            return None
        self._q.put(('share_heard', peer.call, peer.port_id, getattr(conn, 'axip_add', None)))   # port thread
        return self

    def on_l3_link_up(self, conn):
        self._q.put(('link_up', conn))

    def on_l3_link_down(self, conn):
        self._q.put(('link_down', conn, str(getattr(conn, 'l2_end_reason', '') or ''), link_end_cause(conn)))

    def on_l3_link_reset(self, conn):
        self._q.put(('link_reset', conn))

    def on_l3_frame(self, conn, pid: int, data: bytes):
        self._q.put(('rx', conn, pid, data))

    def _heard_nodes_ui(self, port_id: int, conf: dict):
        call = str(conf.get('from_call_str', '')).upper()
        payload = bytes(conf.get('payload', b''))
        entry = self.heard_nodes.get((call, port_id))
        if entry is None:
            if len(self.heard_nodes) >= 200:
                oldest = min(self.heard_nodes, key=lambda k: self.heard_nodes[k]['last'])
                del self.heard_nodes[oldest]
            entry = self.heard_nodes[(call, port_id)] = dict(
                call=call, port_id=port_id, alias='', count=0, entries=0, first=time.time(), last=0.0, digis='')
        entry['count'] += 1
        entry['last'] = time.time()
        entry['digis'] = ' '.join(conf.get('via_calls_str', []) or [])
        entry['digis_h'] = [call for call, bit in conf.get('via_calls_str_c_bit', []) or [] if bit]  # repeated
        try:
            dec = codec.decode_nodes_broadcast(payload)
            entry['alias'] = dec.get('node_id', '') or entry['alias']
            entry['entries'] = int(dec.get('entry_count', 0))
        except Exception as ex:
            entry['error'] = str(ex)
        self.trace('RXUI?', _Heard(call, port_id), payload)

    def heard_peer(self, port_ids, frame_conf: dict):
        """ port thread, every received frame (PRIO 112, linkprobe_lmin.md 3.5): notes the time for a link that
            measures only after reception. One dict lookup, no queue, no log; nothing to do without such links """
        if self.reach.index:
            self.reach.rx_l2(port_ids, frame_conf, self.is_own_call)     # P181: an answer of a checked link
        index = self.rx_gate_index
        if not index:
            return
        base = str(frame_conf.get('from_call', '')).upper()
        for port_id in port_ids:
            for peer in index.get((base, port_id), ()):
                if self.lplus.counts(peer, frame_conf):
                    peer.heard_t = self.lplus.now()

    def on_ui_frame(self, port_id: int, frame_conf: dict):
        if not self.enabled:
            return
        dest = str(frame_conf.get('to_call_str', '')).upper()
        # NET/ROM UI to "NODES" or directly to us (THENETMOD bakes to the peer call)
        if dest != codec.NODES_CALL and dest != self.node_call:
            return
        self._q.put(('ui', port_id, frame_conf))

    def on_ip_ui(self, port_id: int, pid: int, frame_conf: dict):
        """Port thread: UI frame with PID IP/ARP (TNN does not bind them to a
        neighbour). Only for our node call (IP, ARP) or QST (ARP request), fully digipeated."""
        if not self.enabled or not self.node_call:
            return
        dest = str(frame_conf.get('to_call_str', '')).upper()
        if dest != self.node_call and not (pid == PID_ARP and dest == QST_CALL):
            return
        if not all(bit for _call, bit in frame_conf.get('via_calls_str_c_bit', [])):
            return
        self._q.put(('ip_ui', port_id, pid, frame_conf))

    # ================================================================ core thread
    def in_core_thread(self) -> bool:
        """Is the caller the core tasker thread (the one that runs core_task)?"""
        return self._core_ident is not None and self._core_ident == threading.get_ident()

    def core_task(self):
        """ Core thread (core tasker _routing_task). Time budget CORE_BUDGET_S (B-live 2.127.88: 2.5 s in one
        round held the AX.25 timers): L4 events and session crons stop when it is used up, the rest runs in the
        next round (events in their order, sessions round robin). A round over CORE_SLOW_S logs its parts. """
        self._core_ident = threading.get_ident()
        clock = time.monotonic
        start = clock()
        deadline = start + CORE_BUDGET_S
        parts = {}
        self._slow_event = (0.0, '', '', '')     # PRP-120: the slowest L4 event of this round (dispatch_sessions)
        dispatch = getattr(self, 'dispatch_sessions', None)     # test doubles of the engine have none
        if dispatch is not None:
            dispatch(deadline=deadline)     # L4 events of the worker first (sessions and services)
        parts['events'] = clock() - start
        mark = clock()
        self.links.core_task()
        parts['links'] = clock() - mark
        mark = clock()
        services = getattr(self, 'services', None) or {}     # test doubles of the engine have none
        for uid, service in list(services.items()):
            service.dispatch()              # owner callbacks: core thread, never under db.lock
            if service.ended:
                services.pop(uid, None)
        parts['services'] = clock() - mark
        slowest = RoutingEngine._sessions_cron(self, deadline)     # also for test doubles of the engine
        total = clock() - start
        if total >= CORE_SLOW_S:
            parts['sessions'] = total - sum(parts.values())
            text = ', '.join(f'{k} {v:.2f}' for k, v in parts.items())
            what = f'; slowest session {slowest[1]} {slowest[2]} {slowest[0]:.2f} s' if slowest[1] else ''
            what += _cmd_text(slowest[3]) if slowest[1] else ''
            event = self._slow_event
            if event[1]:
                what += f'; slowest event {event[1]} {event[2]} {event[0]:.2f} s{_cmd_text(event[3])}'
            log_throttled(logger, logging.WARNING, ('routing_core_slow',),
                          f'Routing: core task {total:.2f} s ({text}){what}')

    def _sessions_cron(self, deadline: float) -> tuple:
        """ cron (and CLI cron) of the L4 sessions, round robin from where the last round stopped, until
        deadline. (seconds, uid, part, last CLI command) of the slowest one. """
        cm = getattr(self.popt, 'connection_manager', None)
        sessions = list(getattr(cm, 'l4_sessions', {}).values())
        slowest = (0.0, '', '', '')
        if not sessions:
            return slowest
        first = getattr(self, '_cron_next', 0) % len(sessions)
        done = 0
        for session in sessions[first:] + sessions[:first]:
            if done and time.monotonic() >= deadline:
                break           # budget used up: the others first in the next round
            done += 1
            if session.is_disco():
                continue
            mark = time.monotonic()
            part = 'bbs' if getattr(session, 'bbs_connection', None) is not None else 'cron'
            try:
                session.cron()
            except Exception as ex:
                logger.exception(f'Routing: L4 session cron error: {ex}')
            if not (getattr(session, 'downlink', False) or getattr(session, 'bbs_connection', None) is not None):
                # downlink / BBS forward: no CLI (like AX25Conn._app_cron)
                try:
                    if session.ft_obj is None and session.pipe is None:
                        part = 'cli'
                        session.cli.cli_cron()
                except Exception as ex:
                    logger.exception(f'Routing: L4 session CLI cron error: {ex}')
            took = time.monotonic() - mark
            if took > slowest[0]:
                slowest = (took, str(getattr(session, 'uid', '?')), part, _cli_cmd(session))
        self._cron_next = first + done
        return slowest

    def _watchdog_loop(self):
        """Watchdog thread: checks the worker once a second (never takes db.lock)."""
        while self._running:
            time.sleep(WATCHDOG_EVERY)
            try:
                self._watchdog()
            except Exception as ex:
                logger.error(f'Routing: watchdog failed: {ex}', exc_info=True)

    def _watchdog(self):
        """Watchdog thread: the worker loop runs at least every 50 ms. If it was not seen for
        STALL_WARN s (blocked under or waiting for db.lock, deadlock, endless loop), log once
        the stacks of ALL threads and the owner of db.lock (ERROR, PoPT log and routing.log)."""
        if not self._running or self._thread is None:
            return
        idle = time.monotonic() - self._beat
        if idle < STALL_WARN:
            if self._stall_reported:
                self._stall_reported = False
                WLOG.warning('routing worker runs again')
            return
        if self._stall_reported:
            return
        self._stall_reported = True
        text = (f'routing worker stalled for {idle:.0f} s, queue={self._q.qsize()}, '
                f'alive={self._thread.is_alive()}, db.lock: {lock_owner(self.db.lock)}\n'
                f'{thread_dump()}')
        WLOG.error(text)            # also forwarded into the PoPT log (WARNING and above)

    def _handle_timed(self, event):
        t0 = time.monotonic()
        self._handle(event)
        took = time.monotonic() - t0
        if took >= SLOW_EVENT:
            WLOG.warning(f'slow event {event[0]}: {took:.2f} s')

    # ================================================================ worker
    def _worker(self):
        next_sec = time.monotonic() + 1
        second = 0
        while self._running:
            self._beat = time.monotonic()
            try:
                event = self._q.get(timeout=0.05)
            except queue.Empty:
                event = None
            try:
                with self.db.lock:
                    if event is not None:
                        if event[0] == 'stop':
                            break
                        self._handle_timed(event)
                        # drain what is already there before timers
                        while not self._q.empty():
                            event = self._q.get_nowait()
                            if event[0] == 'stop':
                                self._running = False
                                break
                            self._handle_timed(event)
                        backlog = self._q.qsize()
                        if backlog >= QUEUE_WARN and time.monotonic() - self._queue_warned > 60:
                            self._queue_warned = time.monotonic()
                            WLOG.warning(f'worker queue backlog {backlog} events')
                    if self.enabled:
                        self.l4.fast_service()
                    now = time.monotonic()
                    if now >= next_sec:
                        next_sec = now + 1
                        second += 1
                        if self.enabled:
                            self._second_tick(second)
                # PRIO 131: published after the round, the lock free - the snapshot takes it in short holds
                if now >= self._publish_next:
                    self._publish_snapshot(now)
            except Exception as ex:
                logger.exception(f'Routing worker error in event '
                                 f'{event[0] if isinstance(event, tuple) and event else "-"}: {ex}')
        logger.info('Routing: worker stopped')

    def _second_tick(self, second: int):
        self._guarded('axip_share', self._axip_share_tick)
        self._guarded('flap_damp', self._flap_damp_tick)
        self.links.tick()
        self.auto.tick(time.time())
        self.lplus.tick()
        self.flex.service()
        self.l3.l3rtt_service()
        self._guarded('link_fault', self.link_fault.update, self.db.peers, self.get_port, self.db.log_change,
                      bool(self.params.get('link_fault', 0)))
        self.l4.second_tick()
        self.l4.node_gone_service()
        self.nrr.second_tick()
        ip_second = getattr(self.ip, 'second_tick', None)
        if ip_second is not None:
            ip_second()                     # IP reassembly timeout (cheap with no buffers)
        self.check.tick()
        self._guarded('status_beacon', self.status_beacon.tick)
        if second % 10 == 0:
            self._guarded('reach', self.reach.update, self.db.peers, self.db.log_change, self.links.connect_on_demand,
                          self._axip_lost)
            for peer in self.db.peers:
                self.l3.brosrv10(peer)
            self._guarded('locks', self._locks)     # first-seen times of new locks (10 s resolution)
        if second % 30 == 0:
            self._guarded('node_call', self._check_node_call)
        if second % 60 == 0:
            if THENETMOD:
                self.l3.broadcast_bake()
                self.l3.obs_tick()
            self.db.minute_tick(self.params['l3_max_lt'])
            self._guarded('stability', self.stability.minute)      # PRIO 96 7.2 releases, 6.2 hold ends
            self._guarded('stab_mark', self.stability.mark, self.db.peers)     # B15: the export filter of quarantine
            self._guarded('stab_pn', self._stab_pn)          # B15 7.6: PN to the own sysop (switch, off)
            self._guarded('best', self._best_update)
            self.db.drop_unreachable_nodes()         # lost nodes: _on_nodes_lost
            self.ip.minute_tick()
            self.traffic.minute_tick()
            if self._inventory_wanted is not None and time.monotonic() - self._inventory_wanted < INVENTORY_IDLE:
                self._guarded('inventory', self.inventory.update, self)   # only while a taker collects
            self.history.hour.nodes(len(self.db.nodes))
            for peer in self.db.peers:
                self.history.hour.link_minute(peer.call, peer.is_up)
            self._status_tick()
            if self.history.hour_due(time.time()):
                self._close_hour()

    # ================================================================ status block (routing.log)
    def _status_tick(self):
        """Worker, every minute: status block every status_min minutes (0 = off)."""
        minutes = DEBUG_LOG.cfg.get('status_min', 15)
        now = time.monotonic()
        if not minutes or now < self._status_next:
            return
        self._status_next = now + minutes * 60
        try:
            STATUS_LOG.info(self.status_block())
        except Exception as ex:
            WLOG.error(f'status block failed: {ex}', exc_info=True)

    def status_block(self) -> str:
        """Worker (db.lock held): links, counters, queue, check and autorouting in a few lines, so
        the state before a failure can be read from routing.log. No AXIP addresses."""
        db = self.db
        peers = list(db.peers)
        up = sum(1 for p in peers if p.is_up)
        routes = sum(len(p.routes) for p in peers)
        check = self.check.counts()
        budget = self.check.cfg.get('bytes_hour', 0)
        uptime = int(time.time() - self._started)
        lines = [f'STATUS up {uptime // 3600}h{uptime % 3600 // 60:02d}m  links {up}/{len(peers)} '
                 f'(auto {len(self.auto.peers)}, refused {len(self.auto.refused)})  nodes {len(db.nodes)}  '
                 f'routes {routes}  circuits {len(self.l4.active())}  queue {self._q.qsize()}  '
                 f'threads {threading.active_count()}',
                 f'  check {" ".join(f"{k}={v}" for k, v in check.items())}  '
                 f'budget {self.check.used_bytes()}/{budget} B  nrr pending {len(self.check.pending)}  '
                 f'pause {self.check.pause or "-"}',
                 f'  {"link":<10} {"port":>4} {"typ":<5} {"state":<10} {"q":>4} {"my":>4} {"his":>4} {"rts":>3} '
                 f'{"rx_fr":>6} {"tx_fr":>6} {"rx_b":>8} {"tx_b":>8} {"err":>3} {"tmo":>3} {"rst":>3} '
                 f'flags / last error']
        flaps, _rest = self.flap_report(1, 5)
        if flaps:
            lines.insert(2, '  flapping 1h: ' + '  '.join(
                f'{node} x{count}' + (f' via {link}' if link else '') for node, count, link in flaps))
        for p in sorted(peers, key=lambda x: (x.port_id, x.call)):
            st = p.stats
            flags = [name for name, on in (('auto', p.auto), ('off', not p.enabled),
                                           ('lockexp', p.lock_export_all), ('locktra', p.lock_transit_all),
                                           ('int', p.internal),
                                           ('inp?', getattr(p, 'inp_hint', False))) if on]
            if p.last_error:
                flags.append(f'"{str(p.last_error)[:60]}"')
            lines.append(f'  {p.call:<10} {p.port_id:>4} {p.type_code:<2}/{p.soll_code:<2} {p.link_state:<10} '
                         f'{p.quality:>4} {p.my_quality:>4} {p.his_quality:>4} {p.num_routes:>3} '
                         f'{st.get("rx_frames", 0):>6} {st.get("tx_frames", 0):>6} '
                         f'{st.get("rx_bytes", 0):>8} {st.get("tx_bytes", 0):>8} '
                         f'{st.get("errors", 0):>3} {st.get("timeouts", 0):>3} {st.get("resets", 0):>3} '
                         f'{" ".join(flags)}'.rstrip())
        return '\n'.join(lines)

    def _close_hour(self, partial: bool = False):
        """Worker: hour record for data/routing (counters, check states, traffic of the hour)."""
        self.history.close_hour(time.time(), len(self.db.nodes), sum(1 for p in self.db.peers if p.is_up),
                                self.check.counts(), self.traffic.take_hour(), partial=partial,
                                via=self.best_link_call, stability=self._stability_hour())

    def _stability_hour(self) -> dict:
        """ PRIO 96: the stage A record of the hour that closes (never raises: counting never acts) """
        try:
            return self.stability.record_for(int(self.history.hour.start // 3600))
        except Exception:       # noqa: BLE001  stability: counting never acts, send checks fail closed
            return {}

    def best_link_call(self, node: str) -> str:
        """Worker (db.lock held): call of the link of the best route to node, '' = none."""
        quality, peer = self.db.find_best(node, DG)
        return peer.call if peer is not None and quality else ''

    def flap_report(self, hours: int = 1, num: int = 20) -> tuple:
        """Worker (db.lock held): ([(node, flaps, link)], rest) of the last `hours` hours (running
        hour included), most flaps first; rest = flaps of the nodes not listed. Link: best route
        now, else the one at the end of the hour."""
        flaps, via, rest = self.history.recent_flaps(hours)
        ranked = sorted(flaps.items(), key=lambda item: (-item[1], item[0]))
        num = max(1, int(num))
        rest += sum(count for _node, count in ranked[num:])
        return [(node, count, self.best_link_call(node) or via.get(node, ''))
                for node, count in ranked[:num]], rest

    def _handle(self, event):
        kind = event[0]
        if kind == 'rx':
            _, conn, pid, data = event
            peer = self.db.find_peer_by_conn(conn) or self._second_link(conn) or self._attach(conn)
            if peer is None:
                return
            if pid == codec.NETROM_PID and peer.typ != FLEXNET:
                self.l3.rx_frame(peer, data)
            elif pid == FLEXNET_PID and peer.typ == FLEXNET:
                self.flex.rx(peer, data)
            elif pid in (PID_IP, PID_ARP):
                # TNN: IP/ARP on an interlink is allowed
                self.ip.rx_ax25(peer.port_id, pid, data, peer.call)
            else:
                self.stat(f'rx_pid_{pid:02x}')
        elif kind == 'auto_link':
            _, conn, typ, km = event
            self.reach.l2_link(conn.to_call_str, int(conn.port_id))    # its I frame acknowledged our UA
            if self.auto.add(conn.to_call_str, int(conn.port_id), typ, km, 'link') is not None:
                self._link_up(conn)
        elif kind == 'auto_refused':
            self.auto.refuse(*event[1:])
        elif kind == 'share_heard':
            self.axip_share.heard(*event[1:])
        elif kind == 'ui':
            _, port_id, conf = event
            if not conf.get('via_calls_str'):       # a digipeated UI is not sent by the station at the address
                self.axip_share.heard(conf.get('from_call_str', ''), port_id, conf.get('axip_add'))
            peer = self.db.find_peer(conf.get('from_call_str', ''), port_id)
            if peer is None and not conf.get('via_calls_str'):
                peer = self._auto_from_nodes(port_id, conf)
            if peer is not None and peer.enabled and not peer.internal:
                self.links.heard(peer, 'UI')
            if peer is None or not peer.enabled or peer.internal:
                # TNN ignores NODES from stations that are no configured link; we only
                # remember them (GUI 'heard NODES', helps to add links) and never route.
                self.stat('nodes_ui_ignored')
                self._heard_nodes_ui(port_id, conf)
                return
            if conf.get('via_calls_str'):
                self.stat('nodes_ui_digipeated')   # only direct broadcasts (TNN: sdl3ui to NODES)
                return
            payload = bytes(conf.get('payload', b''))
            self.count_traffic('RX', peer.call, peer.port_id, len(payload), 'nodes')
            self.l3.rx_ui_broadcast(peer, payload)
            if payload[:1] == bytes([codec.NODES_SIGNATURE]):
                self.axip_share.broadcast_ui(peer, port_id, conf.get('axip_add'))   # only over its own link
        elif kind == 'ip_ui':
            _, port_id, pid, conf = event
            self.ip.rx_ax25(port_id, pid, bytes(conf.get('payload', b'')), str(conf.get('from_call_str', '')).upper(),
                            single_frame=True)
        elif kind == 'ip_kernel_rx':
            self.ip.kernel_rx(event[1])
        elif kind == 'link_up':
            self._link_up(event[1])
        elif kind == 'link_down':
            self._link_down(event[1], event[2] if len(event) > 2 else '', event[3] if len(event) > 3 else '')
        elif kind == 'link_reset':
            self._link_reset(event[1])
        elif kind == 'link_connecting':
            _, peer, conn = event
            peer.conn = conn
        elif kind == 'link_port_wait':
            # NETROM-105: the port restarts: the try does not count, the link is set up when it runs again
            peer = event[1]
            peer.set_link_state('down')
            peer.connect_tries = max(0, peer.connect_tries - 1)
            peer.next_connect = 0.0
            peer.port_wait = True
            undo = getattr(self.history, 'link_try_undo', None)
            if undo is not None:
                undo(peer.call)             # the neighbour audit counts no attempt either (review DEV-AX25)
        elif kind == 'link_failed':
            _, peer, text = event
            if peer.conn is not None and text:      # '' = switched off (link_manager._connect): down
                # CORE-339: our connect lost against the neighbour's (the port found the address in use, the
                # neighbour's link was taken up in between): that link stands, the failed try is no link down
                get_debug_log('link').info('connect %s port %s: %s - the link of the neighbour stands', peer.call,
                                           peer.port_id, text)
                return
            peer.set_link_state('down')
            peer.demand_queue.clear()
            peer.last_error = text
        elif kind == 'lplus':
            self.lplus.event(*event[1:])
        elif kind == 'reload':
            self.load_config()
            self._publish_next = 0.0        # show the new config at once
            if len(event) > 1 and event[1] is not None:
                event[1].set()
        elif kind == 'l4_downlink':
            self.l4.downlink_result(event[1], bool(event[2]))
        elif kind == 'gui':
            self._gui_action(*event[1:])
        elif kind == 'call':
            self._run_call(event[1])
        elif kind == 'l4_shutdown':
            self._l4_shutdown(event[1])
        elif kind == 'peer_quality':
            self._set_peer_quality(*event[1:])
        elif kind == 'l4_connect':
            session, dest, user_call = event[1:4]
            uplink_via = event[4] if len(event) > 4 else None
            if getattr(session, 'end_pending', False) is True or getattr(session, '_disconnected', False) is True:
                return                      # ended before the worker came to it (end_session)
            if getattr(self, '_shutting_down', False):            # PoPT ends: no new circuit (PRIO 34)
                self._session_ended(session, 'failure')
                return
            cir = self.l4.connect(session, dest, user_call, uplink_via=uplink_via,
                                  port_ok=getattr(session, 'port_ok', None))
            if cir is None:
                self._session_ended(session, 'failure')
            else:
                session.circuit = cir

    def _auto_from_nodes(self, port_id: int, conf: dict):
        """Worker: NODES broadcast of an unknown station - autorouting (TNN L4AUTO) may add it."""
        if not self.auto.on or not self.auto.mode(port_id):
            return None
        call = norm_call(conf.get('from_call_str', ''))
        typ, reason, km = self.auto.decide(call, port_id, codec.NETROM_PID)
        if typ is None:
            if reason not in ('mode', 'off', 'own'):
                self.auto.refuse(call, port_id, reason, km, 'nodes')
            return None
        # P181: a stranger is heard first; with auto_mode strict it becomes a link only once it proved to hear us
        self.reach.proofs.seen(call, port_id)
        if self._names_us(bytes(conf.get('payload', b''))):
            self.reach.nodes_named_us(call, port_id)
        if self.reach.auto_mode_for(call, port_id) == 'strict':
            ok, why = self.reach.proofs.state(call, port_id)
            if not ok:
                self.auto.refuse(call, port_id, why, km, 'nodes')
                return None
        return self.auto.add(call, port_id, typ, km, 'nodes')

    def _names_us(self, payload: bytes) -> bool:
        """ P181: a NODES broadcast with an entry 'destination = us, best neighbour = us' (it heard us) """
        if len(payload) < 7 or payload[0] != codec.NODES_SIGNATURE:
            return False
        try:
            entries = codec.decode_nodes_entries(payload[7:])
        except Exception:       # noqa: BLE001  a broken broadcast proves nothing
            return False
        return any(self.is_own_call(e.get('dest_call', '')) and self.is_own_call(e.get('best_neighbor_call', ''))
                   for e in entries)

    def _set_peer_quality(self, call: str, port_id: int, quality: int):
        """TNN ROUTES L4 parameters (THENETMOD): QUAL=10..255 for a THENET link, out of range only
        repairs an unusable quality (worqua)."""
        peer = self.db.find_peer(call, port_id)
        if peer is None or peer.typ != THENET:
            return
        if 9 < quality < 256:
            peer.quality = quality
        elif peer.quality < 1:
            peer.quality = int(self.params.get('min_quality', 0))
        self.db.log_change('link', f'{peer.call}: quality set to {peer.quality} by sysop')

    def _gui_action(self, action: str, arg1, arg2):
        if action == 'axip_unlock':
            # NETROM-107: release by hand (GUI-2 button, CLI ROUTING UNLOCK): arg1 call, arg2 port or None
            # arg1 a call of the lock or its address 'ip:port' (SECURITY>NETROM-15: by the lock, not the mapping)
            for key in self.axip_share.unlock(str(arg1), None if arg2 is None else int(arg2), 'sysop'):
                self.db.log_change('link', f'{arg1} port {key[0]}: released by sysop')
            return
        if action == 'l4_disc':
            if 0 <= int(arg1) < len(self.l4.circuits):
                self.l4.request_disconnect(self.l4.circuits[int(arg1)])
            return
        peer = self.db.find_peer(arg1, arg2)
        if peer is None:
            return
        if action == 'measure' and peer.is_up and is_netrom_class(peer.typ):
            peer.rttstart = 0
            self.l3.send_l3srtt_frame(peer)
        elif action in ('measure', 'reconnect') and not peer.is_up and peer.conn is None:
            # sysop: connect now, whatever the pause after failed tries (B1)
            self.links.reset_tries(peer)
            self.db.log_change('link', f'{peer.call}: connect now by sysop')
        elif action == 'disconnect':
            peer.next_connect = time.time() + 60
            self.links.disconnect(peer, 'by sysop')
            self.db.log_change('link', f'{peer.call}: disconnect by sysop')

    def _attach(self, conn):
        peer = self.db.find_peer(conn.to_call_str, conn.port_id)
        if peer is None:
            return None
        if (self.axip_share.locked(peer) or (self.axip_share.held(peer) and peer.conn is not conn)) \
                and self.axip_share.locked_call(peer.call, peer.port_id, getattr(conn, 'axip_add', None)):
            # H48F-CORE-1: only a link FROM the locked address is refused; the call from a new address comes up
            # NETROM-107: the address is locked (two node programs behind it): the link does not come up; a held
            # call (no anomaly on its own link, variant b) keeps a running link but gets no new one
            if not getattr(conn, 'l3_disco_why', ''):
                mark_disco(conn, f'locked: {AXIP_HINT}')
                self.links.request('disconnect_conn', conn)
                self.db.log_change('link', f'{peer.call} port {peer.port_id}: locked, link not taken up')
            return None
        if peer.conn is not None and peer.conn is not conn:
            logger.info(f'Routing: {peer.call} new L2 link replaces the old one')
        peer.conn = conn
        return peer

    def _second_link(self, conn):
        """NETROM-105: the neighbour whose link is up on another L2 connection than this one, else None. Its
        frames on the second connection are its frames: taken, but the link stays on the first (before, every
        frame moved the link to the connection it came on)."""
        peer = self.db.find_peer(conn.to_call_str, conn.port_id)
        if peer is None or peer.conn is None or peer.conn is conn or not peer.is_up:
            return None
        if int(getattr(peer.conn, 'l3_state_id', 5) or 0) < 5:
            return None                 # the first one is gone already
        return peer

    def _axip_share_tick(self):
        """NETROM-107: rechecks of locked addresses; the link rows of the snapshot get their state"""
        self.axip_share.tick()
        for peer in self.db.peers:
            peer.share = self.axip_share.snapshot(peer)

    def _flap_damp_tick(self):
        """NETROM-110: halving steps of damped links; the link rows of the snapshot get their state"""
        self.flap_damp.tick()
        for peer in self.db.peers:
            peer.flap = self.flap_damp.snapshot(peer)

    def _share_resolve(self, port_id, host: str) -> str:
        """NETROM-107 (Testwache H48-CORE-3): IP of a link host name from the AXIP port's cache, no DNS lookup
        (worker and port thread). The port resolves it before it sends, so a standing link has it."""
        hosts = getattr(self.get_port(port_id), '__dict__', {}).get('_axip_hosts')
        peek = getattr(hosts, 'peek', None)
        return (peek(host) or '') if callable(peek) else ''

    def share_broadcast(self, peer):
        """NETROM-107: a broadcast of this neighbour came over its link (INP RIF, TNN BROAD, NODES in I)"""
        conn = peer.conn
        if conn is not None:
            self.axip_share.broadcast(peer.call, peer.port_id, getattr(conn, 'axip_add', None))

    def _link_caller(self, conn) -> str:
        """call of the side that set this L2 link up (NETROM-105 tie-break)"""
        if getattr(conn, 'is_incoming_conn', False):
            return norm_call(conn.to_call_str)
        return norm_call(getattr(conn, 'my_call_str', '') or self.node_call)

    def _link_up(self, conn):
        off = self.db.find_peer(conn.to_call_str, conn.port_id)
        if off is not None and not off.enabled and not off.internal:
            # a switched-off link never becomes active (connect request queued before the
            # switch-off, connection claimed meanwhile): drop the L2 link, keep the peer down
            mark_disco(conn, 'link switched off')
            self.links.request('disconnect_conn', conn)
            self.db.log_change('link', f'{off.call} port {off.port_id}: switched off, link not taken up')
            return
        old = self._second_link(conn)
        if old is not None:
            # NETROM-105 (operation 2.127.63): the neighbour calls us while our link to it stands (both set up at
            # the same time). For TNN that is one L2 link, a SABM on it a link reset (routes kept, timeout 4); the
            # routes were dropped here. Now: the new link takes over like a link reset, the old one is ended
            # Which one stays must not depend on the side (a PoPT neighbour decides the same): the link set up by
            # the lower call; set up by the same side twice: the new one (the caller has given up the old one)
            prev = old.conn
            how = 'in' if getattr(conn, 'is_incoming_conn', False) else 'out'
            if self._link_caller(conn) <= self._link_caller(prev):
                if self._attach(conn) is None:
                    return      # H48F-CORE-3: refused (held call): the running link stays, nothing replaced
                mark_disco(prev, 'replaced by a second L2 link')
                self.links.request('disconnect_conn', prev)
                self.db.log_change('link', f'{old.call} port {old.port_id}: second L2 link ({how}) replaces the '
                                           f'old one, routes kept')
                self._link_reset(conn)
            else:
                mark_disco(conn, 'second L2 link, the old one stays')
                self.links.request('disconnect_conn', conn)
                self.db.log_change('link', f'{old.call} port {old.port_id}: second L2 link ({how}) ended, the old '
                                           f'one stays')
            return
        peer = self._attach(conn)
        if peer is None:
            return
        peer.set_link_state('up')
        peer.connect_tries = 0
        peer.last_error = ''
        if peer.typ == FLEXNET:
            self.flex.link_up(peer)
        elif is_netrom_class(peer.typ):
            # netrom_status(L2MCONNT): connect_peer() drops the routes (not N-), type is detected again
            if peer.typ != THENET:
                self.db.clear_peer(peer)
            self._netrom_status_tail(peer)
            self.l3.fixed_quality_up(peer)      # TB-NR-1: N- with QUAL= reachable at once, without a measurement
            peer.l3_activity = time.time()      # TNN: L3 traffic restarts the link inactivity timer
            if peer.demand_queue:
                self.l3.flush_demand_queue(peer)
            if not getattr(conn, 'is_incoming_conn', False):
                self.l3.rtt_now(peer)           # U-6a: our first L3 frame right after the UA
        self.db.log_change('link', f'{peer.call} port {peer.port_id} up ({"in" if conn.is_incoming_conn else "out"})')
        self.history.link_up(peer.call, not getattr(conn, 'is_incoming_conn', False))
        self.flap_damp.link_up(peer)

    def _link_reset(self, conn):
        """SABM on the established interlink (l2tol3 L2MLRESF: reset, then new neighbour)."""
        peer = self.db.find_peer_by_conn(conn)
        if peer is None or not peer.is_up:
            return
        peer.stats['resets'] += 1
        peer.rtt_l2_mark = None             # NR-F4: the L2 counters start again, no L3RTT progress from them
        peer.rtt_l2_progress = 0
        peer.l2_track = None                # NR-F5: same for the L4 frames in the L2 window
        self.db.log_change('link', f'{peer.call} port {peer.port_id} link reset')
        if peer.typ == FLEXNET:
            self.flex.link_up(peer)
        elif is_netrom_class(peer.typ):
            self.db.reset_peer(peer)
            self._netrom_status_tail(peer)

    @staticmethod
    def _netrom_status_tail(peer):
        """End of netrom_status(): measure at once, TNN/INP detected again, broadcast timer restarts.
        PoPT: the first L3_RTT_FAST_COUNT measurements come quickly (constants.L3_RTT_FAST_TIME),
        at most L3_RTT_FAST_MAX times per L3_RTT_FAST_WINDOW and neighbour (review R25 SOLL-2)."""
        peer.rttstart = 0
        peer.rtt_time = 0
        peer.rtt_echoes = 0                 # PRP-143: no echo on the new link yet
        now = _fast_clock()
        starts = [t for t in getattr(peer, 'rtt_fast_starts', []) if now - t < L3_RTT_FAST_WINDOW]
        if len(starts) < L3_RTT_FAST_MAX:
            starts.append(now)
            peer.rtt_fast = L3_RTT_FAST_COUNT
        else:
            peer.rtt_fast = 0               # flapping: every L3_RTT_TIME s, like TNN
        peer.rtt_fast_starts = starts
        peer.brotim = 0
        if peer.typ in (INP, TNN):
            peer._apply_type(NETROM)

    def _on_nodes_lost(self, calls: list):
        """db hook: nodes left the table - from the minute service, and also on a link loss (clear_peer), a link
        reset (reset_peer) and new links (set_peers), where nobody told L4 and IP before (stale IP/ARP routes;
        l4_node_gone 0 never ended the circuits). Each part on its own: one failing does not stop the other."""
        for call in calls:
            self._guarded('node_lost', self.l4.node_lost, call)
            self._guarded('node_removed', self.ip.node_removed, call)
        self._guarded('stability_forget', self.stability.forget, calls)     # R68 review K4: 6.1 state of gone nodes

    def _link_down(self, conn, reason: str = '', cause: str = ''):
        """reason: '' / 'busy' / 'failed' (decides about the routes, as TNN netrom_status); cause: text for the
        log - every down says why (NETROM-105: 'down' without a reason in operation 2.127.63)"""
        peer = self.db.find_peer_by_conn(conn)
        if peer is None:
            return
        peer.conn = None
        peer.set_link_state('down')
        peer.demand_queue.clear()
        peer.l3_activity = 0.0
        peer.stats['resets'] += 1
        peer.next_connect = max(peer.next_connect, time.time() + 10)
        if peer.typ == FLEXNET:
            self.flex.link_down(peer)
        elif is_netrom_class(peer.typ):
            # netrom_status(L2MDISCF/L2MFAILW/L2MBUSYF): routes over the segment are dropped,
            # a N- segment keeps them on a normal disconnect (THENETMOD, link on demand)
            self.db.update_peer_quality(peer, 0, DONT_CHANGE_QUAL)
            if not (THENETMOD and peer.typ == THENET and reason == ''):
                self.db.clear_peer(peer)
            self._netrom_status_tail(peer)
        why = ', '.join(x for x in (reason, cause or ('' if reason else 'L2 link ended')) if x)
        self.db.log_change('link', f'{peer.call} port {peer.port_id} down ({why})')
        self.history.link_down(peer.call)
        self.flap_damp.link_down(peer)
        self.axip_share.link_down(peer.call, peer.port_id, axip=getattr(conn, 'axip_add', None))

    # ================================================================ NODES UI
    def send_nodes_ui(self, peer, payload: bytes, to_peer: bool = False):
        """UI NODES frame. to_peer: addressed to the neighbour's call instead of 'NODES'
        (TNN-CB THENETMOD bcast() to CALL)."""
        port = self.get_port(peer.port_id)
        if port is None or not self.node_call:
            return False
        dest = ' '.join([peer.call if to_peer else codec.NODES_CALL] + list(peer.digis))
        axip = self.links.resolve_axip(peer) if self.links.is_axip_port(peer.port_id) else None
        if axip is not None and not axip[0]:
            return False
        try:
            port.send_UI_frame(own_call=self.node_call, add_str=dest, text=bytes(payload), pid=codec.NETROM_PID,
                               axip_add=axip)
            peer.stats['tx_frames'] += 1
            self.trace('TX-UI', peer, payload)
            return True
        except Exception as ex:
            logger.error(f'Routing: NODES UI to {peer.call} failed: {ex}', exc_info=True)
            return False

    # ================================================================ L4 <-> sessions
    def l4_event(self, cir, kind: str, session=None):
        """Worker (db.lock held): a circuit changed. Sessions are told in the core thread."""
        if kind == 'incoming':
            # the session is built and registered in the core thread (UserDB, PRP, CLI, channel);
            # frames arriving meanwhile wait in the same queue (l4_deliver)
            cir.attach_pending = True
            self._post_session(None, 'incoming', (cir, (cir.my_id, cir.created)))
            return
        if kind == 'downlink':
            target = self.downlink_route(cir.downlink)
            if target is None:
                self.l4.downlink_result(cir, False)
                return
            peer = target['peer']
            axip = self.links.resolve_axip(peer) if self.links.is_axip_port(peer.port_id) else ('', 0)
            self.links.request('downlink', (cir, target['call'], target['digis'], peer.port_id, axip))
            return
        self.check.l4_result(cir, kind)
        session = session or cir.session
        if session is None:
            return
        if kind == 'connected':
            self._post_session(session, 'connected')
        else:
            self._session_ended(session, kind)

    def l4_deliver(self, cir, data: bytes):
        """Worker (db.lock held): data of a circuit, in order. Bytes for a linked AX.25 connection
        go into its buffer at once (locked buffer, no extra delay); the rest (counters, GUI, CLI)
        follows in the core thread."""
        session = cir.session
        if session is None:
            if getattr(cir, 'attach_pending', False):
                self._post_session(None, 'cir_data', (cir, (cir.my_id, cir.created), bytes(data)))
            return
        linked = False
        to_link = getattr(session, 'rx_to_link', None)
        if callable(to_link):
            try:
                linked = bool(to_link(data))
            except Exception as ex:
                # once per minute and error type (a broken link side fails on every L4 frame)
                log_throttled(logger, logging.ERROR, ('l4_link_rx', type(ex).__name__),
                              f'Routing: L4 session link rx error: {ex}', exc_info=True)
        self._post_session(session, 'data', (bytes(data), linked))

    # ---- session events: worker -> core thread -------------------------------------------------
    def _post_session(self, session, kind: str, arg=None):
        with self._sess_lock:
            self._sess_events.append((session, kind, arg))
        # DEV-Core (feature/core 88879b63): next tasker round runs core_task, not up to 0.5 s later
        wake = getattr(self.popt, 'wake_routing_task', None)
        if callable(wake):
            try:
                wake()
            except Exception as ex:
                logger.debug(f'Routing: wake_routing_task failed: {ex}')

    def end_session(self, session, reason: str):
        """Any thread (D6): end a session that has no circuit (yet). A connect still queued
        for it is not made (_handle 'l4_connect')."""
        self._session_ended(session, reason)
        if not self.core_running():
            self.dispatch_sessions()

    def post_session_call(self, session, method: str, *args, **kwargs):
        """Any thread (D6): run session.<method>(*args, **kwargs) in the core thread. Without a core
        tasker it runs here and now (with what is queued before it, in order)."""
        self._post_session(session, 'call', (method, args, kwargs) if args or kwargs else method)
        if not self.core_running():
            self.dispatch_sessions()

    def core_running(self) -> bool:
        """Any thread: does the core tasker still call core_task? (DEV-Core
        popt_handler.core_tasker_running(); an older core has none: assume yes.)"""
        running = getattr(self.popt, 'core_tasker_running', None)
        if not callable(running):
            return True
        try:
            return bool(running())
        except Exception:
            return False

    def _session_ended(self, session, reason: str):
        """Worker (or end_session, any thread): the circuit of `session` is gone. It is detached here, at once, so a
        conn_disco() before the core thread tells it never hits a circuit used again."""
        session.circuit = None
        session.end_pending = True
        self._post_session(session, 'end', reason)

    def dispatch_sessions(self, deadline: float = None) -> int:
        """Core thread (or the shutdown thread when it closes circuits): hand the queued L4 events
        to their sessions, without db.lock, in the order they came. Number handled. deadline (monotonic,
        core_task): stop there after at least one event, the rest stays queued for the next round."""
        count = 0
        with self._sess_dispatch:
            while True:
                if count and deadline is not None and time.monotonic() >= deadline:
                    return count
                with self._sess_lock:
                    if not self._sess_events:
                        return count
                    session, kind, arg = self._sess_events.popleft()
                count += 1
                mark = time.monotonic()
                try:
                    if kind == 'incoming':
                        self._new_incoming_session(*arg)
                    elif kind == 'cir_data':
                        cir, key, data = arg
                        target = cir.session if (cir.my_id, cir.created) == key else None
                        if target is not None:
                            target.receive_netrom_data(data)
                    elif kind == 'data':
                        data, linked = arg
                        if linked:
                            session.receive_netrom_data(data, link_done=True)
                        else:
                            session.receive_netrom_data(data)
                    elif kind == 'connected':
                        session.on_netrom_connected()
                    elif kind == 'end':
                        session.on_netrom_disconnect(arg)
                    elif kind == 'call':
                        if isinstance(arg, tuple):
                            method, args, kwargs = arg
                            getattr(session, method)(*args, **kwargs)
                        else:
                            getattr(session, arg)()
                except Exception as ex:
                    what = 'disconnect' if kind == 'end' else kind
                    logger.error(f'Routing: L4 session {what} failed: {ex}', exc_info=True)
                took = time.monotonic() - mark
                if took > getattr(self, '_slow_event', (0.0,))[0]:
                    target = _event_session(session, kind, arg)
                    self._slow_event = (took, _event_name(kind, arg), str(getattr(target, 'uid', '') or '-'),
                                        _cli_cmd(target))

    def _peer_port(self, call: str):
        """Port of the link the best route to `call` leaves on; None when the engine knows no such link.
        Never port 0 as a stand-in (security bug hunt R42: port 0 is often a radio port, and rights by port -
        converse admin, BBS partner, C text - took a NET/ROM user from an unknown neighbour as one on that port)."""
        _node, peer, _q = self.db.iscall(call)
        return _port_of(peer)

    def start_downlink(self, cir, peer_call: str, digis: list, port_id: int, axip: tuple):
        """Core thread: L4 circuit -> AX.25 connection '<user> via <node>-<port>' to a local station."""
        from ax25.ax25_netrom.l4_session import NetRomL4Session
        if cir.state != LINK_SETUP or not cir.downlink:
            return
        try:
            session = NetRomL4Session(self.popt, dest_call=cir.user_call, own_call=self.node_call,
                                      port_id=port_id, circuit=cir, incoming=True)
            session.cli_remote = False
        except Exception as ex:
            logger.error(f'Routing: cannot create downlink session: {ex}', exc_info=True)
            self.post('l4_downlink', cir, False)
            return
        cir.session = session
        cm = self.popt.connection_manager
        cm.l4_sessions[session.uid] = session
        self.db.log_change('l4', f'cir {cir.index:02x}: downlink {cir.user_call} -> {peer_call} (port {port_id})')
        session.start_downlink(peer_call, digis, port_id, axip)

    def _new_incoming_session(self, cir, key=None):
        """Core thread (dispatch_sessions): build the session of an accepted CONREQ outside
        db.lock, attach it to the circuit under the lock, then register it (channel, CLI)."""
        from ax25.ax25_netrom.l4_session import NetRomL4Session
        with self.db.lock:
            if not _incoming_alive(cir, key):
                return                      # gone before the core thread came (DISREQ, abort)
            port_id = _circuit_port(cir)
            user_call, local_call, origin = cir.user_call, cir.local_call, cir.origin_node
        try:
            # unclear port: NO_PORT, the session's own 'no port' (as for outgoing circuits); it matches no port
            # config, so every check by port (radio, BBS partner, C text, login) fails closed
            session = NetRomL4Session(self.popt, dest_call=user_call, own_call=local_call,
                                      port_id=NO_PORT if port_id is None else port_id, circuit=cir, incoming=True)
            session.via_calls = [origin] if origin != user_call else []
        except Exception as ex:
            logger.error(f'Routing: cannot create L4 session: {ex}', exc_info=True)
            self.l4_disconnect(cir)
            return
        with self.db.lock:
            alive = _incoming_alive(cir, key)
            if alive:
                cir.session = session
                cir.attach_pending = False
        if not alive:
            try:
                session.conn_cleanup()      # never registered: only PRP/CLI resources
            except Exception as ex:
                logger.error(f'Routing: L4 session cleanup failed: {ex}', exc_info=True)
            return
        cm = self.popt.connection_manager
        cm.l4_sessions[session.uid] = session
        # like AX25Conn.insert_new_connection: a service CLI (BOX, NODE ...) gets a service channel;
        # an incoming BBS forward over L4 must not take channel 1 (BBS>NETROM-9)
        cm.insert_new_connection_PH(new_conn=session, ind=1, is_service=session._is_service_connection)
        cm.accept_new_connection(session)
        session.start_cli()

    # ================================================================ route trace (NRR)
    @_busy(lambda: (0, 'NET/ROM routing busy, try again'))
    def route_trace(self, dest: str, requester: str = 'GUI', via: str = '', port_ok=None) -> tuple[int, str]:
        """Any thread: start a NET/ROM Record Route request (TNN 'NODES <call>').
        via: PoPT first hop test over this neighbour. port_ok: requester with a port filter
        (user_port_filter()): the request leaves on an allowed port only."""
        if not self.enabled or not self.node_call:
            return 0, 'NET/ROM routing is disabled'
        with read_lock(self.db, 'route_trace', CLI_WAIT):
            return self.nrr.request(norm_call(dest), requester, via=norm_call(via) if via else '',
                                    port_ok=port_ok)

    @_busy(list)
    def get_route_traces(self, after_seq: int = 0) -> list:
        with read_lock(self.db, 'get_route_traces'):
            return self.nrr.get_results(after_seq)

    @_busy(lambda: None)
    def ip_ping(self, target: int, requester: str = '') -> int:
        """Any thread: TNN PING. 0 = no route, None = routing busy, else the request token."""
        if not self.enabled or not self.node_call:
            return 0
        with read_lock(self.db, 'ip_ping'):
            return self.ip.ping.ping(target, requester)

    @_busy(list)
    def get_ping_results(self, after_seq: int = 0) -> list:
        with read_lock(self.db, 'get_ping_results'):
            return self.ip.ping.results(after_seq)

    @_busy(lambda: (None, '*** NET/ROM routing busy, try again'))
    def l4_connect(self, own_call: str, dest: str, channel: int = 1):
        """GUI/CLI thread: open a NET/ROM L4 circuit to `dest` (node call or alias)."""
        from ax25.ax25_netrom.l4_session import NetRomL4Session
        if not self.enabled:
            return None, '*** NET/ROM routing is disabled'
        with read_lock(self.db, 'l4_connect', CLI_WAIT):
            node = self.db.find_node(dest) or self.db.find_alias(dest)
            if node is None:
                return None, f'*** NET/ROM: {dest} unknown'
            _q, peer = self.db.find_best(node.call)
            target = self.downlink_route(dest if self.db.find_node(dest) else node.call) if peer is None else None
            if peer is None and target is None:
                return None, f'*** NET/ROM: no route to {node.call}'
            port_id = (peer or (target or {}).get('peer')).port_id
        if target is not None:
            # FlexNet / local destination: plain AX.25 connect via the neighbour (like TNN)
            tpeer = target['peer']
            axip = self.links.resolve_axip(tpeer) if self.links.is_axip_port(port_id) else ('', 0)
            conn, msg = self.popt.connection_manager.new_outgoing_connection(
                dest_call=target['call'], own_call=own_call, via_calls=target['digis'], port_id=port_id,
                axip_add=axip, exclusive=True, channel=channel)
            return conn or None, msg
        session = NetRomL4Session(self.popt, dest_call=node.call, own_call=own_call, port_id=port_id)
        session.cli_remote = False      # operator QSO: like an outgoing AX25Conn no station CLI
        cm = self.popt.connection_manager
        cm.l4_sessions[session.uid] = session
        cm.insert_new_connection_PH(new_conn=session, ind=channel)
        self._q.put(('l4_connect', session, node.call, own_call))
        msg = f'*** NET/ROM link setup to {node.call}{":" + node.alias if node.alias else ""} via {peer.call}'
        session.send_sys_Msg_to_gui('\r' + msg + '\r')
        return session, msg

    @_busy(lambda: (None, 'NET/ROM routing busy, try again'))
    def l4_service_connect(self, own_call: str, dest: str, on_data, on_state):
        """Any thread (Converse host links, TNN conversd port 255 over L4): open an L4 service
        circuit from `own_call` (the node call, any SSID) to the node `dest` (call or alias). No
        channel and no CLI; on_data(bytes) and on_state('connected'|'disc'|'busy'|'failure') are
        called from the core thread, never under db.lock (core/routing/l4_service.py).
        Returns (handle, '') or (None, reason)."""
        from core.routing.l4_service import MAX_SERVICES, ServiceLink
        if not self.enabled or not self.node_call:
            return None, 'NET/ROM routing is disabled'
        own, want = norm_call(own_call), norm_call(dest)
        if not codec.is_valid_call(own) or split_call(own)[0] != split_call(self.node_call)[0]:
            return None, f'NET/ROM: {own or "?"} is not a call of this node'
        if not callable(on_data) or not callable(on_state):
            return None, 'NET/ROM: callbacks missing'
        if len([s for s in list(self.services.values()) if not s.ended]) >= MAX_SERVICES:
            return None, f'NET/ROM: more than {MAX_SERVICES} service circuits'
        with read_lock(self.db, 'l4_service_connect', CLI_WAIT):
            node = self.db.find_node(want) or self.db.find_alias(want)
            if node is None:
                return None, f'NET/ROM: {want} unknown'
            _q, peer = self.db.find_best(node.call)
            if peer is None:
                return None, f'NET/ROM: no route to {node.call}'
            via = peer.call
        handle = ServiceLink(self, own, node.call, on_data, on_state)
        self.services[handle.uid] = handle
        self._q.put(('l4_connect', handle, node.call, own))
        logger.info(f'Routing: L4 service {handle.uid} {own} > {node.call} via {via}')
        return handle, ''

    def l4_send(self, cir, data: bytes) -> bool:
        ok = self.l4.queue_user_data(cir, data)
        if ok:
            self._q.put(('wake',))
        return ok

    def l4_disconnect(self, cir):
        self.l4.request_disconnect(cir)
        self._q.put(('wake',))

    # ================================================================ shutdown (PRIO 34)
    # DEV-Core DisconnectAllStep (core/shutdown_disconnect.py): begin -> pending (poll) -> force.
    # port_id None = PoPT ends (all circuits), port_id n = port reinit (circuits whose next hop
    # is a link on port n).
    def _shutdown_scope(self, port_id) -> list:
        """Caller holds db.lock: the active circuits in scope."""
        circuits = self.l4.active()
        if port_id is None:
            return circuits
        out = []
        for cir in circuits:
            _q, peer = self.db.find_best(cir.l3node, port_ok=cir.port_ok)
            if peer is not None and peer.port_id == int(port_id):
                out.append(cir)
        return out

    def l4_shutdown_begin(self, port_id=None):
        """Any thread, never blocks: end the circuits gracefully (data still queued goes out,
        then DISREQ, DISACK awaited by the worker). port_id None: from now on no new circuit
        (incoming CONREQ choked, connects refused)."""
        if port_id is None:
            self._shutting_down = True
            for cir in self.l4.active():        # flag only: works even while the worker is busy
                self.l4.request_disconnect(cir)
        self._q.put(('l4_shutdown', port_id))

    def _l4_shutdown(self, port_id):
        """Worker: graceful end of the circuits in scope."""
        circuits = self._shutdown_scope(port_id)
        for cir in circuits:
            self.l4.request_disconnect(cir)
        if circuits:
            where = 'all ports' if port_id is None else f'port {port_id}'
            logger.info(f'Routing: shutdown ({where}), ending {len(circuits)} L4 circuit(s)')

    def l4_shutdown_pending(self, port_id=None) -> list:
        """Any thread (splash, status line): one short text per circuit still open, e.g.
        'L4 MD8USR>MD2NOD'. Waits at most 0.2 s for the routing lock: ['L4 (routing busy)'].
        Without a core tasker (GUI quit) the queued L4 events are handed over here."""
        if not self.core_running():
            self.dispatch_sessions()
        try:
            with read_lock(self.db, 'l4_shutdown_pending', 0.2, quiet=True):
                return [f'L4 {cir.user_call}>{cir.l3node}' for cir in self._shutdown_scope(port_id)]
        except RoutingBusy:
            return ['L4 (routing busy)']

    def l4_shutdown_force(self, port_id=None) -> int:
        """Any thread, after the time limit: close the circuits still open here and now (one
        DISREQ each, no wait). Number closed; -1 if the routing lock stayed busy (nothing closed,
        the circuits die with their links). port_id None also blocks new circuits, as
        l4_shutdown_begin does (time limit 0: force comes without begin)."""
        if port_id is None:
            self._shutting_down = True
        try:
            with read_lock(self.db, 'l4_shutdown_force', CLI_WAIT):
                circuits = self._shutdown_scope(port_id)
                sessions = [self.l4.abort(cir) for cir in circuits]
        except RoutingBusy:
            logger.warning('Routing: shutdown, db lock busy - L4 circuits not closed')
            return -1
        # the sessions are told outside the routing lock: on_netrom_disconnect runs conn_cleanup,
        # end_connection and the CLI, which may take other locks (no lock inversion, R22a).
        # Queued behind their earlier events and handed over here: the core thread may be gone.
        for session in sessions:
            if session is not None:
                self._session_ended(session, 'aborted')
        self.dispatch_sessions()
        if circuits:
            logger.info(f'Routing: shutdown, {len(circuits)} L4 circuit(s) closed without DISACK')
        return len(circuits)

    def l4_carrier_busy(self, conn) -> bool:
        """Any thread: does the L2 link connection `conn` still carry open circuits (it is the
        next hop of one)? True while the routing lock stays busy (ask again in the next poll)."""
        try:
            with read_lock(self.db, 'l4_carrier_busy', 0.2, quiet=True):
                peer = self.db.find_peer_by_conn(conn)
                if peer is None:
                    return False
                for cir in self.l4.active():
                    _q, best = self.db.find_best(cir.l3node, port_ok=cir.port_ok)
                    if best is peer:
                        return True
                return False
        except RoutingBusy:
            return True

    # ================================================================ GUI snapshot
    def snapshot(self) -> dict:
        """Complete snapshot (CLI, tests). Takes the DB lock (at most CLI_WAIT s, else
        RoutingBusy): not for the Tk thread."""
        with read_lock(self.db, 'snapshot', CLI_WAIT):
            return self.build_snapshot(SNAP_PARTS)

    def build_snapshot(self, parts) -> dict:
        """Copy of the requested parts. Takes db.lock (PRIO 131: the node rows in short holds, the other parts in
        one; a caller holding the lock keeps it - one consistent copy, as for the debug bundle)."""
        parts = set(parts)
        snap = {}
        if parts & {'peers', 'nodes', 'changes'}:
            snap.update(self.db.snapshot(with_nodes='nodes' in parts))
        with self.db.lock:
            self._build_rest(parts, snap)
        snap['parts'] = frozenset(parts)
        snap['time'] = time.time()
        return snap

    def _build_rest(self, parts, snap):
        """ holds db.lock: the parts besides peers, nodes and changes """
        if 'circuits' in parts:
            snap['circuits'] = [cir.snapshot() for cir in self.l4.active()]
        if 'heard' in parts:
            snap['heard_nodes'] = [dict(v) for v in self.heard_nodes.values()]
        if 'l3heard' in parts:
            snap['l3heard'] = dict(max=self.l3heard.max, start=self.l3heard.start, entries=[
                dict(call=e.call, port_id=e.port_id, last=e.last, rx_bytes=e.rx_bytes, tx_bytes=e.tx_bytes)
                for e in self.l3heard.newest_first()])
        if 'status' in parts:
            snap['status'] = dict(
                enabled=self.enabled, node_call=self.node_call, alias=self.alias, status=self.status_text,
                status_code=self.status_code[0], status_args=dict(self.status_code[1]),
                params=dict(self.params), counters=dict(self.counters), tic10=self.tic10(),
                bridge=self.bridge.snapshot(), running=self._running,
                num_peers=len(self.db.peers), num_nodes=len(self.db.nodes),
                num_circuits=len(self.l4.active()), check=self.check.counts(),
                last_change=self.db.changes[-1][0] if self.db.changes else 0.0,
                **self._link_health(),
            )
        if 'ip' in parts:
            snap['ip'] = self.ip.snapshot()
        if 'nrr' in parts:
            snap['nrr'] = self.nrr.get_results(0)
        if 'ping' in parts:
            snap['ping'] = self.ip.ping.results(0)
        if 'traffic' in parts:
            snap['traffic'] = self.traffic.snapshot()
        if 'check' in parts:
            snap['check'] = dict(self.check.snapshot(), flap=self.flap_damp.view())   # NETROM-110
        if 'auto' in parts:
            snap['auto'] = self.auto.snapshot()
        if 'locks' in parts:
            snap['locks'] = self._locks()
        if 'stability' in parts:
            snap['stability'] = self.stability.snapshot()      # PRIO 96 9.1 (read only)
            snap['reach'] = self.reach.snapshot()              # P181 (read only)

    # PRIO 36: status icon of the main window (no logic in the GUI)
    PROBLEM_GRACE = 180     # s after start without any link up: still starting, no problem yet

    def _link_health(self, now: float = None) -> dict:
        """Caller holds db.lock. links_up / links_total: enabled configured links to other nodes
        (no local stations, no own PoPT stations); auto_up: auto links up. problem: None or a short code
        for a yellow icon - 'not_running' (enabled, worker stopped), 'no_links_up' (no link up,
        though one should be), 'neighbour_lost' (a link that was up is down again; N- on demand
        links come and go, they never count as lost)."""
        now = time.time() if now is None else now
        links = [p for p in self.db.peers
                 if p.enabled and not p.internal and p.soll_typ not in LOCAL_TYPES]
        configured = [p for p in links if not p.auto]
        up = [p for p in configured if p.is_up]
        problem = None
        if self.enabled:
            expected = [p for p in configured if not p.on_demand and (self.links.needs_l2_link(p) or p.contime)]
            lost = [p for p in configured if p.contime and not p.is_up and not p.on_demand]
            if not self._running:
                problem = 'not_running'
            elif expected and not up and not any(p.auto and p.is_up for p in links) \
                    and (any(p.contime for p in configured) or now - self._started >= self.PROBLEM_GRACE):
                problem = 'no_links_up'
            elif lost:
                problem = 'neighbour_lost'
        return dict(links_up=len(up), links_total=len(configured),
                    auto_up=sum(1 for p in links if p.auto and p.is_up), problem=problem)

    def _locks(self) -> dict:
        """Worker (holds db.lock; updates lock_seen): all export, transit and route locks with
        source and time (core/routing/locks.py), plain data. Readers: snapshot part 'locks'."""
        return build_locks(self.db.peers, self.check, self.db, self.lock_seen)

    def cli_locks(self) -> dict:
        """CLI ROUTING LOCKS only: the caller holds db.lock (read_lock with CLI_WAIT, busy_safe).
        Same data as the snapshot part 'locks', but changes nothing (first-seen times are only
        read). The GUI never calls this (Tk thread, NETROM-60): it takes the snapshot part."""
        return build_locks(self.db.peers, self.check, self.db, self.lock_seen, observe=False)

    def _check_node_call(self):
        """Worker, every 30 s: the node station was deleted or is no longer of CLI type NODE while
        routing runs (station settings do not reload the routing config). Without a station config
        the routing digi and the L2->L4 bridge cannot take connects (R37 R3, DEV-AX25): reload, the
        engine then stops with status no_node_call. The reload is the state change, logged once."""
        from cfg.popt_config import POPT_CFG
        if not self.node_call or self.node_call in get_node_stations(POPT_CFG):
            return
        logger.warning(f'Routing: node station {self.node_call} no longer exists as NODE station, '
                       f'routing config reloaded')
        self.load_config()

    def _stab_pn(self):
        """ worker, once a minute: the sysop PN events of the stability module to the BBS (7.6) """
        events = self.stability.take_pn()
        if events:
            from core.routing import stab_pn
            stab_pn.send(self.popt, events)

    def _guarded(self, name: str, fnc, *args):
        """Worker: an optional step of the second tick; its error must not stop the steps after
        it (minute tick, history, status). Each different error is logged once."""
        try:
            return fnc(*args)
        except Exception as ex:
            key = (name, repr(ex))
            if key not in self._guard_errors:
                if len(self._guard_errors) < 50:
                    self._guard_errors.add(key)
                WLOG.error(f'{name} step failed: {ex!r}', exc_info=True)
            return None

    def set_dx_factor_query(self, fnc):
        """DX mode (DEV-Core, PRIO 53 E5): fnc(port_id) -> factor for the full NODES report on that port
        (1 = normal). Called by the worker under db.lock: it must only read a field, never block or log.
        None = off."""
        self._dx_factor_query = fnc

    def dx_factor(self, peer) -> int:
        """Worker: factor for the full NODES report (infocast) to this neighbour. Only N+ neighbours
        (L2-connected, routes there time out after 60 min): 1..DX_FACTOR_MAX. N- (UI broadcasts, the
        neighbour drops us after 60 min), INP (nothing to stretch) and the rest: always 1."""
        fnc = self._dx_factor_query
        if fnc is None or peer.typ != TNN:
            return 1
        try:
            return max(1, min(DX_FACTOR_MAX, int(fnc(peer.port_id) or 1)))
        except Exception:       # a broken query must not stop the broadcasts: normal interval
            return 1

    def _best_peer(self, dest: str, candidates=None) -> str:
        """Worker (db.lock held): call of the best neighbour to dest, '' = not reachable. candidates: the peers
        with a route to dest (RoutingDB.route_index), None = all"""
        quality, peer = self.db.find_best(dest, DG | 2 | 4, candidates=candidates)
        return peer.call if quality and peer is not None else ''

    def _best_update(self):
        """ Worker, minute tick (db.lock held): the best way of every node for its history. PRP-138 (x50: 5 s under
        the lock, the core thread's L4 events waited): the candidates of find_best come once from route_index() -
        the same answers, without a walk over every link per node """
        via = self.db.route_index()
        self.best.update(self.db, lambda dest: self._best_peer(dest, via.get(dest, ())), self.db.log_change)

    def own_calls(self) -> frozenset:
        """Any thread, no lock: node call and the calls of the internal links (L/L+), upper case with SSID,
        without '-0', no alias. The network inventory gives these no sightings."""
        return self._own_calls

    def take_inventory(self) -> list:
        """Any thread, no lock: batches for the network inventory (core/routing/inventory_feed.py),
        oldest first. Calling it regularly (< INVENTORY_IDLE) keeps the feed running."""
        self._inventory_wanted = time.monotonic()
        return self.inventory.take()

    def want_snapshot(self, *parts):
        """Any thread (no lock): a reader needs these parts in the published snapshot."""
        now = time.monotonic()
        first = False
        for part in parts:
            if part in SNAP_PARTS:
                first = first or part not in self._snap_want
                self._snap_want[part] = now
        if first:
            self._publish_next = 0.0

    def latest_snapshot(self) -> dict | None:
        """Any thread (no lock): the last snapshot the worker published (never changed afterwards)."""
        return self._published

    def _publish_snapshot(self, now: float):
        """Worker, after its round (PRIO 131: not holding db.lock - build_snapshot takes it in short holds): build
        the parts that were asked for recently, at most 1/s."""
        self._publish_next = now + 1.0
        wanted = [part for part, ts in list(self._snap_want.items()) if now - ts <= SNAP_WANT_TTL]
        for part in [p for p in list(self._snap_want) if p not in wanted]:
            self._snap_want.pop(part, None)
        if not wanted:
            self._published = None
            return
        try:
            self._published = self.build_snapshot(wanted)
        except Exception as ex:
            logger.exception(f'Routing: snapshot error: {ex}')

    def get_trace(self, after_seq: int = 0) -> list:
        """Any thread, no lock (the deque is copied in one C call)."""
        for _ in range(3):
            try:
                items = list(self.trace_buf)
                break
            except RuntimeError:            # mutated during the copy
                continue
        else:
            return []
        return [item for item in items if item[0] > after_seq]
