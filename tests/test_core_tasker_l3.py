"""
LOGS>CORE-9 (R42): the overload line named the task that happened to run last in the round. Now it names the
slowest task with its time, and the first round after the start (first-time init of the tasks) logs INFO.
"""
import logging
import unittest
from unittest import mock

import cli  # noqa: F401  (import order: avoids circular imports)
from core import core_tasker as ct
from cfg.log_helpers import Throttle
from tests.log_assert import assert_no_logs
from tests.test_core_tasker_l2 import _tasker


class _Clock:
    """ time.monotonic for the tasker: each task advances it by its own cost """
    def __init__(self):
        self.t = 100.0

    def __call__(self):
        return self.t


class TestSlowest(unittest.TestCase):
    def setUp(self):
        p = mock.patch('cfg.log_helpers._THROTTLE', Throttle(interval=60))
        p.start()
        self.addCleanup(p.stop)
        self.clock = _Clock()
        p = mock.patch.object(ct.time, 'monotonic', self.clock)
        p.start()
        self.addCleanup(p.stop)

    def _costly(self, name, cost):
        def fnc():
            self.clock.t += cost
        fnc.__name__ = fnc.__qualname__ = name
        return fnc

    def _round(self, tasker, costs):
        for name, cost in costs:
            tasker._tasker_q.buffer_write(self._costly(name, cost))
        tasker.popt_core_task()

    def overload_lines(self, cm):
        return [r for r in cm.records if 'overload, loop took' in r.getMessage()]

    def test_names_the_slowest_not_the_last(self):
        tasker = _tasker()
        tasker._rounds = 1                      # not the first round
        with self.assertLogs(ct.logger, 'WARNING') as cm:
            self._round(tasker, [('slow_one', 0.15), ('cheap_a', 0.01), ('cheap_last', 0.06)])
        lines = self.overload_lines(cm)
        self.assertEqual(len(lines), 1, cm.output)
        msg = lines[0].getMessage()
        self.assertEqual(lines[0].levelno, logging.WARNING)
        self.assertIn('slowest=slow_one 0.15 s', msg)
        self.assertNotIn('cheap_last', msg)
        self.assertIn('done=3', msg)
        self.assertIn('loop took 0.22 s', msg)

    def test_slowest_may_be_a_tick_task(self):
        tasker = _tasker()
        tasker._rounds = 5
        tasker._1sec_task = self._costly('_1sec_task', 0.3)
        with self.assertLogs(ct.logger, 'WARNING') as cm:
            tasker.popt_core_task()
        self.assertIn('slowest=_1sec_task 0.3 s', self.overload_lines(cm)[0].getMessage())

    def test_first_round_after_start_is_info(self):
        tasker = _tasker()
        with assert_no_logs(self, ct.logger, 'WARNING'):
            with self.assertLogs(ct.logger, 'INFO') as cm:
                self._round(tasker, [('first_init', 0.5)])
        lines = self.overload_lines(cm)
        self.assertEqual(lines[0].levelno, logging.INFO)
        self.assertIn('(first round after start)', lines[0].getMessage())
        # the second round warns at once: the INFO line did not use up the throttle
        with self.assertLogs(ct.logger, 'WARNING') as cm:
            self._round(tasker, [('second', 0.5)])
        self.assertIn('slowest=second', self.overload_lines(cm)[0].getMessage())

    def test_slowest_starts_fresh_each_round(self):
        tasker = _tasker()
        tasker._rounds = 1
        with self.assertLogs(ct.logger, 'WARNING'):
            self._round(tasker, [('big', 0.4)])
        with mock.patch('cfg.log_helpers._THROTTLE', Throttle(interval=60)):
            with self.assertLogs(ct.logger, 'WARNING') as cm:
                self._round(tasker, [('small', 0.12), ('smaller', 0.1)])
        self.assertIn('slowest=small 0.12 s', self.overload_lines(cm)[0].getMessage())

    def test_no_line_without_overload(self):
        tasker = _tasker()
        tasker._rounds = 1
        with assert_no_logs(self, ct.logger, 'INFO'):
            self._round(tasker, [('a', 0.05), ('b', 0.05)])
        self.assertEqual(tasker._slowest[1], 'a')

    def test_failing_task_still_timed(self):
        tasker = _tasker()
        tasker._rounds = 1

        def bad():
            self.clock.t += 0.3
            raise RuntimeError('x')
        with self.assertLogs(ct.logger, 'WARNING') as cm:
            tasker._tasker_q.buffer_write(bad)
            tasker.popt_core_task()
        self.assertTrue(any('slowest=' in m and 'bad' in m for m in cm.output), cm.output)


if __name__ == '__main__':
    unittest.main()
