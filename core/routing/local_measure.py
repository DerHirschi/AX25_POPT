# Contains parts adapted from TheNetNode-CB (licence ALAS, NORD><LINK); see THIRD_PARTY.md.
"""
L+ (LOCAL_M): local station without NET/ROM whose reachability is measured.
L- (LOCAL_P, PRIO 112): the same measurement, then a data probe (doc/protokolle/linkprobe_lmin.md 3.2).

TNN behaviour (TNN manual (L)INKS type L+, (P)ARMS 10 TestSSID; own captures):
  every MESSTIME (180 s) a test connect with our call and SSID 'TestSSID' (PARM 10);
  UA / link reset -> RTT, disconnect; DM also counts as reachable;
  no answer (N2) -> quality 0

L- after the UA: listen T_listen (IP 1 s, radio 3 s). Text (a C-text) -> result as L+, and if it holds a PoPT
ident with the flag 'L' at most one link request a day; silence -> probe line, its ACK gives RTT_DATA. No ACK in
T_ack, a wrong nonce or text instead of the ACK -> reachable, but the route value doubled (quality halved);
text instead of the ACK also marks the link 'foreign': it never gets a probe again until the config is applied.

Threads: tick() and event() run in the routing worker thread, the connect itself in
the core thread (LinkManager request queue), the L2 callbacks come from port threads
and are posted into the worker queue.
"""
import time


def _norm(call) -> str:
    call = str(call or '').upper()
    return call[:-2] if call.endswith('-0') else call

from cfg.logger_config import logger
from core import link_probe_proto as lp
from core.routing.config import IP_PORT_TYPES
from core.routing.constants import MEASURED_LOCAL, LOCAL_P, MESSTIME, DONT_CHANGE_QUAL, HORIZON

MEASURE_GIVEUP = 300        # s: a test connect without any result is dropped
LISTEN_IP_S = 1             # L-: listen after the UA on an IP port ...
LISTEN_RADIO_S = 3          # ... and on a radio port
ACK_MAX_S = 60              # L-: longest wait for the ACK
REQ_EVERY_S = 24 * 3600     # L-: at most one link request a day per link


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
        if pid == 0xF0 and data:        # L-: C-text or ACK of the peer; L+ never waits for any
            self._e.post('lplus', self._peer, conn, 'rx', bytes(data))


class LocalMeasure:
    def __init__(self, engine):
        self.e = engine
        self._started = {}      # peer key -> time.time() of the running test
        self._probe = {}        # L-: peer key -> state of the running probe (after the UA)
        self.now = time.time    # tests set a clock

    @staticmethod
    def measured(peer) -> bool:
        return peer.soll_typ in MEASURED_LOCAL and not peer.internal

    # ---- measuring only after reception (PRIO 112 addition, linkprobe_lmin.md 3.5) -----------------
    @staticmethod
    def counts(peer, conf: dict) -> bool:
        """ port thread: does this frame of the peer's base call open the next measurement? 'ui' only a UI frame;
            the path: over exactly the link's digis (all repeated), without digis heard directly """
        if peer.rx_gate == 'ui' and str(conf.get('ctl_type', '')) != 'UI':
            return False
        via = list(conf.get('via_calls_str_c_bit', []) or [])
        if peer.digis:
            path = [_norm(call) for call, _bit in via]
            return path == list(reversed(peer.digis)) and all(bit for _call, bit in via)
        return not any(bit for _call, bit in via)

    def _gate_index(self):
        index = {}
        for peer in self.e.db.peers:
            if peer.rx_gate and self.measured(peer) and peer.enabled:
                index.setdefault((peer.call.split('-')[0], peer.port_id), []).append(peer)
        self.e.rx_gate_index = {key: tuple(value) for key, value in index.items()}

    def _gate_wait(self, peer, now: float) -> bool:
        """ True: the link waits for a heard frame (no measurement now); after rx_timeout_min the quality is 0 """
        if not peer.rx_since:
            peer.rx_since = now
        if peer.heard_t > peer.rx_meas_t:
            return False
        if not peer.rx_lost and now - max(peer.heard_t, peer.rx_since) >= peer.rx_timeout_min * 60:
            peer.rx_lost = True
            self.e.db.update_peer_quality(peer, 0, DONT_CHANGE_QUAL)
            self.e.db.add_route(peer, peer.call, 0)
            peer.set_link_state('down')
            peer.last_error = 'nothing heard'
            logger.info(f'Routing: {peer.call} nothing heard for {peer.rx_timeout_min} min, quality 0')
        return True

    # ---- worker thread ------------------------------------------------------
    def tick(self):
        """local_flex_srv(): every second."""
        now = self.now()
        self._gate_index()
        for peer in self.e.db.peers:
            if not self.measured(peer) or not peer.enabled:
                continue
            if peer.key in self._probe:                 # L-: after the UA
                self._probe_tick(peer, now)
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
            if peer.rx_gate and self._gate_wait(peer, now):
                continue                                # 3.5: due, but nothing of the peer heard yet
            peer.rx_meas_t, peer.rx_lost = now, False
            peer.rttstart = self.e.tic10() or 1
            self._started[peer.key] = now
            self.e.links.request('measure', peer)

    def event(self, peer, conn, status: str, data: bytes = b''):
        """local_status()"""
        if peer not in self.e.db.peers:
            self._probe.pop(peer.key, None)
            return
        if peer.key in self._probe:
            self._probe_event(peer, conn, status, data)
            return
        if status == 'rx':
            return                                      # text on an L+ test link / after the probe ended
        if status == 'setup_failed':
            self._finish(peer)
            return
        if conn is not None and peer.meas_conn is None and status == 'connecting':
            peer.meas_conn = conn
            return
        if status in ('up', 'busy'):
            if status == 'up' and peer.soll_typ == LOCAL_P and conn is not None and peer.rttstart:
                self._probe[peer.key] = dict(conn=conn, rtt=max(1, self.e.tic10() - peer.rttstart + 1),
                                             t=self.now(), stage='listen', buf=b'', nonce='', t_probe=0.0,
                                             tic_probe=0)
                return                                  # listen first (_probe_tick / _probe_event)
            if status == 'up':
                self._disconnect(peer, conn)
            if peer.rttstart:
                self._reachable(peer, max(1, self.e.tic10() - peer.rttstart + 1))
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
        self._probe.pop(peer.key, None)

    def _disconnect(self, peer, conn):
        self.e.links.request('disconnect_conn', conn)
        if peer.meas_conn is conn:
            # asked once: the L2 sends DISC (N2 tries) and ends the link itself. Kept here, the next tick
            # took it for a leftover and asked again - the 2nd conn_disco is the hard one (state 1 at
            # once, no DISC on the air), the station kept the link open until the next test SABM
            peer.meas_conn = None

    def _reachable(self, peer, rtt: int, confirmed: bool = True):
        """ UA (or DM) seen: quality from the RTT; an unconfirmed L- probe halves the quality, i.e. doubles the
            route value (a transport time, lower is better), kept below HORIZON """
        self.e.db.update_peer_quality(peer, rtt, DONT_CHANGE_QUAL)
        if not confirmed and peer.quality:
            peer.quality = min(HORIZON - 1, peer.quality * 2)
        node = self.e.db.add_route(peer, peer.call, peer.quality)
        if node is not None:
            self.e.db.update_lt(peer, peer.call, 1)
            self.e.links.apply_local_alias(peer, node)
        peer.set_link_state('up')
        peer.last_rtt = rtt
        if not confirmed:
            peer.last_error = 'data not acknowledged'
        elif peer.last_error in ('data not acknowledged', 'nothing heard'):
            peer.last_error = ''
        self.e.history.rtt(peer.call, rtt)
        peer.stats['tx_rtt'] += 1

    # ---- L- data probe (worker thread) ---------------------------------------------------
    def _listen_s(self, peer) -> int:
        typ = str(self.e.port_typ(peer.port_id) or '').upper() if hasattr(self.e, 'port_typ') else ''
        return LISTEN_IP_S if typ in IP_PORT_TYPES else LISTEN_RADIO_S

    def _probe_tick(self, peer, now: float):
        state = self._probe[peer.key]
        if state['stage'] == 'listen' and now - state['t'] >= self._listen_s(peer):
            if peer.probe_state == 'foreign':
                self._probe_end(peer, 'text', confirmed=True)       # listens only, never a probe again
                return
            state['nonce'] = lp.new_nonce()
            state['stage'] = 'probe'
            state['t_probe'] = now
            state['tic_probe'] = self.e.tic10()
            self.e.links.request('send_text', (state['conn'], lp.probe_line(state['nonce'])))
        elif state['stage'] == 'probe':
            wait = min(ACK_MAX_S, 2 * state['rtt'] / 100.0 + 10)
            if now - state['t_probe'] >= wait:
                self._probe_end(peer, 'noack', confirmed=False)

    def _probe_event(self, peer, conn, status: str, data: bytes):
        state = self._probe[peer.key]
        if conn is not state['conn'] or status in ('connecting', 'up', 'busy'):
            return                                      # another link, or a link reset of this one
        if status != 'rx':                              # the link ended before a result (DISC, DM, N2)
            if state['stage'] == 'listen':
                self._probe_end(peer, 'text' if state['buf'] else '', confirmed=True, disconnect=False)
            else:
                self._probe_end(peer, 'noack', confirmed=False, disconnect=False)
            if peer.meas_conn is conn:
                peer.meas_conn = None
            return
        state['buf'] = (state['buf'] + bytes(data))[:lp.TEXT_MAX]
        if state['stage'] == 'listen':
            self._probe_text(peer, state)
            return
        if b'\r' not in state['buf'] and b'\n' not in state['buf'] and len(state['buf']) < lp.LINE_MAX + 2:
            return                                      # the line is not complete yet
        line = state['buf'].replace(b'\n', b'\r').split(b'\r')[0]
        fields = lp.parse_ack(line, state['nonce'])
        if fields is None:
            if not line.startswith(b'//POPT-LP-ACK '):
                peer.probe_state = 'foreign'            # text instead of the ACK: no probe there again
                logger.info(f'Routing: L- {peer.call}: text instead of the probe ACK, the link only listens now')
                self._probe_end(peer, 'foreign', confirmed=False)
                return
            self._probe_end(peer, 'noack', confirmed=False)     # an ACK with a wrong nonce or a broken one
            return
        peer.last_rtt_data = max(1, self.e.tic10() - state['tic_probe'] + 1)
        peer.probe_info = dict(fields, t=self.now())
        self._probe_end(peer, 'ok', confirmed=True)

    def _probe_text(self, peer, state):
        """ text while listening: a station that sends its C-text; maybe a link request (PoPT ident 'L') """
        if b'\r' not in state['buf'] and b'\n' not in state['buf'] and len(state['buf']) < lp.TEXT_MAX:
            return                                      # wait for a whole line
        now = self.now()
        due = not peer.probe_req_sent or now - peer.probe_req_sent >= REQ_EVERY_S
        if due and lp.ident_knows_req(state['buf']):
            node = str(self.e.node_call or '').split('-')[0]
            test = f"{node}-{int(self.e.params.get('test_ssid', 15))}"
            if lp.parse_req(lp.req_line(node, test, MESSTIME)) is not None:
                self.e.links.request('send_text', (state['conn'], lp.req_line(node, test, MESSTIME)))
                peer.probe_req_sent = now
                logger.info(f'Routing: L- {peer.call}: link request sent')
                self._probe_end(peer, 'requested', confirmed=True)
                return
        self._probe_end(peer, 'text', confirmed=True)

    def _probe_end(self, peer, result: str, confirmed: bool, disconnect: bool = True):
        state = self._probe.pop(peer.key, None)
        if state is None:
            return
        if disconnect:
            self._disconnect(peer, state['conn'])
        if result:
            peer.probe_state = 'foreign' if peer.probe_state == 'foreign' and result == 'text' else result
        self._reachable(peer, state['rtt'], confirmed=confirmed)
        self._finish(peer)

    # ---- core thread ------------------------------------------------------------
    def connect(self, peer):
        """connbr() for LOCAL_M: our call with the test SSID."""
        node_call = self.e.node_call
        if not node_call:
            self.e.post('lplus', peer, None, 'setup_failed')
            return
        own_call = f"{node_call.split('-')[0]}-{int(self.e.params.get('test_ssid', 15))}"
        links = self.e.links
        if links.pair_in_port(peer, own_call, skip=peer.meas_conn):
            # PRP-317: the last test connect is still ending - skip this round instead of a connect under another
            # SSID (the neighbour would take it as a user connect, not as the test connect)
            self.e.post('lplus', peer, None, 'setup_failed')
            return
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
        if links.wrong_ssid(conn, own_call, 'L+ test connect'):
            self.e.post('lplus', peer, None, 'setup_failed')
            return
        conn.set_l3_link(_TestLink(self.e, peer))
        self.e.post('lplus', peer, conn, 'connecting')
