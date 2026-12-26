import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""PRIO 98 (200 ms bar, R67, KOORDINATION): the planner window reads sched.plan in every round (tasker) - the
smoke at 200 ms waited 15 times. Now the open waits once, later rounds show the last answer and ask again over
query_async (gui/guiMain/ui_round.RoundQuery); an answer with a new generation (a command's effect) is drawn when
it came. Real LocalClient and collector (tests/round_world); Tk-free. Counter-check: on the base every round
waited."""
import unittest
from unittest import mock

from gui.guiToplevelBase import PoPTToplevel
from gui.planner.window import NO_PLAN, PlannerWin
from log_assert import assert_no_logs
from round_world import RoundWorld


def _win(world):
    win = PlannerWin.__new__(PlannerWin)
    win._gui_root, win._gen = world.main, None
    win.winfo_exists = lambda: True
    win.drawn = []
    win.refresh = lambda plan=None: (win.drawn.append(plan), setattr(win, '_gen', (plan or {}).get('generation')))
    win._plan_round = win._plan_query()
    return win


class TestPlannerRounds(unittest.TestCase):
    def setUp(self):
        self.plan = {'available': True, 'running': True, 'generation': 1, 'entries': []}
        self.world = RoundWorld(self, {'sched.plan': lambda core: dict(self.plan)})
        self.win = _win(self.world)

    def test_one_wait_per_open_then_rounds(self):
        with assert_no_logs(self, 'PoPT', 'WARNING'):
            self.assertEqual(self.win.plan()['generation'], 1)
            self.win._gen = 1
            for _ in range(3):
                self.win.plan()
                self.assertTrue(self.world.settle())
            self.assertEqual(self.win.drawn, [])              # same generation: the tasker draws it in its time
            self.plan['generation'] = 2
            self.win.plan()
            self.assertTrue(self.world.settle())
        self.assertEqual((self.world.waited, len(self.world.sent)), (['sched.plan'], 4))
        self.assertEqual([p['generation'] for p in self.win.drawn], [2])     # a new plan drawn when it came

    def test_failed_round_no_plan(self):
        self.win.plan()
        from core.ui_port import queries

        def refuse(core):
            raise PermissionError('not for you')
        queries.QUERIES['sched.plan'].fnc = refuse
        self.win.plan()
        self.world.settle()
        self.assertEqual(self.win.plan(), dict(NO_PLAN))
        self.assertEqual(self.win.drawn, [])

    def test_destroy_closes_the_round(self):
        self.win.plan()
        self.win.plan()
        with mock.patch.object(PoPTToplevel, 'destroy_win'):
            self.win.destroy_win()
        self.world.settle()
        self.assertTrue(self.win._plan_round._closed)
        self.assertEqual(self.win.drawn, [])


if __name__ == '__main__':
    unittest.main()
