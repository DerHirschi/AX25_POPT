# Contains parts adapted from TheNetNode-CB (licence ALAS, NORD><LINK); see THIRD_PARTY.md.
"""
L+ (LOCAL_M): local station without NET/ROM whose reachability is measured.

TNN behaviour (TNN manual (L)INKS type L+, (P)ARMS 10 TestSSID; own captures):
  every MESSTIME (180 s) a test connect with our call and SSID 'TestSSID' (PARM 10);
  UA / link reset -> RTT, disconnect; DM also counts as reachable;
  no answer (N2) -> quality 0

Threads: tick() and event() run in the routing worker thread, the connect itself in
the core thread (LinkManager request queue), the L2 callbacks come from port threads
and are posted into the worker queue.
"""
import time

from cfg.logger_config import logger
from core.routing.constants import LOCAL_M, MESSTIME, DONT_CHANGE_QUAL

MEASURE_GIVEUP = 300        # s: a test connect without any result is dropped


class _TestLink:
    """L3 link handler of one test connection: forwards L2 state changes to the engine."""

    def __init__(self, engine, peer):
        self._e = engine
        self._peer = peer

    def on_l3_link_up(self, conn):
        self._e.post('lplus', self._peer, conn, 'up')

    def on_l3_link_down(self, conn):
        reason = str(getattr(conn, 'l2_end_reason', '') or '')
        self._e.post('lplus', self._peer, conn, reason or 'down')

    def on_l3_frame(self, conn, pid, data):
        pass                    # a test link carries no data


class LocalMeasure:
    def __init__(self, engine):
        self.e = engine
        self._started = {}      # peer key -> time.time() of the running test

    @staticmethod
    def measured(peer) -> bool:
        return peer.soll_typ == LOCAL_M and not peer.internal

    # ---- worker thread ------------------------------------------------------
    def tick(self):
        """local_flex_srv(): every second."""
        now = time.time()
        for peer in self.e.db.peers:
            if not self.measured(peer) or not peer.enabled:
                continue
            if peer.rttstart:                           # test under way
                if now - self._started.get(peer.key, now) > MEASURE_GIVEUP:
                    logger.warning(f'Routing: L+ test {peer.call} without result, dropped')
                    self._finish(peer)
                continue
            if peer.meas_conn is not None:              # leftover test link
                self.e.links.request('disconnect_conn', peer.meas_conn)
                peer.meas_conn = None
                continue
            if peer.rtt_time > 0:
                peer.rtt_time -= 1
                continue
            peer.rttstart = self.e.tic10() or 1
            self._started[peer.key] = now
            self.e.links.request('measure', peer)

    def event(self, peer, conn, status: str):
        """local_status()"""
        if peer not in self.e.db.peers:
            return
        if status == 'setup_failed':
            self._finish(peer)
            return
        if conn is not None and peer.meas_conn is None and status == 'connecting':
            peer.meas_conn = conn
            return
        if status in ('up', 'busy'):
            if status == 'up':
                self.e.links.request('disconnect_conn', conn)
                if peer.meas_conn is conn:
                    # asked once: the L2 sends DISC (N2 tries) and ends the link itself. Kept here, the next tick
                    # took it for a leftover and asked again - the 2nd conn_disco is the hard one (state 1 at
                    # once, no DISC on the air), the station kept the link open until the next test SABM
                    peer.meas_conn = None
            if peer.rttstart:
                rtt = max(1, self.e.tic10() - peer.rttstart + 1)
                self.e.db.update_peer_quality(peer, rtt, DONT_CHANGE_QUAL)
                node = self.e.db.add_route(peer, peer.call, peer.quality)
                if node is not None:
                    self.e.db.update_lt(peer, peer.call, 1)
                    self.e.links.apply_local_alias(peer, node)
                peer.set_link_state('up')
                peer.last_rtt = rtt
                self.e.history.rtt(peer.call, rtt)
                peer.stats['tx_rtt'] += 1
            self._finish(peer)
        elif status == 'failed':
            if peer.rttstart:
                self.e.db.update_peer_quality(peer, 0, DONT_CHANGE_QUAL)
                self.e.db.add_route(peer, peer.call, 0)
                peer.set_link_state('down')
                peer.last_error = 'no answer'
            self._finish(peer)
        else:                                           # DISC / end of the test link
            if peer.meas_conn is conn:
                peer.meas_conn = None
            if peer.rttstart:
                self._finish(peer)

    def _finish(self, peer):
        peer.rttstart = 0
        peer.rtt_time = MESSTIME
        self._started.pop(peer.key, None)

    # ---- core thread ------------------------------------------------------------
    def connect(self, peer):
        """connbr() for LOCAL_M: our call with the test SSID."""
        node_call = self.e.node_call
        if not node_call:
            self.e.post('lplus', peer, None, 'setup_failed')
            return
        own_call = f"{node_call.split('-')[0]}-{int(self.e.params.get('test_ssid', 15))}"
        links = self.e.links
        axip = links.resolve_axip(peer) if links.is_axip_port(peer.port_id) else ('', 0)
        cm = self.e.popt.connection_manager
        conn, msg = cm.new_outgoing_connection(
            dest_call=peer.call, own_call=own_call, via_calls=list(peer.digis), port_id=peer.port_id,
            axip_add=axip, exclusive=True, is_service=True,
        )
        if not conn:
            peer.last_error = str(msg).strip()
            self.e.post('lplus', peer, None, 'setup_failed')
            return
        conn.set_l3_link(_TestLink(self.e, peer))
        self.e.post('lplus', peer, conn, 'connecting')
