"""
links.*.export_self_only (PoPT): of everything learned over a link only the neighbour itself is
announced on other links. links.*.transit_self_only: transit over that link only to and from the
neighbour itself (L3 destination / origin), for L3, NRR and IP over NET/ROM. Use: a test node at the live network stays reachable from outside,
the test network behind it stays local (user wish after B-0296).

Simulation (helpers of test_routing_sim): LIVE - POPT - TEST - {BEH1, BEH2}, all INP.
POPT has export_self_only on its link to TEST. Also: what no_transit_with does today (it locks
the link, not the destination: the test node itself is locked as well).
"""
import unittest
from types import SimpleNamespace
from unittest import mock

from ax25.ax25_netrom import codec, netrom_l3
from core.routing.config import normalize_link, normalize_routing_cfg
from core.routing.config import getNew_link_cfg, getNew_routing_cfg
from core.routing.config_check import validate
from core.routing.constants import INP, THENET, LOCAL, DEFAULT_PARAMS, HOST_MASK
from core.routing.locks import collect, summarize, codes
from core.routing.engine import RoutingEngine
from core.routing.ip.ip_netrom import NetromIpIface
from core.routing.routing_db import Peer
from tests.test_routing_sim import WIRE, ENGINES, FakeSession, make_engine, link, pump, run_seconds

LIVE, POPT, TEST, BEH1, BEH2 = 'MD1LIV', 'MD2POP', 'MD3TST', 'MD4BEH', 'MD5BEH'


class ExportSelfBase(unittest.TestCase):
    self_only = False
    transit_only = False

    def setUp(self):
        WIRE.clear()
        ENGINES.clear()
        self.live = make_engine(LIVE, 'LIVE', [(POPT, INP)])
        self.popt = make_engine(POPT, 'POPT', [(LIVE, INP), (TEST, INP)])
        self.test = make_engine(TEST, 'TEST', [(POPT, INP), (BEH1, INP), (BEH2, INP)])
        self.beh1 = make_engine(BEH1, 'BEH1', [(TEST, INP)])
        self.beh2 = make_engine(BEH2, 'BEH2', [(TEST, INP)])
        self.engines = (self.live, self.popt, self.test, self.beh1, self.beh2)
        for eng in self.engines:
            ENGINES[eng.node_call] = eng
            eng._sim_t = 0
            eng.tic10 = (lambda e: (lambda: e._sim_t))(eng)
        self.peer_test = self.popt.db.find_peer(TEST, 0)
        self.peer_live = self.popt.db.find_peer(LIVE, 0)
        self.peer_test.export_self_only = self.self_only
        self.peer_test.transit_self_only = self.transit_only
        self.conn_live, self.conn_popt_live = link(self.live, self.popt)
        self.conn_popt_test, _ = link(self.popt, self.test)
        link(self.test, self.beh1)
        link(self.test, self.beh2)
        pump()
        self.reports = []       # (to, destination, quality) of every RIF entry POPT builds
        orig = netrom_l3._BroadcastBuilder.add

        def add(builder, node, best, quality, reported, lt):
            if builder.l3 is self.popt.l3:
                self.reports.append((builder.peer.call, node.call, quality))
            return orig(builder, node, best, quality, reported, lt)
        patcher = mock.patch.object(netrom_l3._BroadcastBuilder, 'add', add)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.advance(60)

    def advance(self, seconds):
        for sec in range(1, seconds + 1):
            for eng in self.engines:
                eng._sim_t += 100
            run_seconds(self.engines, 1)
            if sec % 10 == 0 or sec == seconds:     # brosrv10 every 10 simulated seconds
                for eng in self.engines:
                    for peer in eng.db.peers:
                        eng.l3.brosrv10(peer)
                pump()

    def live_knows(self, call) -> bool:
        quality, best = self.live.db.find_best(call, HOST_MASK)
        return bool(quality) and best is not None

    def to_live(self, call) -> list:
        return [q for to, dest, q in self.reports if to == LIVE and dest == call]


class TestOffByDefault(ExportSelfBase):
    """1. Off (default): LIVE learns TEST and everything behind it, as before."""

    def test_live_gets_all(self):
        self.assertFalse(Peer(dict(call=TEST)).export_self_only)
        for call in (TEST, BEH1, BEH2):
            self.assertTrue(self.live_knows(call), call)
            self.assertTrue(any(self.to_live(call)), call)


class TestOn(ExportSelfBase):
    self_only = True

    def test_live_gets_only_the_neighbour(self):
        """2. On: only TEST goes to LIVE; BEH1/BEH2 are in no RIF to LIVE. POPT itself knows them."""
        self.assertTrue(self.live_knows(TEST))
        for call in (BEH1, BEH2):
            self.assertFalse(self.live_knows(call), call)
            self.assertEqual(self.to_live(call), [], call)
            self.assertTrue(self.popt.db.find_best(call, HOST_MASK)[0], call)
        # the other direction is not affected: TEST still learns LIVE
        self.assertTrue(self.test.db.find_best(LIVE, HOST_MASK)[0])

    def test_traffic_is_not_affected(self):
        """5. Reports only: LIVE -> TEST L4 circuit works both ways; a frame LIVE -> BEH1 (e.g.
        an old entry at LIVE) is still forwarded by POPT."""
        session = FakeSession()
        cir = self.live.l4.connect(session, TEST, 'MD1USR')
        self.assertIsNotNone(cir)
        pump()
        self.advance(1)
        self.assertEqual(session.state, 'connected')
        remote = self.test.sessions[-1]
        self.live.l4.queue_user_data(cir, b'hello test\r')
        self.advance(3)
        self.assertEqual(bytes(remote.rx), b'hello test\r')
        rcir = list(self.test.l4.active())[0]
        self.test.l4.queue_user_data(rcir, b'answer\r')
        self.advance(3)
        self.assertEqual(bytes(session.rx), b'answer\r')
        before = self.popt.counters.get('l3_forwarded', 0)
        frame = codec.encode_info(LIVE, BEH1, 10, 1, 1, 0, 0, b'x')
        self.popt._handle(('rx', self.conn_popt_live, 0xCF, frame))
        self.assertEqual(self.popt.counters.get('l3_forwarded', 0), before + 1)
        self.assertEqual(self.popt.counters.get('l3_transit_blocked', 0), 0)


class TestSwitchedOnLater(ExportSelfBase):
    def test_withdrawn_exactly_once(self):
        """3. Switched on in operation (config reload keeps the peer): LIVE gets exactly one
        withdrawal per destination behind TEST, then nothing more about them."""
        for call in (BEH1, BEH2):
            self.assertTrue(self.live_knows(call), call)
        links = [dict(call=LIVE, typ='I', port_id=0), dict(call=TEST, typ='I', port_id=0, export_self_only=True)]
        peers = self.popt.links.build_peers(dict(links=links))
        self.popt.db.set_peers(peers)
        self.assertIs(self.popt.db.find_peer(TEST, 0), self.peer_test)     # runtime state kept
        self.assertTrue(self.peer_test.export_self_only)
        self.reports.clear()
        self.advance(60)
        for call in (BEH1, BEH2):
            self.assertEqual(self.to_live(call), [0], call)
            self.assertFalse(self.live_knows(call), call)
        self.assertTrue(self.live_knows(TEST))
        # changes behind TEST: still nothing to LIVE
        self.reports.clear()
        self.test.db.find_peer(BEH1, 0).quality += 50
        self.advance(60)
        self.assertEqual(self.to_live(BEH1) + self.to_live(BEH2), [])


class TestNoTransitToday(ExportSelfBase):
    """What the coordinator asked to check: no_transit_with = [TEST] on the live link drops
    traffic from the live network to the destinations behind TEST - and to TEST itself, too
    (the lock is per link pair, not per destination)."""
    self_only = True

    def frame(self, dest):
        return codec.encode_info(LIVE, dest, 10, 1, 1, 0, 0, b'x')

    def test_lock_drops_behind_and_the_neighbour_itself(self):
        self.peer_live.no_transit_with = frozenset({TEST})
        for dest in (BEH1, BEH2, TEST):
            before = self.popt.counters.get('l3_transit_blocked', 0)
            self.popt._handle(('rx', self.conn_popt_live, 0xCF, self.frame(dest)))
            self.assertEqual(self.popt.counters.get('l3_transit_blocked', 0), before + 1, dest)
        self.assertEqual(self.popt.counters.get('l3_forwarded', 0), 0)

    def test_without_lock_forwarded(self):
        for dest in (BEH1, TEST):
            self.popt._handle(('rx', self.conn_popt_live, 0xCF, self.frame(dest)))
        self.assertEqual(self.popt.counters.get('l3_forwarded', 0), 2)


class TestTransitSelfOnly(ExportSelfBase):
    """transit_self_only on POPT's link to TEST (together with export_self_only, as recommended)."""
    self_only = True
    transit_only = True

    def rx(self, conn, origin, dest):
        before = dict(self.popt.counters)
        self.popt._handle(('rx', conn, 0xCF, codec.encode_info(origin, dest, 10, 1, 1, 0, 0, b'x')))
        gained = {k: v - before.get(k, 0) for k, v in self.popt.counters.items() if v != before.get(k, 0)}
        return gained

    def test_live_to_the_neighbour_only(self):
        self.assertEqual(self.rx(self.conn_popt_live, LIVE, TEST), {'l3_forwarded': 1})
        for dest in (BEH1, BEH2):
            self.assertEqual(self.rx(self.conn_popt_live, LIVE, dest), {'l3_transit_blocked': 1}, dest)

    def test_from_behind_only_the_neighbour_itself(self):
        self.assertEqual(self.rx(self.conn_popt_test, TEST, LIVE), {'l3_forwarded': 1})
        for origin in (BEH1, BEH2):
            self.assertEqual(self.rx(self.conn_popt_test, origin, LIVE), {'l3_transit_blocked': 1}, origin)

    def test_popt_itself_not_affected(self):
        """Frames to POPT itself are no transit: BEH1 -> POPT is delivered (L4), not locked."""
        self.assertNotIn('l3_transit_blocked', self.rx(self.conn_popt_test, BEH1, POPT))

    def circuit(self, eng, dest, user):
        session = FakeSession()
        cir = eng.l4.connect(session, dest, user)
        pump()
        self.advance(2)
        return session, cir

    def test_netscan_chain_over_l3(self):
        """User on TEST (Telnet there) connects through POPT to LIVE: circuit and answers both ways."""
        session, cir = self.circuit(self.test, LIVE, 'MD3USR')
        self.assertEqual(session.state, 'connected')
        remote = self.live.sessions[-1]
        self.test.l4.queue_user_data(cir, b'scan\r')
        self.advance(3)
        self.assertEqual(bytes(remote.rx), b'scan\r')
        rcir = list(self.live.l4.active())[0]
        self.live.l4.queue_user_data(rcir, b'answer\r')
        self.advance(3)
        self.assertEqual(bytes(session.rx), b'answer\r')
        self.assertEqual(self.popt.counters.get('l3_transit_blocked', 0), 0)
        self.assertTrue(self.popt.counters.get('l3_forwarded', 0) > 0)

    def test_netscan_chain_over_popt_cli(self):
        """User on TEST connects to POPT (node), from there POPT connects to LIVE: no transit at all."""
        session, _cir = self.circuit(self.test, POPT, 'MD3USR')
        self.assertEqual(session.state, 'connected')
        onward, cir = self.circuit(self.popt, LIVE, 'MD3USR')
        self.assertEqual(onward.state, 'connected')
        self.popt.l4.queue_user_data(cir, b'scan\r')
        self.advance(3)
        self.assertEqual(bytes(self.live.sessions[-1].rx), b'scan\r')

    def test_behind_cannot_reach_live(self):
        """BEH1 knows LIVE (TEST reports it), but its circuit attempt ends at POPT."""
        self.assertTrue(self.beh1.db.find_best(LIVE, HOST_MASK)[0])
        session, _cir = self.circuit(self.beh1, LIVE, 'MD4USR')
        self.assertNotEqual(session.state, 'connected')
        self.assertTrue(self.popt.counters.get('l3_transit_blocked', 0) > 0)
        self.assertFalse([s for s in self.live.sessions if s.state == 'connected'])

    def test_nrr(self):
        nrr = self.popt.nrr
        self.assertFalse(nrr._send(LIVE, BEH1, 10, bytes(5), [], rxpeer=self.peer_live))
        self.assertEqual(self.popt.counters.get('nrr_transit_blocked', 0), 1)
        self.assertTrue(nrr._send(LIVE, TEST, 10, bytes(5), [], rxpeer=self.peer_live))
        self.assertFalse(nrr._send(BEH1, LIVE, 10, bytes(5), [], rxpeer=self.peer_test))
        self.assertTrue(nrr._send(TEST, LIVE, 10, bytes(5), [], rxpeer=self.peer_test))
        self.assertEqual(self.popt.counters.get('nrr_transit_blocked', 0), 2)

    def test_ip_over_netrom(self):
        """IP datagram received over NET/ROM and routed onward (gateway node = L3 destination)."""
        sent, drops = [], []

        def iface(rx_peer, origin, gateway_call):
            best = {LIVE: self.peer_live, TEST: self.peer_test, BEH1: self.peer_test}[gateway_call]
            engine = SimpleNamespace(
                db=SimpleNamespace(iscall=lambda call, opt: (SimpleNamespace(call=call), best, 10)),
                is_own_call=lambda call: False, transit_blocked=RoutingEngine.transit_blocked,
                rx_peer=rx_peer, rx_origin=origin,
                l3=SimpleNamespace(congested=lambda peer, limit: False,
                                   send_l4=lambda call, data: sent.append(call) or True))
            svc = SimpleNamespace(engine=engine, arp=SimpleNamespace(resolve=lambda gw, netrom: SimpleNamespace(
                call=gateway_call)), count=lambda name: None, count_bytes=lambda name, n: None,
                drop=lambda reason, text: drops.append(reason), limit=lambda name: 0)
            return NetromIpIface(svc)
        self.assertTrue(iface(self.peer_live, LIVE, TEST).send(1, b'ip'))
        self.assertFalse(iface(self.peer_live, LIVE, BEH1).send(1, b'ip'))
        self.assertTrue(iface(self.peer_test, TEST, LIVE).send(1, b'ip'))
        self.assertFalse(iface(self.peer_test, BEH1, LIVE).send(1, b'ip'))
        self.assertEqual(sent, [TEST, LIVE])
        self.assertEqual(drops, ['transit_blocked', 'transit_blocked'])


class TestTransitBlocked(unittest.TestCase):
    """engine.transit_blocked() directly."""

    def setUp(self):
        self.live = Peer(dict(call=LIVE, typ=INP))
        self.test = Peer(dict(call=TEST, typ=INP, transit_self_only=True))
        self.other = Peer(dict(call=BEH2, typ=INP))
        self.blocked = RoutingEngine.transit_blocked

    def test_rules(self):
        self.assertFalse(self.blocked(self.live, self.test, LIVE, TEST))
        self.assertTrue(self.blocked(self.live, self.test, LIVE, BEH1))
        self.assertFalse(self.blocked(self.test, self.live, TEST, LIVE))
        self.assertTrue(self.blocked(self.test, self.live, BEH1, LIVE))
        self.assertTrue(self.blocked(self.live, self.test))                  # unknown addresses: locked
        self.assertFalse(self.blocked(self.live, self.other, LIVE, BEH1))    # other links: unchanged
        self.assertFalse(self.blocked(None, self.test, LIVE, BEH1))          # own traffic of PoPT
        self.assertFalse(self.blocked(self.test, self.test, BEH1, BEH2))

    def test_off_by_default_and_internal(self):
        plain = Peer(dict(call=TEST, typ=INP))
        self.assertFalse(plain.transit_self_only)
        self.assertFalse(self.blocked(self.live, plain, LIVE, BEH1))
        box = Peer(dict(call='MD6BOX', typ=LOCAL, internal=True))
        self.assertFalse(self.blocked(box, self.test, 'MD6BOX', BEH1))
        self.assertFalse(self.blocked(self.test, box, BEH1, 'MD6BOX'))


class TestExportBlocked(unittest.TestCase):
    """Peer.export_blocked() directly (6., 7.)."""

    def setUp(self):
        self.live = Peer(dict(call=LIVE, typ=INP))
        self.test = Peer(dict(call=TEST, typ=INP, export_self_only=True))
        self.other = Peer(dict(call=BEH2, typ=INP))

    def test_only_routes_over_the_flagged_link(self):
        self.assertFalse(self.live.export_blocked(self.test, TEST))      # the neighbour itself
        self.assertTrue(self.live.export_blocked(self.test, BEH1))       # behind it
        self.assertFalse(self.live.export_blocked(self.other, BEH1))     # 6. best way elsewhere
        self.assertFalse(self.live.export_blocked(None, BEH1))
        self.assertTrue(self.live.export_blocked(self.test))             # no destination: blocked

    def test_split_horizon_and_internal(self):
        """7. Reports to TEST itself: the filter does not apply (best is TEST: split horizon
        sends quality 0 as before). Internal (own PoPT) stations are never filtered."""
        self.assertFalse(self.test.export_blocked(self.test, BEH1))
        internal = Peer(dict(call='MD6BOX', typ=LOCAL, internal=True))
        self.assertFalse(internal.export_blocked(self.test, BEH1))
        flagged_internal = Peer(dict(call='MD7BOX', typ=LOCAL, internal=True, export_self_only=True))
        self.assertFalse(self.live.export_blocked(flagged_internal, BEH1))


class TestBake(unittest.TestCase):
    """4. N- (UI NODES): the bake to LIVE contains TEST, not what is behind it."""

    def test_bake(self):
        eng = make_engine(POPT, 'POPT', [(LIVE, THENET), (TEST, THENET)])
        eng.params = dict(DEFAULT_PARAMS, broadcast=1, infocast=1)
        test = eng.db.find_peer(TEST, 0)
        live = eng.db.find_peer(LIVE, 0)
        node = lambda call: mock.Mock(call=call, alias=call[-3:])
        entries = [(node(TEST), test, 10), (node(BEH1), test, 20), (node(BEH2), test, 20)]
        sent = []
        eng.send_nodes_ui = lambda peer, frame, to_peer=False: sent.append(frame)
        eng.l3._bake_entries = lambda: list(entries)
        for flag, expected in ((False, {TEST, BEH1, BEH2}), (True, {TEST})):
            test.export_self_only = flag
            sent.clear()
            eng.l3._send_bake(live, True)
            calls = set()
            for frame in sent:
                calls |= {e['dest_call'] for e in codec.decode_nodes_broadcast(frame)['node_entries']}
            self.assertEqual(calls, expected, flag)


class TestConfig(unittest.TestCase):
    """8. Configuration, check, lock marks."""

    def test_normalize(self):
        self.assertFalse(normalize_link(dict(call='MD3TST'))['export_self_only'])     # old config
        self.assertTrue(normalize_link(dict(call='MD3TST', export_self_only=1))['export_self_only'])
        self.assertTrue(normalize_link(dict(call='MD3TST', export_self_only='1'))['export_self_only'])
        self.assertFalse(normalize_link(dict(call='MD3TST'))['transit_self_only'])
        self.assertTrue(normalize_link(dict(call='MD3TST', transit_self_only=1))['transit_self_only'])
        self.assertTrue(Peer(dict(call=TEST, transit_self_only=True)).transit_self_only)
        self.assertTrue(Peer(dict(call=TEST, export_self_only=True)).export_self_only)

    def _keys(self, typ):
        cfg = normalize_routing_cfg(getNew_routing_cfg())
        cfg.update(enabled=True, node_call=POPT, alias='POPT')
        cfg['links'] = [dict(getNew_link_cfg(), call=TEST, typ=typ, port_id=2, export_self_only=True,
                             transit_self_only=True)]
        return {p.key for p in validate(cfg, ports={2})}

    def test_check_hint_for_local_types(self):
        self.assertIn('rt_val_export_self_only_local', self._keys('L'))
        self.assertIn('rt_val_export_self_only_local', self._keys('L+'))
        self.assertNotIn('rt_val_export_self_only_local', self._keys('I'))
        self.assertIn('rt_val_transit_self_only_local', self._keys('L'))
        self.assertNotIn('rt_val_transit_self_only_local', self._keys('I'))

    def test_lock_marks(self):
        entries = collect([Peer(dict(call=TEST, typ=INP, export_self_only=True)), Peer(dict(call=LIVE, typ=INP))])
        self.assertEqual([(e['kind'], e['other'], e.get('self_only')) for e in entries],
                         [('export', TEST, True)])
        links = summarize(entries)['links']
        self.assertEqual(codes(links[TEST]), 'E>')
        self.assertNotIn(LIVE, links)
        entries = collect([Peer(dict(call=TEST, typ=INP, transit_self_only=True))])
        self.assertEqual([(e['kind'], e['link'], e['other'], e['both']) for e in entries],
                         [('transit', TEST, '*', True)])
        self.assertEqual(codes(summarize(entries)['links'][TEST]), 'T')


if __name__ == '__main__':
    unittest.main()
