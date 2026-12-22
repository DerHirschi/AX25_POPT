"""GUI tasker queues move every round, also when the round's timed tasks used up the budget (DEV-GUI).

Smoke 'v3 prio70 k1' failed on loaded hosts (GUI-2>GUI-25): the budget GUI_TASKER_Q_RUNTIME counts from the
start of the round, so slow timed tasks left nothing for the queues - a queued task waited many rounds.
Now each queue runs at least one task a round; the budget still limits the rest. No Tk (mock main window).
"""
import time
import unittest

from cfg.constant import GUI_TASKER_Q_RUNTIME
from tests.test_gui_tasker_survives import make_tasker


class TestQueueProgress(unittest.TestCase):
    def setUp(self):
        self.tasker, _root = make_tasker()
        self.ran = []
        for name in ('p1', 'p2'):
            self.tasker.add_tasker_q(lambda n=name: self.ran.append(n))
        for name in ('n1', 'n2'):
            self.tasker.add_tasker_q(lambda n=name: self.ran.append(n), prio=False)

    def test_budget_used_up_one_task_of_each_queue_runs(self):
        late = time.time() - 10 * GUI_TASKER_Q_RUNTIME         # the round started long ago
        self.assertTrue(self.tasker._tasker_queue(late))
        self.assertEqual(self.ran, ['p1', 'n1'])
        self.tasker._tasker_queue(late)
        self.assertEqual(self.ran, ['p1', 'n1', 'p2', 'n2'])
        self.assertFalse(self.tasker._tasker_queue(late))        # empty: nothing to do

    def test_with_budget_all_run_in_order(self):
        self.tasker._tasker_queue(time.time())
        self.assertEqual(self.ran, ['p1', 'p2', 'n1', 'n2'])

    def test_counter_check_budget_still_limits(self):
        for i in range(50):
            self.tasker.add_tasker_q(lambda i=i: (self.ran.append(i), time.sleep(GUI_TASKER_Q_RUNTIME / 4)))
        t0 = time.time()
        self.tasker._tasker_queue(t0)
        self.assertLess(time.time() - t0, GUI_TASKER_Q_RUNTIME * 2.5)
        self.assertLess(len(self.ran), 20)


if __name__ == '__main__':
    unittest.main()
