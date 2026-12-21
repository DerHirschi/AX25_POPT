"""
Simulation: three routing engines AAA - BBB - CCC connected by fake L2 interlinks.
No PoPT core, no threads: events are pumped synchronously.
"""
import unittest
from core.routing.config import normalize_routing_cfg

from ax25.ax25_netrom import codec
from core.routing.constants import INP, TNN, NETROM, THENET, LOCAL, FLEXNET, DEFAULT_PARAMS, rtt2qual, HOST_MASK, VC_FAR, L3_RTT_TIME
from core.routing.engine import RoutingEngine
from core.routing.routing_db import Peer

WIRE = []       # (engine, conn, pid, data)


class FakeConn:
    def __init__(self, owner, my_call, to_call):
        self.owner = owner
        self.my_call_str = my_call
        self.to_call_str = to_call
        self.port_id = 0
        self.other = None
        self.is_incoming_conn = False
        self.tx_buf_unACK = {}
        self.l3_tx_queue_len = 0

    def send_l3_frame(self, payload, pid=0xCF):
        WIRE.append((self.other.owner, self.other, pid, bytes(payload)))
        return True


class FakeSession:
    def __init__(self):
        self.rx = bytearray()
        self.state = ''
        self.circuit = None

    def receive_netrom_data(self, data):
        self.rx += data

    def on_netrom_connected(self):
        self.state = 'connected'

    def on_netrom_disconnect(self, reason=''):
        self.state = 'disc:' + reason


def make_engine(call, alias, links):
    eng = RoutingEngine(popt_handler=None)
    eng.enabled = True
    eng.node_call = call
    eng.alias = alias
    eng.params = dict(DEFAULT_PARAMS, broadcast=1, infocast=1)
    peers = [Peer(dict(call=c, port_id=0, typ=t)) for c, t in links]
    eng.db.set_peers(peers)
    eng.sessions = []

    def incoming(cir, key=None):
        session = FakeSession()
        cir.session = session
        cir.attach_pending = False
        eng.sessions.append(session)
    eng._new_incoming_session = incoming
    eng.send_nodes_ui = lambda peer, payload, to_peer=False: WIRE.append(
        (None, (eng.node_call, peer.call), 'UI', bytes(payload)))
    return eng


ENGINES = {}


def link(a, b):
    ca = FakeConn(a, a.node_call, b.node_call)
    cb = FakeConn(b, b.node_call, a.node_call)
    ca.other, cb.other = cb, ca
    cb.is_incoming_conn = True
    a._handle(('link_up', ca))
    b._handle(('link_up', cb))
    return ca, cb


def pump(limit=5000):
    count = 0
    while WIRE and count < limit:
        target, conn, pid, data = WIRE.pop(0)
        count += 1
        for eng in ENGINES.values():
            eng._sim_t += 1          # 10 ms per hop
        if pid == 'UI':
            sender, peer_call = conn
            dest = ENGINES[peer_call]
            peer = dest.db.find_peer(sender, 0)
            if peer is not None:
                dest.l3.rx_ui_broadcast(peer, data)
            continue
        target._handle(('rx', conn, pid, data))
        target.dispatch_sessions()      # engine.core_task: L4 events to the sessions
    return count


def run_seconds(engines, seconds):
    for sec in range(1, seconds + 1):
        for eng in engines:
            eng.l4.fast_service()
            eng.l3.l3rtt_service()
            eng.flex.service()
            eng.l4.second_tick()
            if sec % 10 == 0:
                for peer in eng.db.peers:
                    eng.l3.brosrv10(peer)
            pump()
            eng.l4.fast_service()
            pump()


class RoutingSimBase(unittest.TestCase):
    typ_ab = INP
    typ_bc = INP
    typ_ba = None       # B's view of A, when it differs from A's view of B

    def setUp(self):
        WIRE.clear()
        ENGINES.clear()
        typ_ba = self.typ_ab if self.typ_ba is None else self.typ_ba
        self.a = make_engine('AAA', 'NODEA', [('BBB', self.typ_ab)])
        self.b = make_engine('BBB', 'NODEB', [('AAA', typ_ba), ('CCC', self.typ_bc)])
        self.c = make_engine('CCC', 'NODEC', [('BBB', self.typ_bc)])
        for eng in (self.a, self.b, self.c):
            ENGINES[eng.node_call] = eng
            # make the clock move with the simulated seconds
            eng._sim_t = 0
            eng.tic10 = (lambda e: (lambda: e._sim_t))(eng)
        link(self.a, self.b)
        link(self.b, self.c)
        pump()

    def advance(self, seconds):
        for _ in range(seconds):
            for eng in (self.a, self.b, self.c):
                eng._sim_t += 100
            run_seconds((self.a, self.b, self.c), 1)
        # brosrv10 every 10 simulated seconds
        for eng in (self.a, self.b, self.c):
            for peer in eng.db.peers:
                eng.l3.brosrv10(peer)
        pump()

    def advance_minutes(self, minutes):
        for _ in range(minutes):
            self.advance(60)
            for eng in (self.a, self.b, self.c):
                eng.l3.broadcast_bake()
                eng.l3.obs_tick()
            pump()


class TestINP(RoutingSimBase):
    typ_ab = INP
    typ_bc = INP

    def test_type_detection_and_routes(self):
        self.advance(15)
        pa = self.a.db.find_peer('BBB')
        self.assertEqual(pa.typ, INP)
        self.assertTrue(pa.quality > 0)
        self.assertTrue(pa.his_quality > 0)
        # A learns C over B (via INP RIF)
        node, peer, quality = self.a.db.iscall('CCC')
        self.assertIsNotNone(node)
        self.assertEqual(peer.call, 'BBB')
        self.assertTrue(quality > 0)
        self.assertEqual(node.alias, 'NODEC')
        self.assertEqual(peer.routes['CCC'].lt, 2)
        # split horizon: B never got CCC reported back from A
        self.assertEqual(self.b.db.find_peer('AAA').routes.get('CCC').quality if
                         self.b.db.find_peer('AAA').routes.get('CCC') else 0, 0)

    def test_l4_transfer_over_transit(self):
        self.advance(15)
        session = FakeSession()
        cir = self.a.l4.connect(session, 'CCC', 'USER1')
        self.assertIsNotNone(cir)
        pump()
        self.advance(1)
        self.assertEqual(session.state, 'connected')
        self.assertEqual(len(self.c.sessions), 1)
        remote = self.c.sessions[0]
        data = bytes(range(256)) * 8          # 2048 bytes -> fragments
        self.a.l4.queue_user_data(cir, data)
        self.advance(5)
        self.assertEqual(bytes(remote.rx), data)
        # transit counted on B
        self.assertTrue(self.b.counters.get('l3_forwarded', 0) > 0)
        # answer back
        rcir = [c for c in self.c.l4.active()][0]
        self.c.l4.queue_user_data(rcir, b'hello\r')
        self.advance(3)
        self.assertEqual(bytes(session.rx), b'hello\r')
        # disconnect
        self.a.l4.request_disconnect(cir)
        self.advance(3)
        self.assertEqual(remote.state, 'disc:disc')
        self.assertEqual(session.state, 'disc:disc')
        self.assertEqual(self.a.l4.active(), [])
        self.assertEqual(self.c.l4.active(), [])

    def test_link_down_withdraws(self):
        self.advance(15)
        self.assertIsNotNone(self.a.db.iscall('CCC')[1])
        conn_bc = self.b.db.find_peer('CCC').conn
        conn_cb = self.c.db.find_peer('BBB').conn
        self.b._handle(('link_down', conn_bc))
        # the L2 link is gone on both ends (C measures a new link every L3_RTT_FAST_TIME s;
        # a frame on a link only B dropped would attach it again)
        self.c._handle(('link_down', conn_cb))
        self.advance(12)
        node, peer, quality = self.a.db.iscall('CCC')
        self.assertTrue(peer is None or quality == 0)
        # netrom_status(L2MFAILW/DISCF): routes over the segment are gone at once, type back to N
        pc = self.b.db.find_peer('CCC')
        self.assertFalse(pc.routes)
        self.assertEqual(pc.typ, NETROM)

    def test_link_reset(self):
        """SABM on the established interlink: reset_peer(), type detected again by L3RTT."""
        self.advance(15)
        pa = self.a.db.find_peer('BBB')
        self.a._handle(('link_reset', pa.conn))
        self.assertEqual(pa.typ, NETROM)
        self.assertEqual(pa.quality, 0)
        self.assertTrue(all(e.timeout and e.timeout <= 4 for e in pa.routes.values() if e.quality))
        self.advance(200)       # next L3RTT of B carries $N (L3_RTT_TIME)
        self.assertEqual(pa.typ, INP)
        self.assertTrue(pa.quality > 0)
        self.assertIsNotNone(self.a.db.iscall('CCC')[1])

    def test_hourly_full_report_per_link(self):
        """brosrv360 runs from the link's own broadcast timer (360 x 10 s)."""
        self.advance(15)
        pb = self.b.db.find_peer('AAA')
        # TNN brosrv360 marks only entries that are not waiting for a withdrawal
        # (route quality of the segment 0 and reported != 0 stays untouched)
        self.assertEqual(pb.route('CCC').quality, 0)
        self.assertTrue(pb.route('CCC').reported_quality)
        pos = pb.route('AAA')
        pos.reported_quality = 7
        pb.brotim = 359
        self.b.l3.brosrv10(pb)
        self.assertEqual(pb.brotim, 0)
        self.assertEqual(pos.reported_quality, 0)                  # marked: report again
        self.assertTrue(pb.route('CCC').reported_quality)


class TestNRR(RoutingSimBase):
    """NET/ROM Record Route (TNN 'NODES <call>') over a transit node."""

    def test_route_trace(self):
        self.advance(15)
        uid, err = self.a.route_trace('CCC')
        self.assertEqual(err, '')
        self.assertTrue(uid > 0)
        pump()
        results = self.a.get_route_traces()
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]['status'], 'ok')
        # like TNN: every node appends itself in both directions (way there and back)
        self.assertEqual(results[0]['text'], 'Route (DG): AAA BBB CCC* BBB AAA')
        self.assertEqual([h['call'] for h in results[0]['hops']], ['AAA', 'BBB', 'CCC', 'BBB', 'AAA'])
        self.assertEqual(self.b.counters.get('nrr_forwarded'), 2)
        self.assertEqual(self.c.counters.get('nrr_returned'), 1)

    def test_route_trace_unknown(self):
        self.advance(15)
        uid, err = self.a.route_trace('ZZZ')
        self.assertEqual(uid, 0)
        self.assertIn('No entry', err)

    def test_reason_coding(self):
        # 'no route' answer of BBB (TNN: ret NOTKNOWN -> (1-1) << 5 in SSID byte, echo flag)
        raw_b = bytearray(codec.encode_ax25call('BBB'))
        raw_b[6] &= 0x1F
        entries = [(codec.encode_ax25call('AAA'), 31), (bytes(raw_b), 30 | codec.NRR_ECHO_FLAG)]
        text, hops = codec.format_nrr(entries, 29, 'AAA')
        self.assertEqual(text, ' AAA BBB*<no route> AAA')
        self.assertEqual(hops[1]['reason'], 'no route')


class TestDownlink(RoutingSimBase):
    """CONREQ to an external local (L) station of CCC: AX.25 downlink first, CONACK afterwards (TNN CONL3LOCAL)."""

    def setUp(self):
        super().setUp()
        self.requests = []
        local = Peer(dict(call='LOC1', port_id=0, typ=LOCAL))
        self.c.db.set_peers(list(self.c.db.peers) + [local])
        self.c.links.setup_static_routes()
        self.c.links.request = lambda action, obj: self.requests.append((action, obj))

    def _connect(self):
        self.advance(15)
        self.advance(10)        # one more broadcast round: CCC -> BBB -> AAA
        node, peer, quality = self.a.db.iscall('LOC1')
        self.assertIsNotNone(peer)
        session = FakeSession()
        cir = self.a.l4.connect(session, 'LOC1', 'USER1')
        pump()
        return session, cir

    def test_downlink_ok(self):
        session, cir = self._connect()
        # CCC asked the core thread for the AX.25 link, no CONACK yet
        self.assertEqual(len(self.requests), 1)
        action, (ccir, peer_call, digis, port_id, axip) = self.requests[0]
        self.assertEqual((action, peer_call), ('downlink', 'LOC1'))
        self.assertEqual(ccir.state, 1)
        self.assertNotEqual(session.state, 'connected')
        # repeated CONREQ while setting up is ignored
        self.advance(1)
        self.assertEqual(len(self.requests), 1)
        # AX.25 link up -> CONACK
        ccir.session = FakeSession()
        self.c._handle(('l4_downlink', ccir, True))
        pump()
        self.advance(1)
        self.assertEqual(session.state, 'connected')
        self.a.l4.queue_user_data(cir, b'hello local\r')
        self.advance(2)
        self.assertEqual(bytes(ccir.session.rx), b'hello local\r')

    def test_downlink_failed(self):
        session, cir = self._connect()
        _action, (ccir, *_rest) = self.requests[0]
        self.c._handle(('l4_downlink', ccir, False))
        pump()
        self.advance(1)
        self.assertEqual(session.state, 'disc:busy')
        self.assertEqual(self.c.l4.active(), [])


class TestLocalStations(RoutingSimBase):
    """CCC shares local stations as destinations: an external station without NET/ROM
    (TNN: LINKS + L 0 EXTA:EXT1 DIGI1), an own PoPT station with alias and a hidden one."""

    def setUp(self):
        super().setUp()
        cfg = normalize_routing_cfg(dict(
            version=2, enabled=True, node_call='CCC', alias='NODEC',
            links=[dict(call='BBB', typ='I', port_id=0),
                   dict(call='EXT1', alias='exta', typ='L', port_id=0, digis=['DIGI1'])],
            local=[dict(call='MYBOX', alias='Box', typ='L', enabled=True),
                   dict(call='SEC', alias='SECA', typ='L', enabled=True, hidden=True)],
        ))
        self.c.db.set_peers(self.c.links.build_peers(cfg))
        self.c.links.setup_static_routes()
        self.advance(15)
        self.advance(10)

    def test_aliases_propagate(self):
        nodes = {n.call: n.alias for n in self.a.db.nodes.values()}
        self.assertEqual(nodes.get('EXT1'), 'EXTA')
        self.assertEqual(nodes.get('MYBOX'), 'BOX')
        self.assertNotIn('SEC', nodes)          # hidden: not propagated
        self.assertEqual(self.c.db.nodes['SEC'].alias, '#SECA')
        ext = self.c.db.find_peer('EXT1', 0)
        self.assertEqual(ext.digis, ['DIGI1'])
        self.assertFalse(self.c.links.needs_l2_link(ext))

    def test_alias_can_be_removed(self):
        cfg = normalize_routing_cfg(dict(
            version=2, enabled=True, node_call='CCC',
            links=[dict(call='BBB', typ='I', port_id=0)],
            local=[dict(call='MYBOX', alias='', typ='L', enabled=True)],
        ))
        self.c.db.set_peers(self.c.links.build_peers(cfg))
        self.c.links.setup_static_routes()
        self.assertEqual(self.c.db.nodes['MYBOX'].alias, '')


class TestTNN(RoutingSimBase):
    """N+ on both sides: start as NETROM (l3nbr.c), detect TNN from LEVEL3_V2.1, use BROAD."""
    typ_ab = TNN
    typ_bc = TNN

    def test_tnn_detection_and_broad(self):
        self.advance(25)
        pa = self.a.db.find_peer('BBB')
        self.assertEqual(pa.typ, TNN)
        node, peer, quality = self.a.db.iscall('CCC')
        self.assertIsNotNone(peer)
        self.assertEqual(peer.call, 'BBB')
        self.assertTrue(quality > 0)


class TestTNNHalf(RoutingSimBase):
    """TNN-CB with L4NOBAKE: A has B as N+, B has A as N. B detects TNN from A's L3RTT,
    but never measures itself, so A keeps NETROM (same as two TNN-CB nodes)."""
    typ_ab = TNN
    typ_ba = NETROM
    typ_bc = INP

    def test_only_n_side_detects(self):
        self.advance(25)
        self.assertEqual(self.b.db.find_peer('AAA').typ, TNN)
        self.assertEqual(self.b.db.find_peer('AAA').stats['tx_rtt'], 0)
        self.assertEqual(self.a.db.find_peer('BBB').typ, NETROM)


class TestUndeterminedN(RoutingSimBase):
    """L4NOBAKE: N on both sides - nobody measures or beacons, the type stays open."""
    typ_ab = NETROM
    typ_bc = INP

    def test_n_stays_silent(self):
        self.advance(40)
        pa = self.a.db.find_peer('BBB')
        self.assertEqual(pa.typ, NETROM)
        self.assertEqual(pa.stats['tx_rtt'], 0)
        self.assertIsNone(self.a.db.iscall('CCC')[1])
        self.assertFalse(self.a.links.needs_l2_link(pa))   # no own link setup either


class TestINPFromN(RoutingSimBase):
    """L4NOBAKE: B has A as N, A sends L3RTT with $N (soll I) - B switches to INP."""
    typ_ab = INP
    typ_ba = NETROM
    typ_bc = INP

    def test_n_becomes_inp(self):
        self.advance(25)
        pb = self.b.db.find_peer('AAA')
        self.assertEqual(pb.typ, INP)
        self.assertEqual(pb.soll_typ, INP)
        node, peer, quality = self.a.db.iscall('CCC')
        self.assertIsNotNone(peer)


class TestTheNet(RoutingSimBase):
    """THENETMOD: A has B as N-, B has A as N. A's UI broadcast makes B treat A as N-;
    broadcasts run per minute, routes expire after obcbro minutes without broadcast."""
    typ_ab = THENET
    typ_ba = NETROM
    typ_bc = INP

    def test_thenet_detection_bake_and_obs(self):
        self.advance(25)
        self.advance_minutes(2)
        pb = self.b.db.find_peer('AAA')
        self.assertEqual(pb.typ, THENET)
        self.assertTrue(pb.obscnt > 0)
        pa = self.a.db.find_peer('BBB')
        self.assertTrue(pa.quality > 0)
        self.assertTrue(pa.obscnt > 0)
        # no L3RTT and no BROAD on a N- link
        self.assertEqual(pa.stats['tx_rtt'], 0)
        # B reports only destinations it reaches via N- segments (+ locals): CCC (INP) is not
        self.assertIsNone(self.a.db.iscall('CCC')[1])
        # A falls silent: after obcbro minutes B drops the routes of A (quality stays, THENETMOD)
        self.a.l3.broadcast_bake = lambda: None
        pb.obscnt = 1
        self.b.l3.obs_tick()
        self.b.l3.obs_tick()
        self.assertEqual(pb.my_quality, 0)
        self.assertTrue(pb.quality > 0)
        self.assertFalse(pb.routes)
        self.assertIsNone(self.b.db.iscall('AAA')[1])


class TestTheNetOnDemand(unittest.TestCase):
    """THENETMOD constatus 1: N- link only on demand (l3rtt.c, toneig(), SetL4Timeout())."""

    def setUp(self):
        WIRE.clear()
        ENGINES.clear()
        self.a = make_engine('AAA', 'NODEA', [('BBB', THENET)])
        self.b = make_engine('BBB', 'NODEB', [('AAA', THENET)])
        for eng in (self.a, self.b):
            ENGINES[eng.node_call] = eng
            eng._sim_t = 0
            eng.tic10 = (lambda e: (lambda: e._sim_t))(eng)
        self.pa = self.a.db.find_peer('BBB')

    def test_no_permanent_connect(self):
        self.assertTrue(self.pa.on_demand)
        self.assertFalse(self.a.links.needs_l2_link(self.pa))
        self.a.links.tick()
        self.assertEqual(list(self.a.links._requests), [])
        self.pa.constatus = False           # ConStatus 0: permanent link like before
        self.assertTrue(self.a.links.needs_l2_link(self.pa))

    def test_l3_frame_connects_and_waits_for_the_link(self):
        self.assertTrue(self.a.l3._send_i(self.pa, b'frame1'))
        self.assertTrue(self.a.l3._send_i(self.pa, b'frame2'))
        self.assertEqual(list(self.a.links._requests), [('connect', self.pa)])   # one connbr()
        self.assertEqual(self.pa.link_state, 'connecting')
        link(self.a, self.b)
        self.assertEqual(self.pa.demand_queue, [])
        self.assertEqual([w[3] for w in WIRE], [b'frame1', b'frame2'])
        self.assertTrue(self.pa.l3_activity)

    def test_no_l3_activity_drops_the_link(self):
        ca, _cb = link(self.a, self.b)
        limit = self.a.params['l4_timeout']
        self.assertEqual(limit, 900)
        now = self.pa.l3_activity
        self.a.links.idle_check(now + limit - 1)
        self.assertEqual(list(self.a.links._requests), [])
        self.a.l3.rx_frame(self.pa, b'')           # L3 I-frame restarts the timeout
        self.a.links.idle_check(self.pa.l3_activity + limit - 1)
        self.assertEqual(list(self.a.links._requests), [])
        self.a.links.idle_check(self.pa.l3_activity + limit)
        self.assertEqual(list(self.a.links._requests), [('disconnect', ca)])
        # a normal disconnect keeps the routes of the N- segment (link on demand)
        self.pa.quality = self.a.params['min_quality']     # set by the UI broadcast (worqua)
        self.a.db.add_route(self.pa, 'BBB', 1)
        self.a._handle(('link_down', ca, ''))
        self.assertIsNotNone(self.a.db.iscall('BBB')[1])
        self.assertEqual(self.pa.link_state, 'down')

    def test_permanent_link_is_not_dropped(self):
        self.pa.constatus = False
        link(self.a, self.b)
        self.a.links.idle_check(self.pa.l3_activity + 10 ** 6)
        self.assertEqual(list(self.a.links._requests), [])

    def test_l3rtt_service_skips_on_demand_link(self):
        link(self.a, self.b)
        self.pa.rtt_time = 0
        self.a.l3.l3rtt_service()
        self.assertEqual(self.pa.rtt_time, 0)        # not serviced
        self.pa.constatus = False
        self.a.l3.l3rtt_service()
        self.assertEqual(self.pa.rtt_time, L3_RTT_TIME)


class TestOperatorL4Session(RoutingSimBase):
    """GUI connect (l4_connect): the operator's own session runs no station CLI, otherwise it
    answers the prompt of the remote node (CLI ping-pong, seen live against TEST01)."""

    def test_no_station_cli(self):
        from types import SimpleNamespace
        from unittest import mock
        from ax25.ax25_netrom.l4_session import NetRomL4Session
        self.b.db.find_peer('CCC').quality = 10
        self.b.db.add_route(self.b.db.find_peer('CCC'), 'CCC', 10)
        cm = SimpleNamespace(l4_sessions={}, insert_new_connection_PH=lambda **kw: None)
        self.b.popt = SimpleNamespace(connection_manager=cm, userDB=SimpleNamespace(get_entry=lambda c: mock.MagicMock(Encoding='UTF-8', Language=0)))
        with mock.patch.object(NetRomL4Session, 'send_sys_Msg_to_gui'), \
                mock.patch.object(NetRomL4Session, '_send_gui_QSO_rx'), \
                mock.patch.object(NetRomL4Session, '_init_cli', lambda sess: setattr(sess, 'cli', mock.Mock())):
            session, _msg = self.b.l4_connect('OPCALL', 'CCC')
            self.assertIsNotNone(session)
            self.assertFalse(session.cli_remote)
            session.cli = mock.Mock()
            session.receive_netrom_data(b'CCC> unknown command\r')
        session.cli.cli_exec.assert_not_called()


class TestFlexNet(RoutingSimBase):
    """F links AAA - BBB - CCC (TNN l3vc.c): link time, token, destination reports, route test."""
    typ_ab = FLEXNET
    typ_bc = FLEXNET

    def setUp(self):
        super().setUp()
        ext = Peer(dict(call='EXT1', alias='EXTA', port_id=0, typ=LOCAL, digis=['DIGI1']))
        self.c.db.set_peers(self.c.db.peers + [ext])
        self.c.links.setup_static_routes()

    def test_link_time_and_reports(self):
        self.advance(40)
        pa = self.a.db.find_peer('BBB')
        self.assertEqual(pa.typ, FLEXNET)
        self.assertTrue(pa.quality > 0)
        self.assertTrue(pa.stats['rx_rtt'] > 0)
        # A learned CCC and the local station of CCC over two FlexNet hops
        for call in ('CCC', 'EXT1'):
            node, peer, quality = self.a.db.iscall(call, HOST_MASK)
            self.assertIs(peer, pa, call)
            self.assertTrue(peer.options & VC_FAR)
            self.assertTrue(quality > pa.quality, call)

    def test_token_rule(self):
        self.advance(40)
        # AAA < BBB: A starts with the token, B had to ask with '3+'
        from ax25.ax25_flexnet.flexnet_l3 import TOKEN_ICH, TOKEN_ER
        self.assertIn(self.a.db.find_peer('BBB').token, (TOKEN_ICH, TOKEN_ER))
        self.assertIsNotNone(self.b.db.iscall('AAA', HOST_MASK)[1])

    def test_downlink_route_via_neighbour(self):
        self.advance(40)
        target = self.a.downlink_route('EXT1')
        self.assertEqual(target['peer'].call, 'BBB')
        self.assertEqual(target['digis'], ['BBB'])
        # in the neighbour's SSID range: no extra via
        self.assertEqual(self.a.downlink_route('BBB')['digis'], [])

    def test_route_test(self):
        self.advance(40)
        uid, err = self.a.nrr.request('EXT1', 'TEST')
        self.assertEqual(err, '')
        pump()
        results = self.a.nrr.get_results()
        self.assertTrue(results, 'no route test answer')
        self.assertEqual(results[-1]['status'], 'ok')
        self.assertIn('BBB', results[-1]['text'])
        self.assertIn('CCC', results[-1]['text'])
        self.assertIn('EXT1', results[-1]['text'])

    def test_link_down_drops_routes(self):
        self.advance(40)
        conn = self.a.db.find_peer('BBB').conn
        self.a._handle(('link_down', conn))
        self.assertIsNone(self.a.db.iscall('CCC', HOST_MASK)[1])

    def test_link_reset_restarts(self):
        """flex_status(L2MLRESF): token rule, routes cleared, init frame, reports start again."""
        self.advance(40)
        pa = self.a.db.find_peer('BBB')
        tx_before = pa.stats['tx_frames']
        self.a._handle(('link_reset', pa.conn))     # L2MLREST on A ...
        self.b._handle(('link_reset', self.b.db.find_peer('AAA').conn))   # ... L2MLRESF on B
        self.assertFalse(pa.routes)
        self.assertGreater(pa.stats['tx_frames'], tx_before)      # '0' init frame
        self.advance(40)
        self.assertIsNotNone(self.a.db.iscall('CCC', HOST_MASK)[1])

    def test_ssid_range(self):
        """getSSIDrange(): node call plus L/L+ links with the same call."""
        from core.routing.constants import LOCAL
        self.c.db.set_peers(self.c.db.peers + [Peer(dict(call='CCC-7', port_id=0, typ=LOCAL)),
                                               Peer(dict(call='CCC-3', port_id=0, typ=LOCAL, alias='#HID'))])
        self.assertEqual(self.c.flex.ssid_range(), (0, 7))
        self.assertTrue(self.c.flex._in_own_range('CCC-5'))
        self.assertFalse(self.c.flex._in_own_range('CCC-8'))


class TestFlexNetGate(RoutingSimBase):
    """FLEX_ROUTINGFIX: NET/ROM (DG) destinations of B are not reported to a FlexNet neighbour."""
    typ_ab = FLEXNET
    typ_bc = INP

    def test_dg_not_reported(self):
        self.advance(40)
        self.assertIsNotNone(self.b.db.iscall('CCC')[1])
        self.assertIsNone(self.a.db.iscall('CCC', HOST_MASK)[1])
        self.assertIsNotNone(self.a.db.iscall('BBB', HOST_MASK)[1])


class TestLostLoop(unittest.TestCase):
    def test_rtt2qual(self):
        self.assertEqual(rtt2qual(0), 0)
        self.assertEqual(rtt2qual(1), 254)
        self.assertEqual(rtt2qual(60000), 3)


if __name__ == '__main__':
    unittest.main()
