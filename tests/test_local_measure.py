"""L+ (LOCAL_M) link test like TNN (test connect every MESSTIME)."""
import unittest

from core.routing.constants import LOCAL_M, MESSTIME, DEFAULT_PARAMS, HOST_MASK
from core.routing.engine import RoutingEngine
from core.routing.routing_db import Peer


class TestLocalMeasure(unittest.TestCase):
    def setUp(self):
        eng = RoutingEngine(popt_handler=None)
        eng.enabled = True
        eng.node_call = 'MD1TES'
        eng.alias = 'POPTNO'
        eng.params = dict(DEFAULT_PARAMS)
        self.t = 1000
        eng.tic10 = lambda: self.t
        self.peer = Peer(dict(call='EXT1', alias='EXT', port_id=0, typ=LOCAL_M))
        eng.db.set_peers([self.peer])
        eng.links.setup_static_routes()
        self.e = eng

    def _requests(self, action):
        return [obj for act, obj in self.e.links._requests if act == action]

    def _measure(self, status, rtt_ticks=5):
        self.e.lplus.tick()
        self.assertEqual(self._requests('measure'), [self.peer])
        self.e.links._requests.clear()
        self.e.lplus.event(self.peer, 'CONN', 'connecting')
        self.t += rtt_ticks
        self.e.lplus.event(self.peer, 'CONN', status)

    def test_no_simulated_route(self):
        self.assertIsNone(self.e.db.iscall('EXT1', HOST_MASK)[1])
        self.assertEqual(self.peer.quality, 0)

    def test_ua_gives_route_and_disconnects(self):
        self._measure('up')
        node, peer, quality = self.e.db.iscall('EXT1', HOST_MASK)
        self.assertIs(peer, self.peer)
        self.assertTrue(quality > 0)
        self.assertEqual(node.alias, 'EXT')
        self.assertEqual(self._requests('disconnect_conn'), ['CONN'])
        self.assertEqual(self.peer.rttstart, 0)
        self.assertEqual(self.peer.rtt_time, MESSTIME)

    def test_one_disconnect_per_test_link(self):
        """ live log: the next tick took the test link for a leftover and asked again; the 2nd conn_disco is
        the hard one (state 1 at once, the DISC never went out), the station kept the link until the next SABM """
        self._measure('up')
        for _ in range(3):
            self.e.lplus.tick()
        self.assertEqual(self._requests('disconnect_conn'), ['CONN'])
        self.e.lplus.event(self.peer, 'CONN', 'down')       # the L2 end of the test link
        self.assertIsNone(self.peer.meas_conn)

    def test_busy_counts_as_reachable(self):
        self._measure('busy')
        self.assertIsNotNone(self.e.db.iscall('EXT1', HOST_MASK)[1])
        self.assertEqual(self._requests('disconnect_conn'), [])

    def test_no_answer_kills_route(self):
        self._measure('up')
        self.e.lplus.event(self.peer, 'CONN', 'down')        # our DISC
        self.peer.rtt_time = 0
        self._measure('failed')
        self.assertEqual(self.peer.quality, 0)
        self.assertIsNone(self.e.db.iscall('EXT1', HOST_MASK)[1])

    def test_interval(self):
        self._measure('up')
        self.e.lplus.event(self.peer, 'CONN', 'down')
        self.e.links._requests.clear()
        for _ in range(MESSTIME):
            self.e.lplus.tick()
        self.assertEqual(self._requests('measure'), [])
        self.e.lplus.tick()
        self.assertEqual(self._requests('measure'), [self.peer])

    def test_setup_failure_waits(self):
        self.e.lplus.tick()
        self.e.lplus.event(self.peer, None, 'setup_failed')
        self.assertEqual(self.peer.rttstart, 0)
        self.assertEqual(self.peer.rtt_time, MESSTIME)


if __name__ == '__main__':
    unittest.main()
