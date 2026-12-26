import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""PRIO 98 (200 ms bar, R67, KOORDINATION): the DAMA window reads dama.ports and mh.dama_masters every TICK - the
smoke at 200 ms waited 16 times for each. Now the open waits once, later rounds show the last answer and ask
again over query_async (gui/guiMain/ui_round.RoundQuery); a refused round is logged once and shown as empty.
Real LocalClient and collector (tests/round_world); Tk-free. Counter-check: on the base every round waited."""
import unittest
from unittest import mock

from gui.dama.window import DamaDiagWin
from gui.guiToplevelBase import PoPTToplevel
from log_assert import assert_no_logs
from round_world import RoundWorld


def _win(world):
    win = DamaDiagWin.__new__(DamaDiagWin)
    win._ui, win._owner, win._failed, win._rounds = world.main.ui_client, world.main, set(), {}
    return win


class TestDamaRounds(unittest.TestCase):
    def setUp(self):
        self.ports = [{'port_id': 1, 'name': 'AXIP', 'slave': None, 'master': None}]
        self.world = RoundWorld(self, {'dama.ports': lambda core: list(self.ports),
                                       'mh.dama_masters': lambda core: {1: ['MD2ABC']}})
        self.win = _win(self.world)

    def test_one_wait_per_open_then_rounds(self):
        with assert_no_logs(self, 'PoPT', 'WARNING'):
            self.assertEqual(self.win._snapshots(), [(1, 'AXIP', None, None)])
            self.win._mh_masters()
            self.ports.append({'port_id': 2, 'name': 'KISS', 'slave': None, 'master': None})
            for _ in range(4):
                self.win._snapshots()
                self.win._mh_masters()
                self.assertTrue(self.world.settle())
        self.assertEqual(sorted(self.world.waited), ['dama.ports', 'mh.dama_masters'])
        self.assertEqual(len(self.world.sent), 8)
        self.assertEqual([p for p, *_r in self.win._snapshots()], [1, 2])      # the rounds bring the new ports

    def test_refused_round_empty_logged_once(self):
        self.win._snapshots()
        from core.ui_port import queries

        def refuse(core):
            raise PermissionError('not for you')
        queries.QUERIES['dama.ports'].fnc = refuse
        with self.assertLogs('PoPT', 'WARNING') as logs:
            for _ in range(3):
                self.win._snapshots()
                self.world.settle()
        self.assertEqual(self.win._snapshots(), [])
        self.assertEqual(len([r for r in logs.output if 'dama.ports' in r]), 1)

    def test_destroy_closes_the_rounds(self):
        self.win._snapshots()
        self.win._snapshots()
        with mock.patch.object(PoPTToplevel, 'destroy_win'):
            self.win.destroy_win()
        self.assertTrue(self.win._rounds['dama.ports']._closed)
        self.world.settle()

    def test_without_query_async_waits_as_before(self):
        self.win._owner = None
        for _ in range(3):
            self.win._snapshots()
        self.assertEqual((self.world.waited, self.world.sent), (['dama.ports'] * 3, []))


if __name__ == '__main__':
    unittest.main()
