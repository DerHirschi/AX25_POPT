"""
links.*.export_self_only (PoPT): of everything learned over a link only the neighbour itself is
announced on other links. Use: a test node at the live network stays reachable from outside,
the test network behind it stays local (user wish after B-0296).

Simulation (helpers of test_routing_sim): LIVE - POPT - TEST - {BEH1, BEH2}, all INP.
POPT has export_self_only on its link to TEST. Also: what no_transit_with does today (it locks
the link, not the destination: the test node itself is locked as well).
"""
import unittest
from unittest import mock

from ax25.ax25_netrom import codec, netrom_l3
from core.routing.config import normalize_link, normalize_routing_cfg
from core.routing.config import getNew_link_cfg, getNew_routing_cfg
from core.routing.config_check import validate
from core.routing.constants import INP, THENET, LOCAL, DEFAULT_PARAMS, HOST_MASK
from core.routing.locks import collect, summarize, codes
from core.routing.routing_db import Peer
from tests.test_routing_sim import WIRE, ENGINES, FakeSession, make_engine, link, pump, run_seconds

LIVE, POPT, TEST, BEH1, BEH2 = 'MD1LIV', 'MD2POP', 'MD3TST', 'MD4BEH', 'MD5BEH'


class ExportSelfBase(unittest.TestCase):
    self_only = False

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
        self.conn_live, self.conn_popt_live = link(self.live, self.popt)
        link(self.popt, self.test)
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
        self.assertTrue(Peer(dict(call=TEST, export_self_only=True)).export_self_only)

    def _keys(self, typ):
        cfg = normalize_routing_cfg(getNew_routing_cfg())
        cfg.update(enabled=True, node_call=POPT, alias='POPT')
        cfg['links'] = [dict(getNew_link_cfg(), call=TEST, typ=typ, port_id=2, export_self_only=True)]
        return {p.key for p in validate(cfg, ports={2})}

    def test_check_hint_for_local_types(self):
        self.assertIn('rt_val_export_self_only_local', self._keys('L'))
        self.assertIn('rt_val_export_self_only_local', self._keys('L+'))
        self.assertNotIn('rt_val_export_self_only_local', self._keys('I'))

    def test_lock_marks(self):
        entries = collect([Peer(dict(call=TEST, typ=INP, export_self_only=True)), Peer(dict(call=LIVE, typ=INP))])
        self.assertEqual([(e['kind'], e['other'], e.get('self_only')) for e in entries],
                         [('export', TEST, True)])
        links = summarize(entries)['links']
        self.assertEqual(codes(links[TEST]), 'E>')
        self.assertNotIn(LIVE, links)


if __name__ == '__main__':
    unittest.main()
