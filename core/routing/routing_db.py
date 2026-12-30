# Contains parts adapted from TheNetNode-CB (licence ALAS, NORD><LINK); see THIRD_PARTY.md.
"""
Routing database: peers (configured links), nodes and the per-peer route
table. The model follows TheNetNode as it shows itself (foreign_protocols_netrom.md, TNN manual (R)OUTES):

  * every peer has one route entry per known node,
  * a route entry stores the transport time *reported by that peer*
    (10 ms units, 0 = no route), the hop count/lifetime `lt`, a timeout in
    minutes and the quality we last reported to that peer,
  * the effective quality via a NET/ROM-class peer is
    route quality + peer link quality (getquality()).

All mutating methods are called from the routing worker thread only.
`lock` protects the structures for snapshot readers (GUI, CLI).
"""
from __future__ import annotations
import inspect
import time
from contextlib import contextmanager
from dataclasses import dataclass, field
from threading import RLock

from cfg.logger_config import logger as _logger

from core.routing.constants import (
    HORIZON, LEARN, RTT_MIN, RTT_MAX, RTT_ALPHA1, RTT_ALPHA2, RTT_BETA, ROUTE_TIMEOUT, DONT_CHANGE_QUAL,
    DG, NETROM, THENET, FLEXNET, LOCAL, LOCAL_M, THENETMOD, TYPE_CODES, TYPE_NAMES, is_secured, type_options,
    is_netrom_class,
)
from ax25.ax25_netrom.codec import norm_call, split_call
from core.routing.debug_log import LOG as DEBUG_LOG

REACH_SOFT_FACTOR = HORIZON    # P181 soft: an unproven way counts HORIZON - 1 next to a usable other way
from core.routing.lock_log import LockLog


@dataclass
class RouteEntry:
    quality: int = 0            # transport time reported by the peer (10 ms), 0 = none
    lt: int = 0                 # hop counter / lifetime
    timeout: int = 0            # minutes, 0 = no timeout (secured peer)
    reported_quality: int = 0   # what we told this peer last time
    updated: float = 0.0        # last update (for monitor)


@dataclass
class Node:
    call: str
    alias: str = ''
    ssid_high: int = 0
    ip: str = ''
    options: bytes = b''        # unknown INP options, propagated unchanged
    first_seen: float = field(default_factory=time.time)
    changed: float = field(default_factory=time.time)

    @property
    def hidden(self) -> bool:
        return self.alias.startswith('#')


# NETROM-107: fields of the AXIP address check in the link row (core/routing/axip_share.py snapshot())
_SHARE_NONE = dict(share_state='', share_reason='', share_calls=[], share_next_check=0, share_hint='')
# NETROM-110: flap damping in the link row (core/routing/flap_damp.py snapshot())
_FLAP_NONE = dict(flap_factor=1, flap_next=0.0)


class Peer:
    """A configured link (TNN: PEER + L2LINK) with its runtime state."""

    def __init__(self, cfg: dict):
        self.cfg = dict(cfg)
        self.call = norm_call(cfg.get('call'))
        self.alias = str(cfg.get('alias', '') or '').strip()[:6]
        self.port_id = int(cfg.get('port_id', 0))
        self.digis = [norm_call(c) for c in cfg.get('digis', []) if norm_call(c)][:2]
        self.soll_typ = int(cfg.get('typ', NETROM))
        self.hidden = bool(cfg.get('hidden', False))
        self.internal = bool(cfg.get('internal', False))   # PoPT-own station (local link)
        self.axip = (str(cfg.get('axip_ip', '') or ''), int(cfg.get('axip_port', 0) or 0))
        self.enabled = bool(cfg.get('enabled', True))
        self.info = str(cfg.get('info', '') or '')
        self.constatus = bool(cfg.get('constatus', True))  # THENETMOD: N- link only on demand
        self.cfg_quality = 0         # ROUTES <call> QUAL= from the config (N- only, 0 = Min-Quality)
        self.no_export_via = frozenset(norm_call(c) for c in cfg.get('no_export_via', []) or [])
        self.no_transit_with = frozenset(norm_call(c) for c in cfg.get('no_transit_with', []) or [])
        self.export_self_only = bool(cfg.get('export_self_only', False))
        self.transit_self_only = bool(cfg.get('transit_self_only', False))
        self.bcast_nodes = bool(cfg.get('bcast_nodes', False))    # K1: NODES UI to 'NODES', not to the call
        self.rx_gate = str(cfg.get('rx_gate', '') or '')            # PRIO 112 3.5: '' / ui / any
        self.rx_timeout_min = int(cfg.get('rx_timeout_min', 60) or 60)
        # runtime
        self.heard_t = 0.0           # 3.5: last frame of the peer that counts (port thread writes it)
        self.rx_since = 0.0          # 3.5: since when this link waits (start, option switched on)
        self.rx_meas_t = 0.0         # 3.5: start of the last measurement
        self.rx_lost = False         # 3.5: quality set to 0 after rx_timeout_min without a frame
        self.typ = self.soll_typ if self.soll_typ not in (0, 1) else NETROM   # INP/TNN are detected
        self.routes: dict[str, RouteEntry] = {}
        self.conn = None             # AX25Conn of the interlink
        self.link_state = 'down'     # down / connecting / up
        self.quality = 0             # link transport time (10 ms), 0 = unknown / dead
        self.fault = False           # PoPT (link_fault.py): L2 link disturbed, routes over it count as 0
        self.my_quality = 0          # our measurement
        self.his_quality = 0         # his measurement (told in his L3RTT)
        self.rttstart = 0            # tic10 of outstanding measurement
        self.rtt_time = 0            # seconds until next measurement
        self.rtt_fast = 0            # PoPT: measurements left at L3_RTT_FAST_TIME (after link up/reset)
        self.rtt_fast_starts = []    # PoPT: monotonic times of the last fast phases (L3_RTT_FAST_MAX)
        self.meas_conn = None        # L+: running test connection
        self.last_rtt = 0            # last measured rtt (10 ms)
        self.probe_state = ''        # L- (PRIO 112): '' / ok / text / requested / noack / foreign
        self.last_rtt_data = 0       # L-: probe -> ACK (10 ms)
        self.probe_info = {}         # L-: status fields of the last ACK + 't' (memory only)
        self.probe_req_sent = 0.0    # L-: time of the last link request
        self.version = ''
        self.maxtime = 0
        self.brotim = 0
        self.token = 0               # FlexNet token state (flexnet_l3.TOKEN_*)
        self.ssid_high = 0           # FlexNet: highest SSID of the neighbour's call range
        self.obscnt = 0              # THENETMOD: remaining life after the last UI broadcast (min)
        self.l3_activity = 0.0       # last L3 I-frame on the link (THENETMOD noatou / L4Timeout)
        self.demand_queue = []       # N- on demand: L3 frames until the link is up (TNN i3tolnk)
        self.l3_enq = 0              # PoPT (NR-F1): L3 frames put into the link's L2 queue (l2_queue.py)
        self.rtt_l2_mark = None      # PoPT (NR-F4): (V(R), V(A)) of the link at the last L2 progress
        self.rtt_l2_progress = 0     # PoPT (NR-F4): tic10 of the last L2 progress during the L3RTT measurement
        self.rtt_deferred = False    # PoPT (NR-F4): L3RTT overdue, reset held back while L2 makes progress
        self.rtt_echoes = 0          # PRP-143: own L3RTT frames come back on this link since its link up
        self.ui_nodes_t = 0          # PRP-143: tic10 of the last classic NODES UI broadcast of this neighbour
        self.l2_track = None         # PoPT (NR-F5): ((link id, V(R), V(A)), tic10) of the last L2 sample
        self.l2_progress = 0         # PoPT (NR-F5): tic10 of the last L2 progress seen by the L4
        self.connect_tries = 0
        self.next_connect = 0.0
        self.contime = 0.0
        self.last_change = time.time()
        self.stats = dict(rx_frames=0, tx_frames=0, rx_bytes=0, tx_bytes=0, rx_l3=0, tx_l3=0,
                          rx_nodes=0, tx_nodes=0, rx_rtt=0, tx_rtt=0, errors=0, timeouts=0, resets=0)
        self.last_error = ''
        self.inp_hint = False       # R69 B3: speaks INP on a link that is no type I (netrom_l3.inp_hint)
        # autorouting (core/routing/auto_route.py): runtime link, not in the config
        self.auto = False
        self.auto_km = None
        self.auto_source = ''
        self.auto_since = 0.0
        self.auto_down_since = 0.0
        # autorouting lock options (auto cfg lock_export / lock_transit): against all other links
        self.lock_export_all = False
        self.lock_transit_all = False
        self._apply_type(self.typ)
        if self.soll_typ in (LOCAL, ) or self.internal:
            self.quality = 1        # measurement simulated (register_neigb)

    # ---- type handling -------------------------------------------------
    def _apply_type(self, typ: int):
        self.typ = typ
        self.secured = is_secured(typ)
        self.options = type_options(typ)

    @property
    def key(self) -> tuple:
        return (self.call, self.port_id, tuple(self.digis))

    @property
    def type_code(self) -> str:
        return TYPE_CODES.get(self.typ, '?')

    @property
    def soll_code(self) -> str:
        return TYPE_CODES.get(self.soll_typ, '?')

    @property
    def num_routes(self) -> int:
        return sum(1 for r in self.routes.values() if r.quality)

    def export_blocked(self, best, node_call: str = '') -> bool:
        """PoPT export filter: a node whose best route runs over `best` is not announced on this
        link (config no_export_via). An auto link with lock_export_all gets nothing learned from
        other links, and what it reports is announced on no other link. A link with
        export_self_only (`best`) has only its own node announced on other links."""
        if best is None or best is self:
            return False
        if getattr(best, 'stab_quarantine', False) and not self.internal:
            return True     # audit B15 (M5 stage 3): what a neighbour in quarantine reports is never reported on
        if getattr(best, 'export_self_only', False) and node_call != best.call \
                and not (self.internal or getattr(best, 'internal', False)):
            return True     # PoPT-own stations (internal links) are part of the own node
        if (self.lock_export_all or getattr(best, 'lock_export_all', False)) \
                and not (self.internal or getattr(best, 'internal', False)):
            return True     # PoPT-own stations (internal links) are part of the own node
        if getattr(best, 'reach_soft', False) and not self.internal:
            return True     # P181 soft: what an unproven neighbour reports is never reported on
        return best.call in self.no_export_via

    @property
    def on_demand(self) -> bool:
        """THENETMOD: N- segment with constatus 1, the link exists only while L3 traffic needs it."""
        return self.typ == THENET and self.constatus and not self.internal

    @property
    def is_up(self) -> bool:
        return self.link_state == 'up'

    def route(self, call: str) -> RouteEntry:
        entry = self.routes.get(call)
        if entry is None:
            entry = self.routes[call] = RouteEntry()
        return entry

    def set_link_state(self, state: str):
        if state != self.link_state:
            self.link_state = state
            self.last_change = time.time()
            if state == 'up':
                self.contime = time.time()

    def snapshot(self) -> dict:
        return dict(
            call=self.call, alias=self.alias, port_id=self.port_id, digis=list(self.digis),
            typ=self.type_code, soll_typ=self.soll_code, type_name=TYPE_NAMES.get(self.soll_typ, '?'),
            hidden=self.hidden, internal=self.internal, axip=self.axip, enabled=self.enabled, info=self.info,
            link_state=self.link_state, quality=self.quality, my_quality=self.my_quality,
            his_quality=self.his_quality, last_rtt=self.last_rtt, probe_state=self.probe_state,
            last_rtt_data=self.last_rtt_data, probe_info=dict(self.probe_info), probe_req_sent=self.probe_req_sent,
            version=self.version, maxtime=self.maxtime,
            ssid_high=self.ssid_high, constatus=self.constatus, on_demand=self.on_demand,
            l3_idle=int(time.time() - self.l3_activity) if self.l3_activity and self.link_state == 'up' else 0,
            num_routes=self.num_routes, contime=self.contime, last_change=self.last_change,
            stats=dict(self.stats), last_error=self.last_error, inp_hint=self.inp_hint,
            connect_tries=self.connect_tries,
            reach_mode=getattr(self, 'reach_mode', 'off'), reach_ok=getattr(self, 'reach_ok', True),
            reach_reason=getattr(self, 'reach_reason', ''),
            pause_left=max(0, int(self.next_connect - time.time())) if self.link_state != 'up' else 0,
            conn_uid=str(getattr(self.conn, 'uid', '') or ''),
            no_export_via=sorted(self.no_export_via), no_transit_with=sorted(self.no_transit_with),
            export_self_only=self.export_self_only, transit_self_only=self.transit_self_only,
            bcast_nodes=self.bcast_nodes, rx_gate=self.rx_gate, rx_timeout_min=self.rx_timeout_min, heard_t=self.heard_t,
            rx_waiting=bool(self.rx_gate) and self.rtt_time <= 0 and not self.rttstart
            and self.heard_t <= self.rx_meas_t,
            auto=self.auto, auto_km=self.auto_km, auto_source=self.auto_source,
            lock_export_all=self.lock_export_all, lock_transit_all=self.lock_transit_all,
            **dict(_SHARE_NONE, **(getattr(self, 'share', None) or {})),
            **dict(_FLAP_NONE, **(getattr(self, 'flap', None) or {})),
        )


def user_port_filter(conn):
    """Port filter of a user connection: port_ok(port_id) -> bool from link_port_allowed() of its
    port (Telnet port: link_ports, never the Telnet port itself), None = every port.
    The method is kept, not a port list: a changed port configuration applies at once.
    The user's connection is passed on (Telnet T6: guests and access mode 'call' only on
    guest_link_ports); without it the Telnet port applies the guest rule to every user as soon
    as one guest is online. Gates without the conn parameter are called with the port only."""
    gate = getattr(getattr(conn, 'own_port', None), 'link_port_allowed', None)
    if gate is None:
        return None
    try:
        with_conn = 'conn' in inspect.signature(gate).parameters
    except (TypeError, ValueError):
        with_conn = False
    if not with_conn:
        return gate

    def port_ok(port_id) -> bool:
        return bool(gate(port_id, conn))
    return port_ok


def _smooth(old: int, new: int) -> int:
    """Smoothed transport time of a route."""
    new = max(RTT_MIN, int(new))
    if new > RTT_MAX:
        return 0
    if old:
        value = ((old + 1) * RTT_ALPHA1 - 1 + new) // RTT_ALPHA2
    else:
        value = new * RTT_BETA
    return max(1, value)


def _range(new: int) -> int:
    new = max(RTT_MIN, int(new))
    return new if new <= RTT_MAX else 0


READ_WAIT = 0.2            # s: GUI/CLI/port threads wait at most this long for db.lock
CLI_WAIT = 1.0             # s: CLI commands (a user waits anyway, the lists are longer)
BUSY_WARN_EVERY = 60.0     # s: at most one 'lock busy' warning per minute


class RoutingBusy(Exception):
    """db.lock was not free in time: the reader gives up instead of blocking its thread
    (NETROM-50: the Tk thread waited for ever on a worker that held the lock)."""


_busy = dict(count=0, warned=0.0)      # readers that gave up since the last warning


@contextmanager
def read_lock(db, who: str, timeout: float = READ_WAIT, quiet: bool = False):
    """Any thread but the worker: db.lock with a time limit (0 = do not wait). Raises
    RoutingBusy when the lock is not free within `timeout` s; logs that at most once a
    minute (WARNING, quiet: DEBUG for callers that poll and expect it).
    Needs only `db.lock` (also for test doubles of the DB)."""
    got = db.lock.acquire(blocking=False) if timeout <= 0 else db.lock.acquire(timeout=timeout)
    if not got:
        _busy['count'] += 1
        now = time.monotonic()
        if now - _busy['warned'] >= BUSY_WARN_EVERY:
            _busy['warned'] = now
            count, _busy['count'] = _busy['count'], 0
            log = _logger.debug if quiet else _logger.warning
            log(f'Routing: db lock busy, {who} gave up after {timeout:.1f} s '
                f'({count} reader(s) since the last warning)')
        raise RoutingBusy(who)
    try:
        yield
    finally:
        db.lock.release()


class RoutingDB:
    def __init__(self, max_nodes: int = 500):
        self.lock = RLock()
        self.max_nodes = int(max_nodes)
        # engine hook, called with the calls of every node that left the table (link loss, reset, new links,
        # minute service): L4 circuits and IP routes of the node go too (RoutingEngine._on_nodes_lost)
        self.on_nodes_lost = None
        self.peers: list[Peer] = []
        self.nodes: dict[str, Node] = {}
        self.changes: list[tuple] = []      # (time, kind, text) – monitor ring buffer
        self._max_changes = 500
        # PoPT route check (Phase 7): (dest, peer call) -> last quality the peer reported.
        # Reports of these pairs are stored as quality 0 (route locally dead) until unblocked.
        self.route_blocks: dict[tuple[str, str], int] = {}
        # Route check probation (PoPT): (dest, peer call) -> [factor, last reported quality].
        # A way released after a lock counts factor times worse (transport time), also in exports.
        self.route_penalty: dict[tuple[str, str], list] = {}
        self.change_hook = None             # callable(kind, text): history of the route check
        self.lock_log = LockLog()           # NETROM-119: starts and ends of locks (core/routing/lock_log.py)
        self.lock_hook = None               # callable(entry): history writes locks_YYYY-MM.jsonl
        # NETROM-110 (R49): flap damping of wobbly links (core/routing/flap_damp.py, set by the engine); None = off
        self.flap_damp = None
        # PRIO 96 (ROUTING_STABILITAET.md §6/§7): routing stability of the engine; None = choice as before
        self.stability = None

    # ---- change log ----------------------------------------------------

    def log_change(self, kind: str, text: str):
        self.changes.append((time.time(), kind, text))
        DEBUG_LOG.change(kind, text)
        if self.change_hook is not None:
            self.change_hook(kind, text)
        if len(self.changes) > self._max_changes:
            del self.changes[:len(self.changes) - self._max_changes]

    def log_lock(self, entry: dict):
        """NETROM-119: one start or end of a lock (lock_log.make_entry)"""
        self.lock_log.add(entry)
        if self.lock_hook is not None:
            self.lock_hook(entry)

    # ---- peers ---------------------------------------------------------
    def set_peers(self, peers: list[Peer]):
        with self.lock:
            self.peers = list(peers)
            self.drop_unreachable_nodes()

    def find_peer(self, call: str, port_id: int | None = None) -> Peer | None:
        call = norm_call(call)
        for peer in self.peers:
            if peer.call == call and (port_id is None or peer.port_id == int(port_id) or peer.internal):
                return peer
        return None

    def find_peer_by_conn(self, conn) -> Peer | None:
        for peer in self.peers:
            if peer.conn is conn:
                return peer
        return None

    # ---- nodes ---------------------------------------------------------
    def find_node(self, call: str) -> Node | None:
        call = norm_call(call)
        node = self.nodes.get(call)
        if node is not None:
            return node
        # SSID range (find_node_ssid_range): base call, ssid <= ssid_high
        base, ssid = split_call(call)
        for node in self.nodes.values():
            nbase, nssid = split_call(node.call)
            if nbase == base and nssid <= ssid <= max(nssid, node.ssid_high):
                return node
        return None

    def find_alias(self, alias: str) -> Node | None:
        alias = str(alias or '').strip().upper()
        if not alias:
            return None
        # an alias used by several nodes: the lowest call, the same answer every time (CLI>NETROM-23 #7)
        found = [node for node in self.nodes.values() if node.alias.upper() == alias]
        return min(found, key=lambda node: (split_call(node.call)[0].ljust(6), split_call(node.call)[1])) \
            if found else None

    def add_node(self, call: str) -> Node | None:
        call = norm_call(call)
        if call in self.nodes:
            return self.nodes[call]
        if len(self.nodes) >= self.max_nodes:
            return None
        node = self.nodes[call] = Node(call=call)
        self.log_change('node+', call)
        return node

    def update_alias(self, node: Node, alias: str) -> bool:
        alias = str(alias or '').strip()[:6]
        if not alias or alias == node.alias:
            return False
        if not all(32 < ord(c) < 127 for c in alias):
            return False        # blank or control character inside (broken report): keep the old alias
        node.alias = alias[:6]
        node.changed = time.time()
        return True

    # ---- routes (add_route / update_route / update_lt) ------------------
    def add_route(self, peer: Peer, call: str, quality: int) -> Node | None:
        call = norm_call(call)
        node = self.nodes.get(call)
        if node is None and self._usable(peer, call, quality):
            node = self.add_node(call)
        if node is not None:
            self.update_route(peer, node.call, quality)     # filters lock / penalty once
        return node

    def _usable(self, peer: Peer, call: str, quality: int) -> bool:
        """Would this report give a usable route (not locked, not unreachable)?"""
        return bool(quality) and int(quality) < HORIZON and (call, peer.call) not in self.route_blocks

    def _filter_block(self, peer: Peer, call: str, quality: int) -> int:
        """Locked / penalized way: remember what the neighbour reports. A fast-learned quality
        (LEARN, from a frame that came over this neighbour, e.g. a NRR answer) is no report of
        the neighbour and never replaces the remembered one."""
        key = (call, peer.call)
        quality = int(quality) if int(quality) < HORIZON else 0
        if key not in self.route_blocks:
            penalty = self.route_penalty.get(key)
            if penalty is None:
                return quality
            if quality != LEARN or not penalty[1]:
                penalty[1] = quality
            return self._penalized(penalty)
        if quality != LEARN or not self.route_blocks[key]:
            self.route_blocks[key] = quality
        return 0

    @staticmethod
    def _penalized(penalty: list) -> int:
        factor, reported = penalty
        if not reported or reported == LEARN:
            return int(reported)
        return min(HORIZON - 1, int(reported) * int(factor))

    def penalize_route(self, call: str, peer_call: str, factor: int):
        """Probation: the way counts `factor` times worse; factor 1 ends it (reported quality).
        A lock of the same way is lifted first (its last reported quality is the base)."""
        key = (call, peer_call)
        peer = next((p for p in self.peers if p.call == peer_call), None)
        entry = peer.routes.get(call) if peer is not None else None
        if key in self.route_blocks:
            reported = self.route_blocks.pop(key)
        elif key in self.route_penalty:
            reported = self.route_penalty[key][1]
        else:
            reported = entry.quality if entry is not None else 0
        if int(factor) <= 1:
            self.route_penalty.pop(key, None)
            quality = reported
        else:
            penalty = self.route_penalty[key] = [int(factor), int(reported or 0)]
            quality = self._penalized(penalty)
        if peer is not None and call in peer.routes and (reported or entry.quality):
            self._set_route(peer, call, quality)

    def block_route(self, peer: Peer, call: str):
        """Route check effect / manual block: the route gets local quality 0 (like a timeout)."""
        entry = peer.routes.get(call)
        key = (call, peer.call)
        penalty = self.route_penalty.pop(key, None)
        if key not in self.route_blocks:
            self.route_blocks[key] = penalty[1] if penalty is not None else (entry.quality if entry is not None else 0)
        if entry is not None and entry.quality:
            self._set_route(peer, call, 0)

    def unblock_route(self, call: str, peer_call: str):
        """Lift a block: the last quality the peer reported is valid again (INP only reports
        changes, so it is restored here instead of waiting for a new report)."""
        reported = self.route_blocks.pop((call, peer_call), None)
        peer = next((p for p in self.peers if p.call == peer_call), None)
        if reported and peer is not None and call in peer.routes:
            self._set_route(peer, call, reported)

    def update_route(self, peer: Peer, call: str, quality: int):
        quality = self._filter_block(peer, call, quality)
        stab = self.stability
        if stab is not None and quality != LEARN:
            entry = peer.routes.get(call)
            if entry is not None and not stab.take_route(peer, call, int(entry.quality or 0), int(quality)):
                # PRIO 96 6.3: a further improvement within report_min_s - the quality stays, but the way was
                # reported again: it stays alive (R68 review K3; report_min_s may reach ROUTE_TIMEOUT)
                entry.timeout = 0 if peer.secured else ROUTE_TIMEOUT
                entry.updated = time.time()
                return
        self._set_route(peer, call, quality)

    def _set_route(self, peer: Peer, call: str, quality: int):
        entry = peer.route(call)
        quality = int(quality)
        if quality >= HORIZON:
            quality = 0
        if bool(entry.quality) != bool(quality):
            self.log_change('route+' if quality else 'route-', f'{call} via {peer.call}')
        lost = bool(entry.quality) and not quality
        entry.quality = quality
        entry.timeout = 0 if peer.secured else ROUTE_TIMEOUT
        entry.updated = time.time()
        if lost and self.stability is not None:
            self.stability.route_lost(self, peer, call)        # PRIO 96 6.2: echo hold-down

    @staticmethod
    def update_lt(peer: Peer, call: str, lt: int):
        peer.route(call).lt = int(lt)

    # ---- quality ---------------------------------------------------------
    @staticmethod
    def getquality(route_qual: int, peer: Peer) -> int:
        if not route_qual or not peer.quality or getattr(peer, 'fault', False) or getattr(peer, 'reach_block', False):
            return 0        # reach_block (P181, routing.reach strict): no proof that it hears us
        if is_netrom_class(peer.typ):
            return min(HORIZON, route_qual + peer.quality)
        return route_qual

    @classmethod
    def is_alternative(cls, entry, peer: Peer) -> bool:
        """A way that counts as another way to the destination: reported, not only fast-learned (LEARN, e.g.
        from a NRR answer), usable and below HORIZON. One rule for the probation (route_check.has_alternative)
        and the flap damping (find_best), KOORDINATION NETROM-111 / Testwache R49-FLAP-1."""
        if entry is None or not entry.quality or entry.quality == LEARN:
            return False
        quality = cls.getquality(entry.quality, peer)
        return bool(quality) and quality < HORIZON

    def find_best(self, call: str, options: int = DG,
                  notthis: Peer | None = None, port_ok=None, candidates=None) -> tuple[int, Peer | None]:
        """do_find_best_qual(): lowest transport time over usable peers.
        port_ok(port_id) -> bool (PoPT): only links on allowed ports (Telnet uplink: link_ports).
        candidates (PRIO 131, snapshot): the peers with a route to call, in the order of self.peers - the same
        answer as all peers (one without a route is skipped anyway), without a walk over every link per node."""
        damp = self.flap_damp if self.flap_damp is not None and self.flap_damp.damped else None
        stab = self.stability if self.stability is not None and self.stability.on else None
        cands = []
        usable = 0
        factored = False
        for peer in (self.peers if candidates is None else candidates):
            if peer is notthis or not (peer.options & options):
                continue
            if port_ok is not None and not port_ok(peer.port_id):
                continue
            entry = peer.routes.get(call)
            if entry is None:
                continue
            quality = self.getquality(entry.quality, peer)
            if not quality:
                continue
            factor = 1
            if self.is_alternative(entry, peer):    # not at HORIZON, not only fast-learned (R49-FLAP-1)
                usable += 1
                if damp is not None:
                    factor = damp.factor(peer)
                if stab is not None:
                    factor *= stab.factor(peer)     # PRIO 96 7.1: demoted neighbour
                if getattr(peer, 'reach_soft', False):
                    factor *= REACH_SOFT_FACTOR     # P181 soft: no proof that it hears us - only without another way
                factored = factored or factor > 1
            cands.append([quality, peer, entry, factor])
        if factored and usable > 1:
            # NETROM-110 / PRIO 96 7.1: a wobbly link or a demoted neighbour counts `factor` times worse, only if
            # another usable way exists (only way: unchanged, like the probation); below HORIZON, a damped way never
            # becomes 'unreachable', and a way at HORIZON never becomes reachable by it (Testwache R49-FLAP-1)
            for c in cands:
                if c[3] > 1 and c[0] < HORIZON:
                    c[0] = min(HORIZON - 1, c[0] * c[3])
        ways = [(c[0], c[1], c[2]) for c in cands]
        if stab is not None:
            return stab.choose(self, call, options, ways, notthis is not None or port_ok is not None)
        best_q, best_p = 0, None
        for quality, peer, _entry in ways:
            if not best_q or quality < best_q:
                best_q, best_p = quality, peer
        return best_q, best_p

    def iscall(self, call: str, options: int = DG, port_ok=None) -> tuple[Node | None, Peer | None, int]:
        node = self.find_node(call)
        if node is None:
            return None, None, 0
        quality, peer = self.find_best(node.call, options, port_ok=port_ok)
        return node, peer, quality

    def update_peer_quality(self, peer: Peer, my_quality: int = DONT_CHANGE_QUAL,
                            his_quality: int = DONT_CHANGE_QUAL):
        """Quality of a neighbour after a new measurement."""
        if his_quality != DONT_CHANGE_QUAL:
            peer.his_quality = _range(his_quality) if his_quality > 0 else 0
        if my_quality != DONT_CHANGE_QUAL:
            peer.my_quality = _smooth(peer.my_quality, my_quality) if my_quality > 0 else 0
        if THENETMOD and peer.typ == THENET:
            pass    # THENETMOD: N- keeps its quality (worqua or L4 QUAL), it is not measured
        elif peer.my_quality == 0:
            peer.quality = 0
        elif peer.typ == FLEXNET:
            peer.quality = _range((peer.my_quality + (peer.his_quality or 6000)) // 2)
        else:
            peer.quality = peer.my_quality

    def set_peer_typ(self, peer: Peer, typ: int):
        if typ != peer.typ:
            self.log_change('type', f'{peer.call}: {TYPE_CODES.get(peer.typ)} -> {TYPE_CODES.get(typ)}')
        peer._apply_type(typ)
        if typ == 0:    # INP: report everything after link setup
            for entry in peer.routes.values():
                entry.reported_quality = 0

    # ---- peer link events ------------------------------------------------
    def clear_peer(self, peer: Peer, keep=()):
        """Drop all routes learned via this peer (connect/disconnect); keep: destinations whose route stays
        (TB-NR-1: the N- neighbour with a fixed quality itself)."""
        dropped = [call for call in peer.routes if call not in keep]
        if dropped:
            self.log_change('clear', f'routes via {peer.call} dropped')
        for call in dropped:
            del peer.routes[call]
        self.drop_unreachable_nodes()

    def reset_peer(self, peer: Peer):
        """Link reset of a neighbour."""
        if peer.typ <= 1:   # INP / TNN fall back to NET/ROM until re-detected
            self.set_peer_typ(peer, NETROM)
        for entry in peer.routes.values():
            entry.reported_quality = 0
            if entry.quality and (entry.timeout == 0 or entry.timeout > 4):
                entry.timeout = 4
        self.update_peer_quality(peer, 0, DONT_CHANGE_QUAL)
        self.drop_unreachable_nodes()

    def drop_unreachable_nodes(self) -> list[str]:
        """ PRP-138 (x50: 1.5 s under the lock in the worker's minute tick): the peers with a route to a node come
        once from route_index() - only they can hold or lose its route; the same nodes dropped as with a walk over
        every link per node """
        dropped = []
        via = self.route_index()
        for call in list(self.nodes):
            peers = via.get(call, ())
            alive = False
            for peer in peers:
                entry = peer.routes.get(call)
                if entry and (entry.quality or entry.reported_quality):
                    alive = True
                    break
            if not alive:
                del self.nodes[call]
                for peer in peers:
                    peer.routes.pop(call, None)
                dropped.append(call)
                self.log_change('node-', call)
        if dropped and self.on_nodes_lost is not None:
            self.on_nodes_lost(dropped)
        return dropped

    def minute_tick(self, max_lt: int):
        """Minute service: route timeouts and hop limit."""
        for peer in self.peers:
            for call, entry in peer.routes.items():
                if entry.lt > max_lt and entry.quality:
                    self.update_route(peer, call, 0)
                if entry.timeout:
                    entry.timeout -= 1
                    if entry.timeout == 0:
                        self.update_route(peer, call, 0)
                elif not peer.secured and entry.quality:
                    entry.timeout = ROUTE_TIMEOUT

    # ---- snapshot for GUI / CLI ------------------------------------------
    def route_index(self) -> dict:
        """ caller holds the lock: node call -> the peers with a route to it, in the order of self.peers - the
        candidates of find_best, found once in O(routes) (PRIO 131; PRP-120 for the CLI tables) """
        via = {}
        for peer in self.peers:
            for call in peer.routes:
                via.setdefault(call, []).append(peer)
        return via

    SNAP_CHUNK = 500        # PRIO 131: node rows built per hold of the lock (a caller holding it: all at once)

    def snapshot(self, with_nodes: bool = True) -> dict:
        """ peers, nodes (with their routes) and the last changes. PRIO 131 (x50: 7500 nodes x 1100 links, the
        lock held 9-21 s): the peers with a route to each node are found once, in the order of self.peers -
        O(nodes + routes) instead of O(nodes x links); the node rows are built SNAP_CHUNK at a time, the lock
        free in between (a caller that holds it keeps it: one consistent copy as before) """
        with self.lock:
            peers = [peer.snapshot() for peer in self.peers]
            changes = list(self.changes[-200:])
            via = self.route_index() if with_nodes else {}
            calls = list(self.nodes) if with_nodes else []
        nodes = []
        for start in range(0, len(calls), self.SNAP_CHUNK):
            if start:
                time.sleep(0)       # the lock is not fair: a thread waiting for it gets it between two chunks
            with self.lock:
                self._node_rows(calls[start:start + self.SNAP_CHUNK], via, nodes)
        nodes.sort(key=lambda n: (n['alias'] or n['call']).upper())
        return dict(peers=peers, nodes=nodes, changes=changes)

    def _node_rows(self, calls, via, nodes):
        """ holds the lock: the rows of these nodes (one that went meanwhile is left out) """
        for call in calls:
            node = self.nodes.get(call)
            if node is None:
                continue
            routes = []
            cands = via.get(node.call, ())
            for peer in cands:
                entry = peer.routes.get(node.call)
                if entry is None:
                    continue
                routes.append(dict(
                    peer=peer.call, port_id=peer.port_id, typ=peer.type_code,
                    route_quality=entry.quality, quality=self.getquality(entry.quality, peer),
                    lt=entry.lt, timeout=entry.timeout, reported=entry.reported_quality,
                    updated=entry.updated,
                ))
            best_q, best_p = self.find_best(node.call, DG | 2 | 4, candidates=cands)
            routes.sort(key=lambda r: (r['quality'] == 0, r['quality']))
            nodes.append(dict(
                call=node.call, alias=node.alias, hidden=node.hidden, ip=node.ip,
                best_quality=best_q, best_peer=best_p.call if best_p else '',
                best_port=best_p.port_id if best_p else -1,
                hops=(best_p.routes[node.call].lt if best_p else 0),
                routes=routes, first_seen=node.first_seen, changed=node.changed,
            ))
