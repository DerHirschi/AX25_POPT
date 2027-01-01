import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""PRIO 98 (200 ms bar, R67, KOORDINATION): the FT manager reads ft.rows every second and ft.paths every 5 s -
the smoke at 200 ms waited 14 times for each. Now no round waits (A15, N165 R83: also not the open's first read):
every round shows the last answer and asks again over query_async (gui/guiMain/ui_round.RoundQuery); the rows of
a round are drawn when they came.
Real LocalClient and collector (tests/round_world); Tk-free. Counter-check: on the base every round waited."""
import unittest
from unittest import mock

from gui.ft.guiFT_Manager import FileTransferManager
from gui.guiToplevelBase import PoPTToplevel
from log_assert import assert_no_logs
from round_world import RoundWorld

ROW = {'key': 'k1', 'dir': 'TX', 'call': 'MD2ABC', 'name': 'a.txt', 'proto': 'YAPP', 'bar': '', 'rest': '',
       'state': 'ft_state_run'}


def _win(world):
    win = FileTransferManager.__new__(FileTransferManager)
    win._owner, win._paths = world.main, {}
    win.winfo_exists = lambda: True
    win.shown = []
    win._show_active = lambda rows: win.shown.append([r['key'] for r in rows or []])
    win._rows_round, win._paths_round = win._round_queries()
    win._ask_bar = mock.Mock()
    return win


class TestFtRounds(unittest.TestCase):
    def setUp(self):
        self.rows = [dict(ROW)]
        self.world = RoundWorld(self, {'ft.rows': lambda core: [dict(r) for r in self.rows],
                                       'ft.paths': lambda core: {'log_file': '/tmp/x.log'}})
        self.win = _win(self.world)

    def test_no_wait_then_rounds(self):
        with assert_no_logs(self, 'PoPT', 'WARNING'):
            self.win._refresh_active()
            self.assertIsNone(self.win._paths_round.get())           # A15: on its way, nothing waited
            self.assertTrue(self.world.settle())
            self.assertEqual(self.win._paths_round.get(), {'log_file': '/tmp/x.log'})
            self.rows.append(dict(ROW, key='k2'))
            for _ in range(3):
                self.win._refresh_active()
                self.win._paths_round.get()
                self.assertTrue(self.world.settle())
        self.assertEqual(self.world.waited, [])
        self.assertEqual(len(self.world.sent), 8)          # the first reads, then one ask per round each
        self.assertEqual(self.win.shown[:2], [[], ['k1']])         # empty at once, the rows when they came
        self.assertIn(['k1', 'k2'], self.win.shown[1:])        # drawn when the round's answer came
        self.assertEqual(self.win._paths, {'log_file': '/tmp/x.log'})

    def test_destroy_closes_the_rounds(self):
        self.win._refresh_active()
        self.win._refresh_active()
        with mock.patch.object(PoPTToplevel, 'destroy_win'):
            self.win.destroy_win()
        n = len(self.win.shown)
        self.world.settle()
        self.assertEqual(len(self.win.shown), n)                # no drawing after the close
        self.assertTrue(self.win._rows_round._closed and self.win._paths_round._closed)


if __name__ == '__main__':
    unittest.main()
