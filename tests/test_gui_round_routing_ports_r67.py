import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""PRIO 98 (200 ms bar, R67, KOORDINATION): the routing window's tabs and link dialogs read routing.ports
(port_choices) again and again - the smoke at 200 ms waited 21 times. The ports change seldom: kept per window
(gui/guiMain/ui_query_cache.QueryCache) - the first read (A15, N165 R83: without waiting, {} until the answer),
later reads get the kept answer and renew it over query_async after MAX_AGE_S; close() cancels. Real LocalClient and collector (tests/round_world); Tk-free.
Counter-check: on the base every read waited."""
import unittest
from unittest import mock

from gui.guiMain import ui_query_cache
from gui.routing.routing_window import RoutingWindow
from log_assert import assert_no_logs
from round_world import RoundWorld


def _win(world):
    win = RoutingWindow.__new__(RoutingWindow)
    win._gui_root, win._ports_cache = world.main, None
    return win


class TestRoutingPorts(unittest.TestCase):
    def setUp(self):
        self.ports = {'1': ['AXIP', 'AXIP']}
        self.world = RoundWorld(self, {'routing.ports': lambda core: dict(self.ports)})
        self.win = _win(self.world)

    def test_no_wait_then_kept(self):
        with assert_no_logs(self, 'PoPT', 'WARNING'):
            self.assertEqual(self.win.port_choices(), {})               # A15: asked, not waited for
            self.assertTrue(self.world.settle())
            for _ in range(5):
                self.assertEqual(self.win.port_choices(), {1: ('AXIP', 'AXIP')})
        self.assertEqual((self.world.waited, self.world.sent), ([], ['routing.ports']))

    def test_renewed_without_waiting(self):
        self.win.port_choices()
        self.world.settle()
        self.ports['2'] = ['KISS', 'KISS']
        clock = [0.0]
        self.win._ports_cache._clock = lambda: clock[0] + 1e9
        self.assertEqual(self.win.port_choices(), {1: ('AXIP', 'AXIP')})     # the kept one, renewal on the way
        self.assertTrue(self.world.settle())
        self.assertEqual(self.win.port_choices(), {1: ('AXIP', 'AXIP'), 2: ('KISS', 'KISS')})
        self.assertEqual((self.world.waited, self.world.sent), ([], ['routing.ports', 'routing.ports']))

    def test_close_closes_the_cache(self):
        self.win.port_choices()
        with mock.patch.object(ui_query_cache.QueryCache, 'close') as close:
            self.win._quit, self.win.runner = False, mock.Mock()
            self.win._window = mock.Mock()
            try:
                self.win.close()
            except Exception:       # noqa: BLE001 - the rest of close() needs the real window
                pass
        close.assert_called_once()


if __name__ == '__main__':
    unittest.main()
