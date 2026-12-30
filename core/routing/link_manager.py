"""
Link manager: builds the peer table from the configuration, keeps the L2
interlinks (AX.25 connections from the node call to the neighbours) up and
resolves AXIP addresses.

AXIP resolution order (user requirement):
    1. address configured at the link
    2. MH list (last heard address of the call on that port)
    3. UserDB (only the AXIP address is taken from it)

Connect/disconnect requests are executed in the PoPT core thread
(`core_task`), because creating connections touches the GUI.
"""
from __future__ import annotations
import time
from collections import deque

from cfg.logger_config import logger
from core.routing.debug_log import get as get_debug_log
from core.routing.link_fault import LinkFault
from core.routing.config import link_type_id, local_type_id, link_pause_default
from core.routing.constants import INP, TNN, THENET, NETROM, FLEXNET, LOCAL_TYPES, MEASURED_LOCAL, DEFAULT_LT, L4NOBAKE
from core.routing.routing_db import Peer
from ax25.ax25_netrom.codec import norm_call

DLOG = get_debug_log('link')
OLD_LINK_WAIT_S = 120     # PRP-317: longest wait for the old L2 link of a neighbour to end

RECONNECT_MIN = 30
LOCAL_ROUTE_QUALITY = 10     # TNN (LOCAL_ROUTEFIX): quality of a local route
RECONNECT_MAX = 600


def _count_try(engine, peer):
    """Neighbour audit (B14): one link attempt in the routing history (engines of tests may have none)."""
    history = getattr(engine, 'history', None)
    if history is not None and hasattr(history, 'link_try'):
        history.link_try(peer.call)


def mark_disco(conn, why: str):
    """NETROM-105: the routing ends this L2 link and says why (AX25Conn.l3_disco_why, read when the link ends)"""
    if why:
        try:
            conn.l3_disco_why = str(why)
        except AttributeError:
            pass


def link_end_cause(conn) -> str:
    """NETROM-105: why an interlink ended, for the change log: DISC/DM of the neighbour, our own DISC and why,
    no answer to polls. '' when the connection does not know (stand-ins)"""
    cause = str(getattr(conn, 'l2_end_cause', '') or '')
    if not cause and getattr(conn, 'l3_disco_why', ''):
        cause = f'own DISC: {conn.l3_disco_why}'
    return cause


class LinkManager:
    def __init__(self, engine):
        self.e = engine
        self._requests = deque()        # executed in core thread

    # ---- configuration -------------------------------------------------
    def build_peers(self, routing_cfg: dict) -> list[Peer]:
        old = {peer.key: peer for peer in self.e.db.peers}
        peers = []
        virtual = getattr(self.e, 'virtual_ports', frozenset())
        for link in routing_cfg.get('links', []):
            peer = Peer(dict(link, typ=link_type_id(link.get('typ', 'N'))))
            if peer.port_id in virtual:
                # a port that became a Telnet port (no radio): never a routing link there
                logger.warning(f'Port {peer.port_id}: routing link {peer.call} ignored: '
                               f'virtual port (Telnet), move the link to a radio port')
                self.e.db.log_change('link', f'{peer.call} port {peer.port_id}: ignored, virtual port')
                continue
            prev = old.get(peer.key)
            if prev is not None and prev.soll_typ == peer.soll_typ:
                # keep runtime state of unchanged links
                prev.cfg, prev.alias, prev.hidden, prev.enabled = peer.cfg, peer.alias, peer.hidden, peer.enabled
                prev.axip, prev.info, prev.constatus = peer.axip, peer.info, peer.constatus
                prev.no_export_via, prev.no_transit_with = peer.no_export_via, peer.no_transit_with
                prev.export_self_only, prev.transit_self_only = peer.export_self_only, peer.transit_self_only
                prev.bcast_nodes = peer.bcast_nodes
                if prev.rx_gate != peer.rx_gate:
                    prev.rx_since, prev.rx_lost = 0.0, False        # 3.5: the wait starts again
                prev.rx_gate, prev.rx_timeout_min = peer.rx_gate, peer.rx_timeout_min
                if prev.auto:
                    self._take_over_auto(prev)
                peer = prev
            peers.append(peer)
        self.apply_route_quality(peers, routing_cfg.get('route_quality', {}))
        for local in routing_cfg.get('local', []):
            if not local.get('enabled', True):
                continue
            call = norm_call(local.get('call'))
            if not call or call == self.e.node_call:
                continue
            peer = Peer(dict(call=call, alias=local.get('alias', ''), port_id=-1,
                             typ=local_type_id(local.get('typ', 'L')),
                             hidden=bool(local.get('hidden', False)), internal=True, enabled=True,
                             info='PoPT station'))
            prev = old.get(peer.key)
            if prev is not None and prev.soll_typ == peer.soll_typ:
                prev.alias, prev.hidden = peer.alias, peer.hidden
                peer = prev
            peers.append(peer)
        return peers

    @staticmethod
    def apply_route_quality(peers, table: dict):
        """ROUTES <call> QUAL= from the config (like the TNN start file 'R <call> QUAL=n'): the
        quality of an N- link. A running N- link takes it at once, a new one with its first broadcast
        (netrom_l3: instead of Min-Quality)."""
        table = dict(table or {})
        for peer in peers:
            quality = int(table.get(peer.call, 0) or 0)
            peer.cfg_quality = quality
            if quality and peer.typ == THENET and peer.quality > 0:
                peer.quality = quality

    def _take_over_auto(self, peer: Peer):
        """An auto link is now a configured link (GUI 'take over' / 'switch off', LINKS +):
        it keeps its runtime state (connection, measurements, routes), but no longer counts as
        an autorouting link. Its own export filter / transit lock apply, not the autorouting
        locks against all links, and an enabled link is connected by PoPT itself again."""
        peer.auto = False
        peer.auto_km = None
        peer.auto_source = ''
        peer.auto_since = 0.0
        peer.auto_down_since = 0.0
        peer.lock_export_all = False
        peer.lock_transit_all = False
        peer.connect_tries = 0
        peer.next_connect = 0.0
        state = 'enabled' if peer.enabled else 'disabled'
        self.e.db.log_change('link', f'{peer.call} port {peer.port_id}: autoroute link taken over as '
                                     f'configured link ({state})')
        DLOG.info('%s port %s: auto link taken over as configured link (%s)', peer.call, peer.port_id, state)

    def setup_static_routes(self):
        """Local links (L/L+) and own PoPT stations: permanent route.
        TNN register_neigb(): link quality 1 ('Messung simulieren'), route quality
        10 (= 100 ms, LOCAL_ROUTEFIX is set in TNN allmodif.h; without it 400)."""
        for peer in self.e.db.peers:
            if peer.soll_typ not in LOCAL_TYPES or not peer.enabled:
                continue
            if peer.soll_typ in MEASURED_LOCAL and not peer.internal:
                # L+ is measured (local_measure.py), no simulated first measurement
                node = self.e.db.find_node(peer.call)
                if node is not None and peer.routes.get(node.call) is not None:
                    self.apply_local_alias(peer, node)
                continue
            peer.quality = 1
            peer.link_state = 'up' if peer.internal else 'static'
            node = self.e.db.add_route(peer, peer.call, LOCAL_ROUTE_QUALITY)
            if node is not None:
                self.e.db.update_lt(peer, peer.call, 1)
                self.apply_local_alias(peer, node)

    @staticmethod
    def apply_local_alias(peer, node):
        alias = (peer.alias or '')
        if peer.hidden and not alias.startswith('#'):
            alias = '#' + (alias or peer.call.split('-')[0])[:5]
        if alias != node.alias:
            # set directly: an alias may also be removed again
            node.alias = alias[:6]
            node.changed = time.time()

    # ---- AXIP ---------------------------------------------------------------
    def _mh_list(self):
        """The MH list of the core: get_mh() method, else the get_MH property."""
        popt = self.e.popt
        get_mh = getattr(popt, 'get_mh', None)
        if callable(get_mh):
            return get_mh()
        mh = getattr(popt, 'get_MH', None)
        # PoPTCore.get_MH is a property; GUI roots and old fakes offer a method
        return mh() if callable(mh) and not hasattr(mh, 'mh_get_data_fm_call') else mh

    def resolve_axip(self, peer) -> tuple:
        if peer.axip[0]:
            return peer.axip
        call = peer.digis[0] if peer.digis else peer.call
        try:
            mh = self._mh_list()
            entry = mh.mh_get_data_fm_call(call, peer.port_id) if mh else None
            if entry is not None and entry.axip_add and entry.axip_add[0]:
                return tuple(entry.axip_add)
        except Exception as ex:
            logger.debug(f'Routing: MH AXIP lookup {call}: {ex}')
        try:
            from UserDB.UserDBmain import USER_DB
            axip = USER_DB.get_AXIP(call)
            if axip and axip[0]:
                return tuple(axip)
        except Exception as ex:
            logger.debug(f'Routing: UserDB AXIP lookup {call}: {ex}')
        return '', 0

    def is_axip_port(self, port_id: int) -> bool:
        port = self.e.get_port(port_id)
        return getattr(port, 'port_typ', '') == 'AXIP'

    # ---- link control (worker thread) -------------------------------------------
    def needs_l2_link(self, peer) -> bool:
        if not peer.enabled or peer.internal:
            return False
        if peer.soll_typ in LOCAL_TYPES:
            return False
        if L4NOBAKE and peer.soll_typ == NETROM:
            return False    # TNN (L4NOBAKE): type open - wait for the neighbour's link
        if peer.auto:
            return False    # autorouting: the neighbour connects us, never a permanent link from PoPT
        if peer.on_demand:
            return False    # TNN (THENETMOD): no permanent connect, connect on demand
        share = getattr(getattr(self, 'e', None), 'axip_share', None)
        if share is not None and share.no_new_link(peer):
            return False    # NETROM-107: address locked (two node programs behind it)
        return True

    def connect_on_demand(self, peer):
        """Worker thread: TNN connbr() from toneig()/iscall() for a N- segment without link."""
        if peer.conn is not None or peer.link_state == 'connecting' or not peer.enabled:
            return
        if not self.e.node_call:
            return
        share = getattr(self.e, 'axip_share', None)
        if share is not None and share.no_new_link(peer):
            return          # NETROM-107
        peer.connect_tries += 1
        _count_try(self.e, peer)
        peer.set_link_state('connecting')
        self.e.db.log_change('link', f'{peer.call}: N- link on demand')
        self._requests.append(('connect', peer))

    def idle_check(self, now: float):
        """THENETMOD SetL4Timeout(): a N- link on demand without L3 traffic for L4-Timeout
        seconds is dropped (no-activity timeout of the L2 link)."""
        limit = int(self.e.params.get('l4_timeout', 900))
        for peer in self.e.db.peers:
            if peer.on_demand and peer.is_up and peer.conn is not None and peer.l3_activity:
                if now - peer.l3_activity >= limit:
                    peer.l3_activity = 0.0
                    self.e.db.log_change('link', f'{peer.call}: no L3 activity for {limit} s, N- link down')
                    self.disconnect(peer, f'no L3 activity for {limit} s')

    def tick(self):
        """Every second: (re)connect links that are down."""
        now = time.time()
        self.idle_check(now)
        for peer in self.e.db.peers:
            if not self.needs_l2_link(peer):
                if peer.conn is not None and not peer.enabled:
                    self.disconnect(peer, 'link switched off')
                continue
            if peer.conn is not None or peer.link_state == 'connecting':
                if peer.link_state == 'connecting' and now - peer.last_change > 120:
                    peer.set_link_state('down')     # request lost
                    peer.demand_queue.clear()
                continue
            if now < peer.next_connect:
                continue
            if not self.port_ready(peer):
                continue
            if self.old_link_ending(peer):
                continue            # PRP-317: wait (no try) until the old L2 link of this neighbour has ended
            peer.connect_tries += 1
            _count_try(self.e, peer)
            delay = self.retry_pause(peer.connect_tries, peer.port_id)
            peer.next_connect = now + delay
            if peer.soll_typ != INP:
                self.e.l3.send_mini_beacon(peer)
            peer.set_link_state('connecting')
            self._requests.append(('connect', peer))
            DLOG.debug('connect %s port %s try %d, next try in %d s', peer.call, peer.port_id,
                       peer.connect_tries, delay)

    def port_ready(self, peer) -> bool:
        """NETROM-105 (operation 2.127.63): while a port restarts (e.g. its AXIP station list changed) it is not
        in the port list for a moment; a connect then failed with 'Invalid Port' and counted as a failed try.
        Now the link waits for the port, without a try, and connects as soon as it runs again."""
        if getattr(getattr(self.e, 'popt', None), 'port_manager', None) is None:
            return True                 # no port manager (simulations): nothing to wait for
        port = self.e.get_port(peer.port_id)
        up = port is not None and LinkFault._port_up(port)
        waiting = getattr(peer, 'port_wait', False)
        if not up and not waiting:
            DLOG.info('%s port %s: port not running, link waits for it', peer.call, peer.port_id)
        elif up and waiting:
            DLOG.info('%s port %s: port runs again, link set up', peer.call, peer.port_id)
        peer.port_wait = not up
        return up

    def pair_in_port(self, peer, own_call: str, skip=None) -> bool:
        """PRP-317: an L2 link between own_call and the neighbour's call (either direction, digis aside) is in the
        neighbour's port; skip: a connection that does not count (the peer's own link)"""
        if getattr(getattr(self.e, 'popt', None), 'port_manager', None) is None:
            return False                # no port manager (simulations)
        conns = getattr(self.e.get_port(peer.port_id), 'connections', None)
        if not isinstance(conns, dict):
            return False
        pair = {norm_call(own_call), norm_call(peer.call)}
        for conn in list(conns.values()):
            if conn is skip:
                continue
            if {norm_call(getattr(conn, 'my_call_str', '')), norm_call(getattr(conn, 'to_call_str', ''))} == pair:
                return True
        return False

    @staticmethod
    def wrong_ssid(conn, own_call: str, what: str) -> bool:
        """PRP-317 (KOORDINATION): a routing link is never set up under another call than the one asked for (the
        port takes the next free SSID when the address is in use, R46 L1). True: conn ended at once, a warning."""
        got = getattr(conn, 'my_call_str', '')
        if not isinstance(got, str) or not got:
            return False            # no call to compare (stand-in connections of tests and simulations)
        got = norm_call(got)
        if got == norm_call(own_call):
            return False
        logger.warning(f'Routing: {what} {getattr(conn, "to_call_str", "")}: the port set it up as {got} instead '
                       f'of {norm_call(own_call)} (address in use) - ended at once')
        try:
            conn.conn_disco()
        except Exception as ex:     # noqa: BLE001  the try counts as failed in any case
            logger.warning(f'Routing: ending the {got} connection failed: {ex}')
        return True

    def old_link_ending(self, peer) -> bool:
        """PRP-317 (routing hunt: N+ / N- switch under load): an L2 link between our node call and this neighbour
        is still in the port although the peer has none any more - the old link of a type switch or reload, its
        DISC not answered yet. A connect now got the next free SSID (port: R46 L1, own station call), the neighbour
        took that as a user connect to its node, not as its link, and every connect of its own was ended here as a
        'second L2 link': a half-open link for minutes. Now the link waits, without a try, until the old one ends;
        at most OLD_LINK_WAIT_S (AX.25 ends an unanswered DISC long before), then it tries as before - and a link
        the port sets up under another SSID is ended at once (wrong_ssid) and counts as a failed try."""
        if self.pair_in_port(peer, self.e.node_call, skip=peer.conn):
            now = time.time()
            since = getattr(peer, 'old_link_wait', 0.0)
            if not since:
                peer.old_link_wait = now
                DLOG.info('%s port %s: old L2 link still ending, new link waits for it', peer.call, peer.port_id)
                return True
            if now - since < OLD_LINK_WAIT_S:
                return True
            logger.warning(f'Routing: link {peer.call} port {peer.port_id}: the old L2 link did not end within '
                           f'{OLD_LINK_WAIT_S} s, new link tried anyway')
            return False
        if getattr(peer, 'old_link_wait', 0.0):
            peer.old_link_wait = 0.0
            DLOG.info('%s port %s: old L2 link ended, link set up', peer.call, peer.port_id)
        return False

    def retry_pause(self, tries: int, port_id=None) -> int:
        """Pause (s) after connect try number `tries` (failed tries in a row + this one). First
        link_tries_fast tries: 30 s doubling up to RECONNECT_MAX (as before); then the pause keeps
        doubling from RECONNECT_MAX up to the longest pause (B1: a dead neighbour is called less often).
        Never longer than the longest pause, also in the first tries."""
        fast = max(1, int(self.e.params.get('link_tries_fast', 6) or 6))
        top = self.longest_pause(port_id)
        tries = max(1, int(tries))
        if tries <= fast:
            return min(top, RECONNECT_MAX, RECONNECT_MIN * (2 ** min(5, tries - 1)))
        return min(top, RECONNECT_MAX * (2 ** min(10, tries - fast)))

    def longest_pause(self, port_id=None) -> int:
        """params link_pause_max, 0 = by the port type (config.link_pause_default)"""
        own = int(self.e.params.get('link_pause_max', 0) or 0)
        if own > 0:
            return max(RECONNECT_MIN, own)
        port_typ = getattr(self.e, 'port_typ', None)
        return link_pause_default(port_typ(port_id) if port_typ is not None and port_id is not None else '')

    def heard(self, peer, what: str):
        """A frame of the neighbour arrived while its link is down (B1): it lives, the pause ends and
        the count starts again; the next try follows on the next second."""
        if peer.is_up or peer.conn is not None or not peer.connect_tries:
            return
        if time.time() < peer.next_connect:
            DLOG.info('%s port %s heard (%s): pause after %d tries ends', peer.call, peer.port_id, what,
                      peer.connect_tries)
        self.reset_tries(peer)

    @staticmethod
    def reset_tries(peer):
        peer.connect_tries = 0
        peer.next_connect = 0.0

    def request(self, action: str, obj):
        """Worker thread: work that has to run in the core thread (connection manager)."""
        self._requests.append((action, obj))

    def disconnect(self, peer, why: str = ''):
        """why: the routing's reason, shown in the 'down' line of the change log (NETROM-105)"""
        if peer.conn is not None:
            mark_disco(peer.conn, why)
            self._requests.append(('disconnect', peer.conn))

    def reset(self, peer, why: str):
        """K8 (interop, silent Xnet): a routing link reset (L3RTT timeout). Before, disconnect() only asked L2 for
        an orderly end: with L3 frames still waiting, L2 sent the DISC after up to DISCO_FLUSH_S (300 s) without
        progress, and the peer stayed up with its routes and nodes all that time - routing over a dead link.
        Now the routes go at once (_link_down of this connection, worker thread) and L2 ends the link at once: the
        second conn_disco() (hard end) sends the DISC now and drops the waiting frames. Without waiting data the
        first call sends the DISC as before (nothing changes on the wire). A late L2 end of this connection finds
        no peer any more; the new link waits until the old one has left the port (PRP-317)."""
        conn = peer.conn
        if conn is None:
            return
        mark_disco(conn, why)
        routes = len(getattr(peer, 'routes', None) or ())
        self._requests.append(('reset', conn))
        self.e._link_down(conn, '', f'own DISC: {why}' if why else 'own DISC')
        logger.info(f'Routing: link {peer.call} port {peer.port_id} reset ({why or "routing"}): '
                    f'{routes} route(s) withdrawn at once, L2 link ended now')

    @staticmethod
    def _reset_l2(conn):
        """K8, core thread: end the L2 link of a routing reset now. conn_disco() sends the DISC at once when nothing
        waits; when data waits it only starts the orderly end (up to DISCO_FLUSH_S), then the second call ends the
        link hard and the waiting frames are dropped. Only for the routing link itself, never another connection."""
        conn.conn_disco()
        if not getattr(conn, '_await_disco', False):
            return
        frames = len(getattr(conn, '_tx_buf_l3', None) or ()) + len(getattr(conn, 'tx_buf_unACK', None) or ())
        pending = getattr(conn, '_tx_pending_bytes', None)
        try:
            size = pending() if callable(pending) else None
        except Exception:       # noqa: BLE001  only the log line; the hard end follows in any case
            size = None
        conn.conn_disco()
        logger.info(f'Routing: {getattr(conn, "uid", "")}: hard L2 end of the reset routing link, {frames} frame(s)'
                    f'{f" / {size} bytes" if size is not None else ""} dropped')

    def l2_srtt10(self, peer) -> int:
        """L2 smoothed RTT in 10 ms (for THENET peers)."""
        try:
            return max(1, int(float(peer.conn.RTT_Timer.rtt_average) * 100))
        except Exception:
            return 100

    # ---- core thread -----------------------------------------------------------
    def core_task(self):
        while self._requests:
            try:
                action, obj = self._requests.popleft()
            except IndexError:
                return
            try:
                if action == 'connect':
                    self._connect(obj)
                elif action in ('disconnect', 'disconnect_conn'):
                    obj.conn_disco()            # why: mark_disco() before the request
                elif action == 'reset':
                    self._reset_l2(obj)
                elif action == 'measure':
                    self.e.lplus.connect(obj)
                elif action == 'send_text':
                    conn, data = obj            # L- probe / link request line (PID 0xF0, PRIO 112)
                    conn.send_l3_frame(data, pid=0xF0)
                elif action == 'downlink':
                    self.e.start_downlink(*obj)
            except Exception as ex:
                logger.error(f'Routing: link {action} failed: {ex}', exc_info=True)

    def _connect(self, peer):
        node_call = self.e.node_call
        if not node_call or peer.conn is not None:
            return
        if not peer.enabled:
            # switched off after tick() queued the request (worker -> core thread)
            self.e.post('link_failed', peer, '')
            return
        if getattr(getattr(self.e, 'popt', None), 'port_manager', None) is not None and \
                self.e.get_port(peer.port_id) is None:
            # the port went away between tick() and now (restart): no failed try, the link waits for the port
            DLOG.info('connect %s port %s: port not running, link waits for it', peer.call, peer.port_id)
            self.e.post('link_port_wait', peer)
            return
        if self.old_link_ending(peer):
            # PRP-317: the old link is still there (it came back between tick() and now): no connect under another
            # SSID, the try does not count, the link is set up once the old one has ended
            self.e.post('link_port_wait', peer)
            return
        cm = self.e.popt.connection_manager
        axip = self.resolve_axip(peer) if self.is_axip_port(peer.port_id) else ('', 0)
        conn, msg = cm.new_outgoing_connection(
            dest_call=peer.call, own_call=node_call, via_calls=list(peer.digis), port_id=peer.port_id,
            axip_add=axip, exclusive=True, is_service=True,
        )
        if not conn:
            peer.last_error = str(msg).strip()
            DLOG.info('connect %s port %s refused: %s', peer.call, peer.port_id, peer.last_error)
            self.e.post('link_failed', peer, peer.last_error)
            return
        if self.wrong_ssid(conn, node_call, 'link'):
            # a failed try (pause from 30 s): never a link under another SSID, and no new connect every second
            peer.last_error = 'address in use (old link still there)'
            self.e.post('link_failed', peer, peer.last_error)
            return
        conn.set_l3_link(self.e)
        self.e.post('link_connecting', peer, conn)
