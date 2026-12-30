# Contains parts adapted from TheNetNode-CB (licence ALAS, NORD><LINK); see THIRD_PARTY.md.
"""
NET/ROM network layer (L3) for PoPT, behaviour as TheNetNode-CB shows it on the air:

  foreign_protocols_netrom.md  sections 1 (L3, NODES), 3 (N+: L3RTT, BROAD), 4 (INP)
  netrom_popt_deviations.md  PoPT additions and deviations
  TNN manual (N)ODES, (R)OUTES, (L)INKS, (P)ARMS

All methods run in the routing worker thread.
"""
import logging
import time

from ax25.ax25_netrom import codec
from ax25.ax25_netrom.codec import norm_call
from ax25.ax25_netrom.l2_queue import count_l3_enqueue, l2_seq_mark
from cfg.log_helpers import log_throttled
from cfg.logger_config import logger
from core.routing.debug_log import get as get_debug_log
from core.routing.link_manager import mark_disco
from core.routing.constants import (
    INP, TNN, THENET, NETROM, LEARN, HORIZON, DIRTY, DEFAULT_LT, LEARNQUAL, L3_RTT_TIME,
    L3_RTT_TIMEOUT, L3_RTT_DEFER_MAX, L3_RTT_ECHO_MAX, L3_RTT_FAST_TIME, DONT_CHANGE_QUAL, DG, VC, VC_FAR, HOST_MASK, rtt2qual, qual2rtt, is_netrom_class,
    LOCAL_TYPES, THENETMOD, L4NOBAKE, OBC_INI, OBC_BRO, DEMAND_QUEUE_MAX, ROUTE_TIMEOUT, TYPE_CODES,
)

DLOG = get_debug_log('l3')


def inp_hint(peer, why: str):
    """ R69 B3 (TestBBS): a neighbour that speaks INP ($N in L3RTT, RIF) on a link that is no type I keeps
        unsecured routes: INP reports only changes, so they expire after ROUTE_TIMEOUT minutes in a quiet net.
        The type stays the sysop's choice (no switch); one WARNING per neighbour and run, flag inp_hint for the
        link views (peer snapshot, status block of routing.log) """
    soll = getattr(peer, 'soll_typ', INP)
    if getattr(peer, 'typ', INP) == INP or getattr(peer, 'inp_hint', False):
        return
    if soll == INP or (L4NOBAKE and soll == NETROM):
        return      # type I (after a link reset 'N' until $N comes) or 'N' that $N turns into I: no hint
    peer.inp_hint = True
    logger.warning(f"NET/ROM: neighbour {peer.call} (port {peer.port_id}) speaks INP ({why}), link type "
                   f"{TYPE_CODES.get(peer.soll_typ, '?')}: set link type I, else its routes expire after "
                   f"{ROUTE_TIMEOUT} min without a change")

CHANGES = 0
ALL = 1


def _names_us(engine, best_call: str) -> bool:
    best_call = str(best_call or '').upper()
    return best_call == str(getattr(engine, 'node_call', '') or '').upper() or engine.is_own_call(best_call)


def _reach_named(engine, peer):
    """ P181: the neighbour's NODES name us with us as best neighbour (engines of tests may have no reach) """
    reach = getattr(engine, 'reach', None)
    if reach is not None:
        reach.nodes_named_us(peer.call, peer.port_id)


def _count_echo(engine, peer, dest: str):
    """Neighbour audit (B14): a target the neighbour reports back to us (engines of tests may have no history)."""
    history = getattr(engine, 'history', None)
    if history is not None and hasattr(history, 'echo'):
        history.echo(peer.call, dest)

class NetRomL3:
    def __init__(self, engine):
        self.e = engine
        self.db = engine.db
        self._bake_timer = {}           # THENETMOD: minutes per port since the last N- bake

    # ------------------------------------------------------------------
    # helpers
    @property
    def myid(self) -> str:
        return self.e.node_call

    def send_i(self, peer, frame: bytes) -> bool:
        return self._send_i(peer, frame)

    def _send_i(self, peer, frame: bytes) -> bool:
        """Queue one L3 frame on the link to peer. True when it is queued (on an N- link on demand:
        waiting for the link), False when it is dropped (no link, wait queue full, refused by L2)."""
        conn = peer.conn
        if conn is None or not peer.is_up:
            if peer.on_demand and peer.enabled:
                # THENETMOD toneig(): no link -> connbr(), the frame waits in the new link
                queued = len(peer.demand_queue) < DEMAND_QUEUE_MAX
                if queued:
                    peer.demand_queue.append(bytes(frame))
                else:
                    self.e.stat('l3_demand_dropped')
                    log_throttled(logger, logging.WARNING, ('netrom_demand_full', peer.call),
                                  f'NetRom L3: {peer.call} link on demand not up yet, wait queue full '
                                  f'({DEMAND_QUEUE_MAX} frames), frame dropped')
                self.e.links.connect_on_demand(peer)
                return queued
            return False
        peer.l3_activity = time.time()
        if not count_l3_enqueue(peer, conn, lambda: conn.send_l3_frame(frame, 0xCF)):
            # empty frame or larger than the PID 0x08 segments can carry: never on the link
            self.e.stat('l3_tx_refused')
            log_throttled(logger, logging.ERROR, ('netrom_tx_refused', peer.call),
                          f'NetRom L3: {peer.call} L3 frame of {len(frame)} bytes refused by the link, dropped')
            return False
        peer.stats['tx_frames'] += 1
        peer.stats['tx_bytes'] += len(frame)
        self.e.trace('TX', peer, frame)
        return True

    @staticmethod
    def congested(peer, limit: int) -> bool:
        conn = peer.conn
        if conn is None:
            return True
        try:
            return (int(getattr(conn, 'l3_tx_queue_len', 0)) + len(getattr(conn, 'tx_buf_unACK', {}))) > limit
        except Exception as ex:
            # a connection object without these counters: count it as free (never blocks routing traffic)
            log_throttled(logger, logging.DEBUG, ('netrom_congested', peer.call),
                          f'NetRom L3: {peer.call} queue length unreadable ({ex!r}), taken as free')
            return False

    def propagate_node_update(self, call: str):
        """Node options (alias, ip) changed: INP peers get them again (DIRTY)."""
        for peer in self.db.peers:
            if peer.typ == INP:
                entry = peer.routes.get(call)
                if entry is not None and entry.reported_quality:
                    entry.reported_quality = DIRTY

    # ------------------------------------------------------------------
    # RX: I-frames on an interlink (netrom_rx)
    def flush_demand_queue(self, peer):
        """Link of a N- segment on demand is up: send the frames that caused it."""
        frames, peer.demand_queue = peer.demand_queue, []
        for frame in frames:
            self._send_i(peer, frame)

    def rx_frame(self, peer, payload: bytes):
        peer.l3_activity = time.time()          # TNN: an L3 I frame restarts the link inactivity timer
        peer.stats['rx_frames'] += 1
        peer.stats['rx_bytes'] += len(payload)
        self.e.trace('RX', peer, payload)
        if not payload:
            return
        if payload[0] == codec.NODES_SIGNATURE:
            self._share_broadcast(peer)
            if codec.is_rif(payload):
                self.rx_inp_broadcast(peer, payload)
            return
        head = codec.parse_l3(payload)
        if head is None or len(payload) < 20:
            peer.stats['errors'] += 1
            return
        peer.stats['rx_l3'] += 1
        origin, dest = head['origin'], head['destination']
        # L3 heard list (TNN L3MHEARD), bytes after the L3 header
        if origin != self.myid:
            self.e.l3heard.rx(origin, peer.port_id, max(0, len(payload) - 15))
        ttl = max(0, int(head['ttl']) - 1)
        opcode = payload[19] & codec.OP_MASK
        # fast learn (orgnod, LEARN): only if we have no route via this peer yet
        if origin != self.myid and not self.e.is_own_call(origin):
            entry = peer.routes.get(origin)
            if entry is None or not entry.quality:
                if self.db.add_route(peer, origin, LEARN) is not None:
                    self.db.update_lt(peer, origin, DEFAULT_LT)
        if codec.is_nrr(payload):
            # TNN netrom_rx: L3TCPUDP with l4hdr0 == 0 and l4hdr1 == 1 is a Record Route frame
            self.e.nrr.rx(peer, origin, dest, ttl, payload)
            return
        if dest == codec.L3RTT_CALL:
            if origin == peer.call or origin == self.myid:
                self.rx_l3rtt_frame(peer, origin, ttl, payload)
            else:
                # NETROM-107: link-local frame of another node on this link: maybe a second program behind the address
                share = getattr(self.e, 'axip_share', None)
                if share is not None:
                    share.foreign_l3(peer, origin)
            return
        if dest == self.myid and opcode == 0:
            # opcode 0 (no NRR) to us with 0x0C 0x0C 0 0 0 is an IP datagram (foreign_protocols_netrom.md §7)
            self.e.rx_peer = peer               # IP forwarding checks the transit lock
            self.e.rx_origin = origin
            try:
                self.e.ip.rx_netrom(origin, payload)
            finally:
                self.e.rx_peer = None
                self.e.rx_origin = ''
            return
        if dest == self.myid or self.e.is_local_station(dest):
            if self._source_reachable(origin):
                self.e.l4.rx_frame(peer, origin, dest, payload)
            return
        # transit
        options = (DG | VC | VC_FAR) if opcode == codec.OP_CONNECT_REQUEST else DG
        node, best, _quality = self.db.iscall(dest, options)
        if node is None or best is None:
            self.e.stat('l3_no_route')
            return
        if best.options & (VC | VC_FAR) and not best.options & DG:
            # CONREQ to a local (VC) destination: handled by our L4 (downlink)
            if self._source_reachable(origin):
                self.e.l4.rx_frame(peer, origin, dest, payload)
            return
        if ttl == 0 or origin == self.myid or best is peer:
            self.e.stat('l3_dropped')
            return
        if self.e.transit_blocked(peer, best, origin, dest):
            self.e.stat('l3_transit_blocked')
            return
        if self._send_i(best, codec.set_ttl(payload, ttl)):
            best.stats['tx_l3'] += 1
            self.e.stat('l3_forwarded')
            self.e.l3heard.tx(dest, max(0, len(payload) - 15))

    # ------------------------------------------------------------------
    # TX for L4 (l3tx)
    def send_l4(self, dest: str, transport: bytes, port_ok=None) -> bool:
        """port_ok (PoPT): circuit of a user whose uplink port allows only some ports (Telnet):
        every frame takes the best way over an allowed port, never another one."""
        node, best, _quality = self.db.iscall(dest, DG, port_ok)
        if node is None or best is None:
            return False
        frame = codec.build_l3(self.myid, node.call, self.e.params['lifetime'], transport)
        if self._send_i(best, frame):
            best.stats['tx_l3'] += 1
            self.e.l3heard.tx(node.call, len(frame))     # tx_bytes of the destination (TNN L3MHEARD)
            self.last_l4_peer = best        # L4 retry grace (PRIO 64 A2): neighbour of this frame
            return True
        return False

    # ------------------------------------------------------------------
    def _source_reachable(self, origin: str) -> bool:
        """Like TNN: an L3 frame for our L4 goes there only if its source node has a datagram route; else
        it is dropped ('unreachable source node'). Without the check our L4 accepted a CONREQ, built a session
        and answered into the void (no route back), the caller hung (Plan-Protokoll, R42)."""
        _node, best, _quality = self.db.iscall(origin, DG)
        if best is not None:
            return True
        self.e.stat('l3_unreachable_source')
        # one fixed key: forged origins must not fill the shared throttle table (review DEV-Cleanup)
        log_throttled(logger, logging.DEBUG, ('netrom_unreachable_source',),
                      f'NetRom L3: frame from {origin} to our L4 dropped: unreachable source node (no route back)')
        return False

    def _share_broadcast(self, peer):
        """NETROM-107: the neighbour sends broadcasts itself (counts for the AXIP address check)"""
        note = getattr(self.e, 'share_broadcast', None)
        if note is not None:
            note(peer)

    # L3RTT
    def l3rtt_service(self):
        """Called once per second (l3rtt_service)."""
        for peer in self.db.peers:
            if not is_netrom_class(peer.typ) or not peer.enabled or peer.internal:
                continue
            if not peer.is_up:
                continue
            if THENETMOD and peer.on_demand:
                continue        # TNN: THENET without permanent connect gets no L3RTT
            if peer.rttstart:
                tic = self.e.tic10()
                self._watch_l2(peer, tic)
                age = tic - peer.rttstart
                if age >= L3_RTT_TIMEOUT * 100 and self._no_l3rtt_partner(peer, tic):
                    continue
                if age >= L3_RTT_TIMEOUT * 100:
                    alive = self._l2_alive(peer, tic)
                    if alive and age < L3_RTT_DEFER_MAX * 100:
                        if not getattr(peer, 'rtt_deferred', False):
                            peer.rtt_deferred = True
                            self.e.stat('l3rtt_reset_deferred')
                            logger.info(f'NetRom L3: {peer.call} L3RTT echo overdue ({age // 100} s), '
                                        f'link reset deferred: L2 still makes progress')
                        continue
                    if alive and self._no_l3rtt_partner(peer, tic, l2_alive=True):
                        continue        # PRP-145: never echoed, L2 lived up to DEFER_MAX: N- instead of a reset
                    if alive:
                        self.e.stat('l3rtt_defer_max_reset')
                        logger.warning(f'NetRom L3: {peer.call} no L3RTT echo for {age // 100} s although L2 makes '
                                       f'progress (L3 of the neighbour gone?), link reset')
                    elif getattr(peer, 'rtt_deferred', False):
                        # PRP-145: the reset after a logged deferral has a line of its own (log and DISC agree)
                        self.e.stat('l3rtt_deferred_reset')
                        logger.info(f'NetRom L3: {peer.call} L3RTT echo overdue ({age // 100} s), deferral ends: '
                                    f'no L2 progress for {L3_RTT_TIMEOUT} s, link reset')
                    peer.last_error = 'L3RTT timeout'
                    peer.stats['timeouts'] += 1
                    self.db.log_change('rtt', f'{peer.call}: L3RTT timeout -> link reset')
                    link_axip = getattr(peer.conn, 'axip_add', None)        # NETROM-107: address of this link
                    if peer.conn is not None:
                        mark_disco(peer.conn, 'L3RTT timeout')     # NETROM-105: the reason of the down line
                    self.e.links.disconnect(peer)
                    share = getattr(self.e, 'axip_share', None)
                    if share is not None:
                        share.anomaly(peer.call, peer.port_id, 'l3rtt_timeout', axip=link_axip)
                    # NETROM-106: one reset per timeout. The link ends in the core thread a moment later; before,
                    # the next second saw the same old measurement and logged and asked again (twice in 1 s)
                    peer.rttstart = 0
                    peer.rtt_time = L3_RTT_TIME
                continue
            if peer.rtt_time <= 0:
                self._rtt_due(peer)
            else:
                peer.rtt_time -= 1

    def _no_l3rtt_partner(self, peer, tic: int, l2_alive: bool = False) -> bool:
        """ PRP-143 (interop LinBPQ without INP3, link type N+): the neighbour never sent one of our L3RTT frames
        back on this link, but it sends classic NODES UI broadcasts (within OBC_BRO) - a NET/ROM node without
        L3RTT, no TNN. Its type was still unknown (N): neither a broadcast (L4NOBAKE) nor an answer to the
        measurement, so the link was reset every L3_RTT_TIMEOUT s and the neighbour never learnt us. Now it works
        as N- for this run (UI NODES both ways, quality from the L2 times, no L3RTT); the config keeps N+.
        A TNN neighbour echoes the first measurement and never comes here (its mini beacon alone does not do it).
        l2_alive (PRP-145): no NODES of the neighbour needed - its L2 lived (poll answers) until L3_RTT_DEFER_MAX
        without an echo on this link (LinBPQ with a NODES interval of 60 min). A later L3RTT echo makes it N+ again.
        True: switched, no reset """
        if peer.soll_typ != TNN or peer.typ != NETROM or peer.rtt_echoes:
            return False
        heard = getattr(peer, 'ui_nodes_t', 0)
        nodes = bool(heard) and tic - heard <= OBC_BRO * 60 * 100
        if not nodes and not l2_alive:
            return False
        self.db.set_peer_typ(peer, THENET)
        peer.rttstart = 0
        peer.rtt_time = 0                   # _rtt_due: the N- quality from L2 at once
        peer.rtt_deferred = False
        peer.obscnt = OBC_BRO
        why = 'classic NODES broadcasts' if nodes else f'its L2 lived for {L3_RTT_DEFER_MAX} s'
        self.e.stat('l3rtt_no_partner_nminus' if nodes else 'l3rtt_no_partner_l2_nminus')
        self.db.log_change('type', f'{peer.call}: no L3RTT echo, '
                                   f'{"classic NODES" if nodes else "L2 alive"}: N+ -> N- (this run)')
        log_throttled(logger, logging.WARNING, ('netrom_no_l3rtt', peer.call, peer.port_id),
                      f'NET/ROM: neighbour {peer.call} (port {peer.port_id}) is configured N+ but sends no L3RTT '
                      f'echo and {why}: works as N- now (no link reset; the config keeps N+ - '
                      f'set N- there, or INP3 on the neighbour)')
        return True

    @staticmethod
    def _l2_mark(peer):
        """(link, V(R), V(A)) of the link in the data state, None if not readable (l2_queue.l2_seq_mark)."""
        return l2_seq_mark(peer)

    def _watch_l2(self, peer, tic: int):
        """NR-F4: once per second while a measurement runs: note when the link's L2 last made progress
        (an I frame of ours acknowledged or one of the neighbour's taken in sequence) or, with nothing of ours
        unacknowledged, a frame of the neighbour arrived at all (answers to our polls, PRP-145 / K7)."""
        mark = self._l2_mark(peer)
        old = getattr(peer, 'rtt_l2_mark', None)
        peer.rtt_l2_mark = mark
        if mark is not None:
            # PRP-145: a neighbour shows its live L2 on a quiet link only by its answers to our polls: every frame
            # of it counts (rx_frame_count). Before, the progress of the link set-up was ~179 s old at the timeout:
            # 'deferred', reset 1 s later. K7 (KOORDINATION): also after its first echo - an Xnet that answered our
            # poll at once was reset 1 s later; a reset for a missing echo only when its L2 stands still.
            # Only on a link with nothing of ours unacknowledged: answers without a new N(R) while our I frames
            # wait are an L2 standstill (NR-F4), not life
            rx = int(getattr(mark[0], 'rx_frame_count', 0) or 0)
            old_rx = getattr(peer, 'rtt_l2_rx', None)
            peer.rtt_l2_rx = (mark[0], rx)
            if old_rx is not None and old_rx[0] is mark[0] and old_rx[1] != rx \
                    and not getattr(mark[0], 'tx_buf_unACK', None):
                peer.rtt_l2_progress = tic
        if mark is None or old is None:
            return
        if mark[0] is not old[0]:
            return      # another L2 connection: new base, no progress
        if mark[1:] == old[1:]:
            return
        # an L2 reset of the running link (SABM/UA, both back to 0) ends the measurement through the engine's
        # link reset (rttstart 0, new base); (0, 0) itself is no sign of it: V(A) wraps to 0 every 8 frames
        peer.rtt_l2_progress = tic

    @staticmethod
    def _l2_alive(peer, tic: int) -> bool:
        """NR-F4: L2 made progress within the last L3_RTT_TIMEOUT s."""
        last = getattr(peer, 'rtt_l2_progress', 0)
        return bool(last) and tic - last < L3_RTT_TIMEOUT * 100

    def rtt_now(self, peer):
        """U-6a: link to a neighbour we called is up: measure at once instead of on the next second, so the
        first L3 frame follows the UA directly (the neighbour holds its C-Text until it sees one)."""
        if not is_netrom_class(peer.typ) or not peer.enabled or peer.internal or not peer.is_up:
            return
        if THENETMOD and peer.on_demand:
            return
        if peer.rttstart or peer.rtt_time > 0:
            return
        self._rtt_due(peer)

    def fixed_quality_up(self, peer):
        """TB-NR-1: the sysop's fixed quality (ROUTES <call> QUAL=) of a N- link holds from the link up, with
        the route to the neighbour itself - no broadcast and no measurement needed. A neighbour that sends
        neither (Linux kernel NET/ROM without netromd; a link on demand, the default, is never measured)
        stayed at q 0 and so unreachable (field test R77)."""
        if peer.typ != THENET or not getattr(peer, 'cfg_quality', 0):
            return
        if peer.quality < 1:
            peer.quality = peer.cfg_quality
        if self.db.add_route(peer, peer.call, 1) is not None:
            self.db.update_lt(peer, peer.call, 1)

    def _rtt_due(self, peer):
        if peer.typ == THENET:
            self.fixed_quality_up(peer)
            srtt = self.e.links.l2_srtt10(peer)
            self.db.update_peer_quality(peer, srtt * 4, DONT_CHANGE_QUAL)
            if self.db.add_route(peer, peer.call, 1) is not None:
                self.db.update_lt(peer, peer.call, 1)
            self._metric(peer, srtt * 4)
            peer.rtt_time = L3_RTT_TIME
        elif not (L4NOBAKE and peer.soll_typ == NETROM):
            # L4NOBAKE: a 'N' neighbour is only measured once its type is fixed
            self.send_l3srtt_frame(peer)

    def send_l3srtt_frame(self, peer):
        if peer.typ > NETROM:
            return
        tic = self.e.tic10()
        peer.rttstart = tic
        peer.rtt_l2_mark = self._l2_mark(peer)
        peer.rtt_l2_progress = 0
        peer.rtt_deferred = False
        frame = codec.encode_l3rtt(
            origin=self.myid, tic10=tic, srtt=peer.quality, rtt=peer.my_quality,      # neighbour / own quality
            ident=self.e.peer_ident(peer), alias=self.e.alias, version=self.e.version_str,
            inp=(peer.soll_typ == INP), maxtime=self.e.params.get('l3_max_time', 0),
        )
        if self._send_i(peer, frame):
            peer.stats['tx_rtt'] += 1

    def _metric(self, peer, rtt10: int):
        """METRIC beacon of this measurement (status_beacon; ports in beacon.metric_ports, default none)."""
        beacon = getattr(self.e, 'status_beacon', None)
        if beacon is not None:
            beacon.metric(peer, rtt10)

    def _echo_in_time(self, peer, age: int) -> bool:
        """TNN takes our echo only if it is younger than 100 s, else the link is reset at 180 s. PoPT (NR-F4)
        takes an older one up to L3_RTT_DEFER_MAX: it belongs to the measurement still open (rttstart), so
        the link was not reset, and its own arrival shows that L2 carries frames (it waited behind user data).
        Else such a measurement could only end with the reset that the deferral holds back."""
        if age < L3_RTT_ECHO_MAX:
            return True
        if age >= L3_RTT_DEFER_MAX * 100:
            return False
        self.e.stat('l3rtt_late_echo')
        logger.info(f'NetRom L3: {peer.call} late L3RTT echo taken ({age // 100} s)')
        return True

    def rx_l3rtt_frame(self, peer, origin: str, ttl: int, payload: bytes):
        if payload[19] & codec.OP_MASK != codec.OP_INFO:
            return
        info = payload[20:]
        if info.startswith(b'BROAD'):
            if origin == peer.call and peer.typ == TNN:
                self._share_broadcast(peer)
                self.rx_broadcast(peer, info[5:])
                peer.stats['rx_nodes'] += 1
            return
        if not info.startswith(b'L3RTT:'):
            return
        rtt = codec.parse_l3rtt_text(info)
        _stab_count(self.e, 'rx_l3rtt', peer, rtt)  # PRIO 96 P1: counts only
        peer.stats['rx_rtt'] += 1
        if origin == self.myid:     # our own frame came back
            tic = self.e.tic10()
            # K7 (interop Xnet): tic >= - Xnet echoes within 2 ms; an echo handled in the 10 ms tick of its own
            # send was dropped (tic >), the measurement stayed open and the link was reset 180 s later
            if (rtt['ident'] == self.e.peer_ident(peer) and tic >= rtt['tic10']
                    and peer.rttstart == rtt['tic10'] and self._echo_in_time(peer, tic - rtt['tic10'])):
                measured = tic - rtt['tic10'] + 2
                peer.last_rtt = measured
                peer.rtt_echoes = getattr(peer, 'rtt_echoes', 0) + 1      # PRP-143: an L3RTT partner
                self.e.history.rtt(peer.call, measured)
                self.db.update_peer_quality(peer, measured // 2, DONT_CHANGE_QUAL)
                if self.db.add_route(peer, peer.call, 1) is not None:
                    self.db.update_lt(peer, peer.call, 1)
                self._metric(peer, measured)
                peer.rttstart = 0
                if getattr(peer, 'rtt_fast', 0) > 0:     # new link: measure in quickly (PoPT)
                    peer.rtt_fast -= 1
                    peer.rtt_time = L3_RTT_FAST_TIME
                else:
                    peer.rtt_time = L3_RTT_TIME
                if rtt['srtt'] == 0 and rtt['rtt'] == 0:
                    self.send_l3srtt_frame(peer)
            return
        # foreign frame of the neighbour: reflect unchanged, then evaluate
        if ttl < 1:
            return
        self._send_i(peer, codec.set_ttl(payload, ttl))
        if rtt['version'].upper().startswith('LEVEL3_V2.1'):
            if peer.typ == NETROM or (peer.typ == THENET and peer.soll_typ == TNN):
                self.db.set_peer_typ(peer, TNN)     # PRP-143: a N+ link back from N- once it measures
            peer.version = rtt['soft']
            alias = rtt['alias']
        else:
            alias = peer.alias
        if rtt['inp'] and ((peer.typ != INP and peer.soll_typ == INP)
                           or (L4NOBAKE and peer.soll_typ == NETROM)):
            self.db.set_peer_typ(peer, INP)
            if L4NOBAKE:
                peer.soll_typ = INP     # type fixed now (runtime only, the config keeps 'N')
            self.send_inp_nodebeacon(peer)
        if rtt['inp']:
            inp_hint(peer, '$N in L3RTT')
        if peer.typ == INP:
            maxtime = int(rtt['maxtime'] or 0)
            # out of range ($M <= 0 or beyond HORIZON, e.g. a broken build): no limit, as without $M.
            # A negative limit would keep every new destination from this neighbour's reports.
            peer.maxtime = maxtime if 0 < maxtime <= HORIZON else 0
        if rtt['srtt'] >= 5:
            self.db.update_peer_quality(peer, DONT_CHANGE_QUAL, rtt['srtt'])
            self.e.history.his_quality(peer.call, peer.his_quality)
        if self.db.add_route(peer, peer.call, 1) is not None:
            self.db.update_lt(peer, peer.call, 1)
            node = self.db.nodes.get(peer.call)
            if node is not None and alias and self.db.update_alias(node, alias):
                self.propagate_node_update(node.call)

    # ------------------------------------------------------------------
    # NODES receive
    def rx_ui_broadcast(self, peer, payload: bytes):
        """UI NODES broadcast from a configured peer (rx_ui_broadcast)."""
        if self.e.params['min_quality'] == 0:
            return
        if len(payload) < 7 or payload[0] != codec.NODES_SIGNATURE:
            return
        alias = codec.decode_alias(payload[1:7])
        peer.stats['rx_nodes'] += 1
        peer.ui_nodes_t = self.e.tic10()       # PRP-143: a classic NODES speaker (_no_l3rtt_partner)
        reach = getattr(self.e, 'reach', None)
        if reach is not None:
            reach.proofs.seen(peer.call, peer.port_id)     # P181: heard (no proof of the other direction yet)
        if alias.startswith('#'):
            return
        if self.db.add_route(peer, peer.call, 1) is not None:
            self.db.update_lt(peer, peer.call, 1)
            node = self.db.nodes.get(peer.call)
            if node is not None and self.db.update_alias(node, alias):
                self.propagate_node_update(node.call)
            self.rx_broadcast(peer, payload[7:])
            if THENETMOD:
                if peer.soll_typ in (NETROM, THENET) and peer.typ != THENET:
                    self.db.set_peer_typ(peer, THENET)
                if peer.typ == THENET:
                    if not peer.obscnt:
                        # answer at once so that the link becomes usable (bcast to CALL)
                        self.e.send_nodes_ui(peer, codec.encode_nodes_header(self.e.alias),
                                             to_peer=not getattr(peer, 'bcast_nodes', False))   # K1 switch
                    peer.obscnt = OBC_BRO
            if peer.typ == THENET and peer.quality < 1:
                # ROUTES <call> QUAL= of the config, else Min-Quality (TNN worqua)
                peer.quality = getattr(peer, 'cfg_quality', 0) or self.e.params['min_quality']

    def rx_broadcast(self, peer, data: bytes):
        """NODES entries (UI or TNN BROAD), rx_broadcast()"""
        if peer.typ == INP:
            return
        worqua = self.e.params['min_quality']
        for entry in codec.decode_nodes_entries(data):
            dest, alias = entry['dest_call'], entry['dest_id']
            quality = int(entry['qual'])
            if alias.startswith('#') and (alias[1:5].lower() == 'temp' or alias[1:4].lower() == 'tmp'):
                alias = ''
            if entry['best_neighbor_call'] == self.myid and quality and dest != self.myid:
                _count_echo(self.e, peer, dest)     # B14: reported back, its best way runs over us
            if entry['best_neighbor_call'] == self.myid or quality == LEARNQUAL or alias.startswith('#'):
                quality = 0
            if dest == self.myid or self.e.is_own_call(dest):
                if _names_us(self.e, entry['best_neighbor_call']):
                    _reach_named(self.e, peer)       # P181: it heard us (any quality: split horizon may say 0)
                continue
            if peer.typ in (NETROM, THENET):
                if quality < worqua:
                    quality = 0
            elif peer.typ == TNN:
                if quality < 2:
                    quality = 0
            if not _stab_rx(self.e, peer, dest, qual2rtt(quality)):
                continue                            # PRIO 96 P8: beyond new_dest_max new ones this hour
            node = self.db.add_route(peer, dest, qual2rtt(quality))
            if node is None:
                continue
            self.db.update_lt(peer, dest, DEFAULT_LT)
            if node.alias:
                _q, best = self.db.find_best(node.call, DG)
                if best is not None and best is not peer:
                    continue
            if self.db.update_alias(node, alias):
                self.propagate_node_update(node.call)

    def rx_inp_broadcast(self, peer, payload: bytes):
        """INP RIF (rx_inp_broadcast)"""
        peer.stats['rx_nodes'] += 1
        inp_hint(peer, 'RIF')
        max_lt = self.e.params['l3_max_lt']
        for item in codec.decode_RIF(payload):
            rip = item['rif_data']
            dest = rip.get('call', 'INVALID')
            if dest == 'INVALID' or not codec.is_valid_call(dest):
                continue
            valid = 'error' not in rip
            _stab_count(self.e, 'rx_rip', peer, dest, int(rip['hop_count']), int(rip['transport_time']), max_lt)
            hop = int(rip['hop_count'])
            hop = DEFAULT_LT if hop == 0 else hop + 1
            ttime = int(rip['transport_time'])
            alias = rip.get('alias', '')
            if alias.startswith('#'):
                if alias[1:5].lower() == 'temp' or alias[1:4].lower() == 'tmp':
                    alias = ''
                else:
                    valid = False
            if dest == self.myid or self.e.is_own_call(dest):
                continue
            node = self.db.find_node(dest)
            if node is not None:
                _q, best = self.db.find_best(node.call, VC)
                if best is not None:
                    continue    # our own local (VC) destination
            if hop > max_lt:
                ttime = 0
                valid = False
            if dest == peer.call:
                ttime = 1
                hop = 1
            if not _stab_rx(self.e, peer, dest, ttime):
                continue                            # PRIO 96 P8
            node = self.db.add_route(peer, dest, ttime)
            if node is None:
                continue
            self.db.update_lt(peer, node.call, 0 if ttime in (0, HORIZON) else hop)
            if node.alias or node.ip:
                quality, best = self.db.find_best(node.call, DG)
                if quality and best is not peer:
                    valid = False
            if valid:
                changed = False
                if alias and self.db.update_alias(node, alias):
                    changed = True
                ip = rip.get('ip', '')
                options = bytes(rip.get('options') or b'')
                if alias or ip or options:
                    # update_options(): options were reported -> IP and unknown options are
                    # set anew; what is no longer reported is removed (alias: unchanged here)
                    if self.e.ip.node_ip(node.call, ip):
                        changed = True
                    ip = ip if node.call in self.e.ip.inp.known else ''
                    if ip != node.ip:
                        node.ip = ip
                        changed = True
                    if options != node.options:
                        node.options = options
                        changed = True
                if changed:
                    self.propagate_node_update(node.call)

    # ------------------------------------------------------------------
    # NODES send
    def brosrv10(self, peer):
        """Every 10 s per peer (brosrv10)."""
        if peer.typ > NETROM or not peer.is_up or peer.internal:
            return
        if self.congested(peer, 20):
            return
        if peer.typ == INP and (not peer.my_quality or not peer.his_quality):
            return
        if peer.soll_typ == INP and peer.typ != INP and peer.rttstart:
            return
        if THENETMOD and peer.typ == THENET:
            return      # broadcast_bake() (minute service) does the N- broadcasts
        if L4NOBAKE and peer.typ == NETROM:
            return      # no beacon of any kind while the routing type is unknown
        if peer.typ != THENET:
            self.inform_peer(peer, CHANGES)
        if peer.typ != INP:
            broint = self.e.params['infocast'] if peer.typ == TNN else self.e.params['broadcast']
            factor = getattr(self.e, 'dx_factor', None)
            if factor is not None:
                broint *= factor(peer)          # DX mode: full report rarer (N+ only), CHANGES unchanged
            peer.brotim += 1
            if peer.brotim >= broint:
                peer.brotim = 0
                self.inform_peer(peer, ALL)
        else:
            peer.brotim += 1
            if peer.brotim >= 360:      # once an hour per INP link: report everything again
                peer.brotim = 0
                self.brosrv360(peer)

    def brosrv360(self, peer):
        """Hourly full INP update."""
        for entry in peer.routes.values():
            if entry.quality == 0 and entry.reported_quality != 0:
                continue
            entry.reported_quality = 0

    def inform_peer(self, peer, kind: int):
        old_netrom = peer.typ in (NETROM, THENET)
        builder = _BroadcastBuilder(self, peer)
        for node in list(self.db.nodes.values()):
            if node.call == peer.call:
                continue
            quality, best = self.db.find_best(node.call, HOST_MASK)
            if best is None:
                quality = 0
            elif best.call == peer.call:
                quality = 0         # split horizon / poison reverse
            elif quality and not self.e.bridge.allow(best.typ, peer.typ):
                quality = 0         # routing bridge: not exported to this protocol class
            entry = peer.route(node.call)
            reported = entry.reported_quality
            if peer.export_blocked(best, node.call):
                # PoPT export filter: withdraw once if it was reported, else never send
                if not reported:
                    continue
                quality = 0
            elif node.hidden or (best is not None and best.hidden and best.call == node.call):
                if not reported:
                    continue
                quality = 0
            lt = best.routes[node.call].lt if best is not None else 0
            if kind == ALL:
                if not old_netrom and not reported:
                    continue
                if best is not None:
                    timeout = best.routes[node.call].timeout
                    if timeout and timeout < 21 // 3:
                        continue
                builder.add(node, best, quality, reported, lt)
                entry.reported_quality = quality
            else:
                maxtime = peer.maxtime if peer.maxtime and peer.maxtime <= HORIZON else HORIZON
                if not reported and quality > maxtime // 2:
                    continue
                if reported != DIRTY:
                    if quality == reported:
                        continue
                    if quality and reported:
                        if quality < reported:
                            diff = reported - quality
                            if diff < reported // 2 or diff < 10 or diff < peer.quality // 2:
                                continue
                            if self.congested(peer, 7):
                                continue
                        else:
                            quality += quality // 8 + peer.quality // 2
                            if quality > maxtime:
                                quality = 0
                builder.add(node, best, quality, reported, lt)
                entry.reported_quality = quality
                if entry.reported_quality == 0 and entry.quality == 0:
                    entry.lt = 0
        builder.flush()

    def send_inp_nodebeacon(self, peer):
        if peer.typ != INP:
            return
        rif = codec.encode_RIF([dict(call=self.myid, hop_count=1, transport_time=1, alias=self.e.alias,
                                     ip=self.e.ip.inp_option_for(peer))])
        self._send_i(peer, rif)

    def send_mini_beacon(self, peer):
        """L3 mini NODES beacon before link setup (l3rtt_service, soll_typ != INP)."""
        if peer.soll_typ == INP:
            return
        if THENETMOD and peer.typ != TNN:
            return      # TNN (THENETMOD): mini beacon only for the TNN type
        self.e.send_nodes_ui(peer, codec.encode_nodes_header(self.e.alias))

    # ------------------------------------------------------------------
    # THENETMOD: N- broadcasts and lifetime (minute service)
    def broadcast_bake(self):
        """BroadCastBake(): every 'broadcast' minutes per port. AXIP ports: one bake per
        N- neighbour to its call (bcastAXIP, nodes only while obscnt runs); other ports:
        one bake per port to the call of the first N- neighbour on it."""
        interval = max(1, int(self.e.params['broadcast']))
        ports = {}
        for peer in self.db.peers:
            if peer.typ == THENET and peer.enabled and not peer.internal:
                ports.setdefault(peer.port_id, []).append(peer)
        for port_id in set(self._bake_timer) | set(ports):
            self._bake_timer[port_id] = self._bake_timer.get(port_id, 0) + 1
            if self._bake_timer[port_id] < interval:
                continue
            self._bake_timer[port_id] = 0
            peers = ports.get(port_id, [])
            if not peers:
                continue
            if self.e.links.is_axip_port(port_id):
                for peer in peers:
                    self._send_bake(peer, with_nodes=bool(peer.obscnt))
            else:
                # K1: one bake per port - to 'NODES' once a N- neighbour on it has the switch (it reaches all)
                to_nodes = [p for p in peers if getattr(p, 'bcast_nodes', False)]
                self._send_bake((to_nodes or peers)[0], with_nodes=True, to_nodes=bool(to_nodes))

    def _send_bake(self, peer, with_nodes: bool, to_nodes=None):
        """ to_nodes (K1): to 'NODES' instead of the neighbour's call; None: the neighbour's switch """
        if to_nodes is None:
            to_nodes = bool(getattr(peer, 'bcast_nodes', False))
        frames, buf = [], bytearray(codec.encode_nodes_header(self.e.alias))
        if with_nodes:
            for node, best, quality in self._bake_entries():
                if peer.export_blocked(best, node.call):
                    continue        # PoPT export filter
                qual = rtt2qual(quality)
                if qual <= self.e.params['min_quality']:
                    continue    # bad routes are suppressed, NET/ROM knows no withdrawal
                if len(buf) + 21 > 256:
                    frames.append(bytes(buf))
                    buf = bytearray(codec.encode_nodes_header(self.e.alias))
                buf += codec.encode_nodes_entry(node.call, node.alias, best.call, qual)
        frames.append(bytes(buf))
        for frame in frames:
            self.e.send_nodes_ui(peer, frame, to_peer=not to_nodes)

    def _bake_entries(self):
        """AddLocal() + AddNodes(): local stations and destinations whose best route
        runs over a N- neighbour (route lifetime >= 1/3). Hidden ('#') never."""
        result = []
        for node in list(self.db.nodes.values()):
            if node.alias.startswith('#') or node.hidden:
                continue
            quality, best = self.db.find_best(node.call, HOST_MASK)
            if best is None or not quality:
                continue
            if best.typ in LOCAL_TYPES and best.call == node.call:
                result.append((node, best, quality))
            elif best.typ == THENET:
                entry = best.routes.get(node.call)
                if entry is not None and entry.timeout >= OBC_INI // 3:
                    result.append((node, best, quality))
        return result

    def obs_tick(self):
        """OBSinitTimer() per minute: a N- neighbour without UI broadcast for obcbro
        minutes loses all routes (its quality stays: THENETMOD update_peer_quality()).
        TB-NR-1 (PoPT): a N- neighbour with a fixed quality (ROUTES <call> QUAL=) keeps the route to
        itself, renewed every minute - only what it reported ages out. TNN drops that one too, so a neighbour that never
        broadcasts (Linux kernel NET/ROM without netromd) lost its route every minute while the link stood."""
        for peer in self.db.peers:
            if peer.typ != THENET:
                continue
            keep = (peer.call,) if getattr(peer, 'cfg_quality', 0) else ()
            if peer.obscnt == 0:
                if peer.my_quality or any(call not in keep for call in peer.routes):
                    self.db.update_peer_quality(peer, 0, DONT_CHANGE_QUAL)
                    self.db.clear_peer(peer, keep=keep)
            else:
                peer.obscnt -= 1
            if keep and peer.call in peer.routes:
                # TW-R77-1: renewed every minute, without a time limit - a link on demand (constatus 1, the
                # default) gets no L3 measurement, and its route ran out with ROUTE_TIMEOUT (in the same
                # minute as obscnt, both 60)
                if self.db.add_route(peer, peer.call, 1) is not None:
                    self.db.update_lt(peer, peer.call, 1)


def _stab(engine):
    from core.routing.stability import of_engine
    return of_engine(engine)


def _stab_count(engine, name: str, *args):
    """ a stage A counter; it never acts and never raises (principle 4) """
    try:
        getattr(_stab(engine), name)(*args)
    except Exception:           # noqa: BLE001  stability: counting never acts, send checks fail closed
        pass


def _stab_rx(engine, peer, dest: str, quality: int) -> bool:
    from core.routing.stability import rx_report
    return rx_report(engine, peer, dest, quality)


class _BroadcastBuilder:
    """Collects entries for one peer and sends full frames (addbro/brosnd)."""

    def __init__(self, l3: NetRomL3, peer):
        self.l3 = l3
        self.peer = peer
        self.buf = bytearray()
        self.count = 0

    def _out_ok(self, proto, node, value, hops=0) -> bool:
        """ PRIO 96 §4.1: the entry just before it is encoded; refused entries are counted and logged there """
        stab = _stab(self.l3.e)
        alias = getattr(node, 'alias', None)
        try:
            return stab.out_ok(self.peer, proto, getattr(node, 'call', None), alias, value, hops,
                               self.l3.e.params.get('l3_max_lt', 30))
        except Exception:           # noqa: BLE001  fail closed: never sent unchecked
            return False

    def add(self, node, via, quality: int, reported: int, lt: int):
        typ = self.peer.typ
        if typ in (NETROM, THENET):
            qual = rtt2qual(quality)
            if qual <= self.l3.e.params['min_quality']:
                return
            if not self._out_ok('nodes', node, qual):
                return
            if not self.buf:
                self.buf = bytearray(codec.encode_nodes_header(self.l3.e.alias))
            elif len(self.buf) + 21 > 256:
                self.flush()
                self.buf = bytearray(codec.encode_nodes_header(self.l3.e.alias))
            neighbour = via.call if (quality and via is not None) else self.l3.myid
            self.buf += codec.encode_nodes_entry(node.call, node.alias, neighbour, qual)
        elif typ == TNN:
            if not self._out_ok('nodes', node, rtt2qual(quality)):
                return
            if not self.buf:
                self.buf = bytearray(codec.encode_broad_header(self.l3.myid))
            elif len(self.buf) + 21 > 256:
                self.flush()
                self.buf = bytearray(codec.encode_broad_header(self.l3.myid))
            neighbour = via.call if (quality and via is not None) else self.l3.myid
            self.buf += codec.encode_nodes_entry(node.call, node.alias, neighbour, rtt2qual(quality))
        elif typ == INP:
            ttime = quality if quality else HORIZON
            if not self._out_ok('inp', node, ttime, lt):
                return
            with_options = (quality and reported == 0) or reported == DIRTY
            rip = codec.encode_RIP(
                node.call, max(0, min(255, int(lt))), ttime,
                alias=node.alias if with_options and not node.alias.startswith('#') else '',
                ip=node.ip if with_options and not self.l3.e.ip.ip_filtered(self.peer) else '',
                options=node.options if with_options else b'')
            if self.buf and len(self.buf) + len(rip) > 256:
                self.flush()
            if not self.buf:
                self.buf = bytearray([codec.NODES_SIGNATURE])
            self.buf += rip
        else:
            return
        self.count += 1
        if via is not None and quality:
            self.l3.e.bridge.count(via.typ, typ)

    def flush(self):
        if not self.buf:
            return
        data, self.buf = bytes(self.buf), bytearray()
        peer = self.peer
        if peer.typ in (NETROM, THENET):
            self.l3.e.send_nodes_ui(peer, data)
        else:
            self.l3.e.l3._send_i(peer, data)
        peer.stats['tx_nodes'] += 1
        DLOG.debug('broadcast to %s (%s) %d bytes', peer.call, peer.type_code, len(data))
