"""PRIO 98 (200 ms bar, R68, WARTESTELLEN_R67 #5): the routing window waited for routing.debug_status (15 times in
the smoke: three reads while the debug tab was built and at every switch), routing.stations (15: nodes tab,
heard tab, node menu) and routing.health (5: once per opening). Now debug_status and stations are kept per window
like routing.ports (QueryCache, A15 R83: no first read waits; debug_status after an own debug_set asked again), routing.health goes over
query_async and has_routing() waits only if its answer is not yet there. Real LocalClient and collector
(tests/round_world); Tk-free. Counter-check: on the base every read waited."""
import unittest
from unittest import mock

from gui.routing.routing_window import RoutingWindow
from log_assert import assert_no_logs
from round_world import RoundWorld


def _win(world):
    win = RoutingWindow.__new__(RoutingWindow)
    win._gui_root, win._ports_cache, win._quit = world.main, None, False
    win._present, win._health_ticket = None, 0
    win._getTabStr = lambda key: key
    win.set_status = mock.Mock()
    return win


class TestRoutingWaits(unittest.TestCase):
    def setUp(self):
        self.debug = {'file': '', 'frames': False}
        self.health = {'present': True}
        self.world = RoundWorld(self, {'routing.debug_status': lambda core: dict(self.debug),
                                       'routing.stations': lambda core: ['MD2XYZ', 'MD1XYZ'],
                                       'routing.health': lambda core: dict(self.health)})
        self.win = _win(self.world)

    def test_debug_status_kept_and_fresh_after_own_change(self):
        with assert_no_logs(self, 'PoPT', 'WARNING'):
            self.debug['file'] = 'old.log'
            self.assertEqual(self.win.debug_status()['file'], '')              # A15: the defaults, asked
            self.assertTrue(self.world.settle())
            for _ in range(4):
                self.assertEqual(self.win.debug_status()['file'], 'old.log')
            self.debug['file'] = 'debug.log'
            self.assertEqual(self.win.debug_status()['file'], 'old.log')       # kept
            self.assertEqual(self.win.debug_status(fresh=True)['file'], '')    # dropped, asked again
            self.assertTrue(self.world.settle())
            self.assertEqual(self.win.debug_status()['file'], 'debug.log')
        self.assertEqual(self.world.waited, [])                                # A15 (N165, R83): never waited
        self.assertEqual(self.world.sent, ['routing.debug_status'] * 2)
        self.assertIn('categories', self.win.debug_status())                   # the defaults stay filled in

    def test_stations_kept(self):
        """ PRP-101 (GUI-269): the first read no longer waits - one query_async, [] until it came, then kept """
        with assert_no_logs(self, 'PoPT', 'WARNING'):
            self.assertEqual(self.win.own_station_calls(), [])
            self.assertTrue(self.world.settle())
            for _ in range(5):
                self.assertEqual(self.win.own_station_calls(), ['MD1XYZ', 'MD2XYZ'])
        self.assertEqual((self.world.waited, self.world.sent), ([], ['routing.stations']))

    def test_health_without_waiting(self):
        with assert_no_logs(self, 'PoPT', 'WARNING'):
            self.win._ask_health()
            self.assertIsNone(self.win._present)
            self.assertTrue(self.world.settle())
            self.assertTrue(self.win.has_routing())
        self.assertEqual((self.world.waited, self.world.sent), ([], ['routing.health']))
        self.win.set_status.assert_not_called()

    def test_no_engine_says_so_when_the_answer_comes(self):
        self.health['present'] = False
        self.win._ask_health()
        self.assertTrue(self.world.settle())
        self.assertFalse(self.win.has_routing())
        self.win.set_status.assert_called_once_with('rt_no_engine', 'down')
        self.assertEqual(self.world.waited, [])

    def test_has_routing_before_the_answer_asks_once(self):
        with assert_no_logs(self, 'PoPT', 'WARNING'):
            self.win._ask_health()
            self.assertTrue(self.win.has_routing())         # needed now: waits, the round on the way is cancelled
            self.world.settle()
            self.assertTrue(self.win.has_routing())
        self.assertEqual(self.world.waited, ['routing.health'])
        self.win.set_status.assert_not_called()

    def test_without_query_async_at_once(self):
        with mock.patch('gui.routing.routing_window.core_query_async', return_value=0):
            self.win._ask_health()
        self.assertTrue(self.win._present)
        self.assertEqual(self.world.waited, ['routing.health'])


if __name__ == '__main__':
    unittest.main()
