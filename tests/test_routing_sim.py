"""
Simulation: three routing engines AAA - BBB - CCC connected by fake L2 interlinks.
No PoPT core, no threads: events are pumped synchronously.
"""
import unittest
from core.routing.config import normalize_routing_cfg

from ax25.ax25_netrom import codec
from core.routing.constants import INP, TNN, NETROM, LOCAL, DEFAULT_PARAMS, rtt2qual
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

    def incoming(cir):
        session = FakeSession()
        cir.session = session
        eng.sessions.append(session)
    eng._new_incoming_session = incoming
    eng.send_nodes_ui = lambda peer, payload: WIRE.append(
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
    return count


def run_seconds(engines, seconds):
    for sec in range(1, seconds + 1):
        for eng in engines:
            eng.l4.fast_service()
            eng.l3.l3rtt_service()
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

    def setUp(self):
        WIRE.clear()
        ENGINES.clear()
        self.a = make_engine('AAA', 'NODEA', [('BBB', self.typ_ab)])
        self.b = make_engine('BBB', 'NODEB', [('AAA', self.typ_ab), ('CCC', self.typ_bc)])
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
        self.b._handle(('link_down', conn_bc))
        self.advance(12)
        node, peer, quality = self.a.db.iscall('CCC')
        self.assertTrue(peer is None or quality == 0)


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
    """N (NETROM) soll type: both sides upgrade to TNN (N+) via L3RTT and use BROAD frames."""
    typ_ab = NETROM
    typ_bc = NETROM

    def test_tnn_detection_and_broad(self):
        self.advance(25)
        pa = self.a.db.find_peer('BBB')
        self.assertEqual(pa.typ, TNN)
        node, peer, quality = self.a.db.iscall('CCC')
        self.assertIsNotNone(peer)
        self.assertEqual(peer.call, 'BBB')
        self.assertTrue(quality > 0)


class TestLostLoop(unittest.TestCase):
    def test_rtt2qual(self):
        self.assertEqual(rtt2qual(0), 0)
        self.assertEqual(rtt2qual(1), 254)
        self.assertEqual(rtt2qual(60000), 3)


if __name__ == '__main__':
    unittest.main()
