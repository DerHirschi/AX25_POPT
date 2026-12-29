import cli  # noqa: F401  (import order: avoids circular imports)
""" Audit 122 rest (KOORDINATION>GUI-261, AUDIT_BLOCKIERENDE_ABFRAGEN_R79): the B2 place - with the routing tab of
the side frame shown every tasker round waited for routing.status (one round trip per round in the remote GUI; the
command aprs.tracer_send named there runs only on its SEND button). Now asked without waiting, one question on its
way at most, the answer shows when it came; a failed one: the next round asks again, the view stays. A2 (one
'ports' query per port in the new connection window) is checked by test_arch_no_blocking_query_in_loops.
Real LocalClient and collector (tests/round_world), the frame by __new__, Tk-free. Counter-check: on the base
every round waited. Calls MD<n>xxx. """
import os
import unittest
from unittest import mock

from gui.guiMain.frames import guiMain_TabbedSideFrame as sf
from round_world import RoundWorld

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..')
SNAP = {'parts': ['status'], 'status': {'enabled': True, 'node_call': 'MD1XYZ'}}


class TestRoutingTab(unittest.TestCase):
    def setUp(self):
        self.world = RoundWorld(self, {'routing.status': lambda core: dict(SNAP)})
        side = sf.SideTabbedFrame.__new__(sf.SideTabbedFrame)
        side._root_class = self.world.main
        side._routing_status = mock.Mock()
        self.side = side

    def test_rounds_never_wait_one_on_its_way(self):
        for _ in range(5):
            self.assertFalse(self.side._update_routing_status())
        self.side._routing_status.update_snapshot.assert_not_called()
        self.assertTrue(self.world.settle())
        self.side._routing_status.update_snapshot.assert_called_once_with(SNAP)
        self.assertEqual((self.world.waited, self.world.sent), ([], ['routing.status']))
        self.side._update_routing_status()                      # answered: the next round asks again
        self.assertEqual(self.world.sent, ['routing.status'] * 2)

    def test_failed_keeps_the_view_next_round_asks(self):
        with mock.patch.object(sf, 'core_query_async', lambda owner, name, done, **a: done(False, 'x', None) or 4):
            self.side._update_routing_status()
        self.side._routing_status.update_snapshot.assert_not_called()
        self.side._update_routing_status()
        self.assertTrue(self.world.settle())
        self.side._routing_status.update_snapshot.assert_called_once_with(SNAP)
        self.assertEqual(self.world.waited, [])


class TestTracerOnlyOnTheButton(unittest.TestCase):
    def test_tracer_send_only_in_its_button_handler(self):
        with open(os.path.join(ROOT, 'gui', 'guiMain', 'frames', 'guiMain_TabbedSideFrame.py'), encoding='utf-8') as f:
            src = f.read()
        self.assertEqual(src.count("'aprs.tracer_send'"), 1)
        self.assertIn("command=self._tracer_send\n", src)          # the bound method, not a call


if __name__ == '__main__':
    unittest.main()
