"""
LOGS>CORE-6 L2 (R42): after an overloaded round the next round found many of its tasks still queued and
logged one 'still queued' WARNING per task. Now one summary line per round (throttled), and the tick
timers and the round measure use time.monotonic (a wall clock step neither stops nor floods the ticks).
"""
import unittest
from unittest import mock

import cli  # noqa: F401  (import order: avoids circular imports)
from core import core_tasker as ct
from core.core_tasker import PoPTCoreTasker
from cfg.log_helpers import Throttle


class _Handler:
    is_running = True


def _task(name):
    def fnc():
        pass
    fnc.__name__ = fnc.__qualname__ = name
    return fnc


def _tasker():
    tasker = PoPTCoreTasker(_Handler(), gui_app=True)      # no own thread
    for name in ('_prio_task', '_05sec_task', '_1sec_task', '_2sec_task', '_30sec_task'):
        setattr(tasker, name, lambda: False)
    return tasker


class TestSummary(unittest.TestCase):
    def setUp(self):
        p = mock.patch('cfg.log_helpers._THROTTLE', Throttle(interval=60))
        p.start()
        self.addCleanup(p.stop)

    def _round_with_leftovers(self, tasker, names, overloaded=True):
        tasks = [_task(n) for n in names]
        for t in tasks:
            tasker._tasker_q.buffer_write(t)          # left over from the round before
        tasker._overloaded = overloaded

        def tick():
            for t in tasks:
                tasker._add_task_to_q(t)
        tasker._1sec_task = tick
        return tasks

    def test_one_line_for_all_tasks(self):
        tasker = _tasker()
        names = [f'task_{i}' for i in range(12)]
        self._round_with_leftovers(tasker, names)
        with self.assertLogs(ct.logger, 'WARNING') as cm:
            tasker._tasker_q.buffer_write = mock.Mock(wraps=tasker._tasker_q.buffer_write)
            tasker.popt_core_task()
        dup = [m for m in cm.output if 'task(s) still queued' in m]
        self.assertEqual(len(dup), 1, cm.output)
        self.assertIn('12 task(s) still queued after an overloaded round', dup[0])
        self.assertIn('task_0', dup[0])
        self.assertIn('(+4)', dup[0])                      # DUP_NAMES_SHOWN = 8
        tasker._tasker_q.buffer_write.assert_not_called()   # nothing queued twice

    def test_outside_a_round_per_task_as_before(self):
        tasker = _tasker()
        self._round_with_leftovers(tasker, ['task_a', 'task_b'], overloaded=False)
        with mock.patch.object(ct, 'log_throttled') as log:
            tasker._1sec_task()                             # e.g. a direct add from another place
        keys = [c.args[2] for c in log.call_args_list]
        self.assertEqual(keys, [('core_tasker_dup', 'task_a'), ('core_tasker_dup', 'task_b')])

    def test_without_overload_no_overload_words(self):
        tasker = _tasker()
        self._round_with_leftovers(tasker, ['task_a', 'task_b'], overloaded=False)
        with mock.patch.object(ct, 'log_throttled') as log:
            tasker.popt_core_task()
        msgs = [c.args[3] for c in log.call_args_list if c.args[2] == 'core_tasker_dup']
        self.assertEqual(len(msgs), 1)
        self.assertNotIn('overloaded', msgs[0])
        self.assertIn('task_a, task_b', msgs[0])

    def test_throttled_over_rounds(self):
        tasker = _tasker()
        tasks = self._round_with_leftovers(tasker, ['task_a'])
        with self.assertLogs(ct.logger, 'WARNING') as cm:
            for _ in range(5):
                tasker.popt_core_task()                     # runs task_a, the tick adds it again
                tasker._tasker_q.buffer_write(tasks[0])     # and it is left over once more
        lines = [m for m in cm.output if 'still queued' in m]
        self.assertEqual(len(lines), 1, cm.output)

    def test_round_state_reset_after_failing_step(self):
        tasker = _tasker()

        def broken():
            raise RuntimeError('boom')
        tasker._05sec_task = broken
        with mock.patch.object(ct, 'log_throttled'):
            tasker.popt_core_task()
        self.assertIsNone(tasker._dup_round)              # later adds log per task again


class TestMonotonic(unittest.TestCase):
    def test_wall_clock_step_does_not_stop_ticks(self):
        tasker = PoPTCoreTasker(mock.Mock(is_running=True), gui_app=True)
        tasker._task_timer_1sec = 0.0
        with mock.patch.object(ct.time, 'time', return_value=-1e9), \
                mock.patch.object(tasker, '_add_task_to_q'):
            self.assertTrue(tasker._1sec_task())          # clock set back a long way: tick still due
        self.assertGreater(tasker._task_timer_1sec, 0.0)

    def test_round_measure_is_monotonic(self):
        tasker = _tasker()
        seq = iter([10.0, 10.0, 10.0, 10.0, 10.0, 10.0])
        with mock.patch.object(ct.time, 'time', side_effect=AssertionError('wall clock in the round')), \
                mock.patch.object(ct.time, 'monotonic', side_effect=lambda: next(seq, 10.0)):
            tasker.popt_core_task()

    def test_no_wall_clock_in_tick_timers(self):
        import inspect
        src = inspect.getsource(PoPTCoreTasker)
        for n in ('05sec', '1sec', '2sec', '30sec'):
            self.assertNotIn(f'self._task_timer_{n} = time.time()', src)
            self.assertNotIn(f'time.time() > self._task_timer_{n}', src)


if __name__ == '__main__':
    unittest.main()
