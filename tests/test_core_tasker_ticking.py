"""DEV-Core: core tasker state and routing wake-up for other threads (DEV-NetRom D6/S1).
is_ticking(): the tasker still runs its rounds; wake_routing(): engine.core_task in the next round."""
import threading
import unittest
from unittest import mock

import cli  # noqa: F401  (import order: avoids circular imports)
from core import core_tasker as ct
from core.core_tasker import PoPTCoreTasker
from core.popt_core import PoPTCore


class _Engine:
    def __init__(self):
        self.runs = 0

    def core_task(self):
        self.runs += 1


class _Handler:
    def __init__(self):
        self.is_running = True
        self.engine = _Engine()

    def get_routing_engine(self):
        return self.engine


def _tasker(handler):
    tasker = PoPTCoreTasker(handler, gui_app=True)      # no own thread
    for name in ('_prio_task', '_05sec_task', '_1sec_task', '_2sec_task', '_30sec_task'):
        setattr(tasker, name, lambda: False)            # only the routing wake-up is under test
    return tasker


class TestTicking(unittest.TestCase):

    def test_not_ticking_before_first_round(self):
        self.assertFalse(_tasker(_Handler()).is_ticking())

    def test_ticking_after_round(self):
        tasker = _tasker(_Handler())
        tasker.popt_core_task()
        self.assertTrue(tasker.is_ticking())

    def test_not_ticking_when_rounds_stop(self):
        tasker = _tasker(_Handler())
        with mock.patch.object(ct.time, 'monotonic', return_value=100.0):
            tasker.popt_core_task()
        with mock.patch.object(ct.time, 'monotonic', return_value=100.0 + ct.TICK_MAX_AGE + 0.1):
            self.assertFalse(tasker.is_ticking())   # GUI exit: the GUI loop no longer drives the core
        with mock.patch.object(ct.time, 'monotonic', return_value=100.0 + ct.TICK_MAX_AGE - 0.1):
            self.assertTrue(tasker.is_ticking())

    def test_not_ticking_after_is_running_false(self):
        handler = _Handler()
        tasker = _tasker(handler)
        tasker.popt_core_task()
        handler.is_running = False
        self.assertFalse(tasker.is_ticking())


class TestWakeRouting(unittest.TestCase):

    def test_wake_runs_routing_in_next_round(self):
        handler = _Handler()
        tasker = _tasker(handler)
        tasker.popt_core_task()
        self.assertEqual(handler.engine.runs, 0)
        th = threading.Thread(target=tasker.wake_routing)
        th.start()
        th.join()
        tasker.popt_core_task()
        self.assertEqual(handler.engine.runs, 1)
        tasker.popt_core_task()
        self.assertEqual(handler.engine.runs, 1)    # once per wake-up

    def test_wake_not_run_when_stopped(self):
        handler = _Handler()
        tasker = _tasker(handler)
        tasker.wake_routing()
        handler.is_running = False
        tasker.popt_core_task()
        self.assertEqual(handler.engine.runs, 0)


class TestWakeAndTick(unittest.TestCase):
    """ R32 (DEV-NetRom): a wake-up in a round where the 0.5 s tick is due queued _routing_task twice
    and logged a false 'still queued' warning. A real backlog must still be reported. """

    @staticmethod
    def _tick_due(tasker):
        # the routing part of _05sec_task when the 0.5 s timer is due
        tasker._05sec_task = lambda: tasker._add_task_to_q(tasker._routing_task)

    @staticmethod
    def _dup_warnings(log):
        # L2 (R42): inside a round one summary line 'core_tasker_dup' that names the tasks
        return [c for c in log.call_args_list if c.args[2] == 'core_tasker_dup' and '_routing_task' in c.args[3]]

    def test_wake_with_tick_due_runs_once_without_warning(self):
        handler = _Handler()
        tasker = _tasker(handler)
        self._tick_due(tasker)
        tasker.wake_routing()
        with mock.patch.object(ct, 'log_throttled') as log:
            tasker.popt_core_task()
        self.assertEqual(handler.engine.runs, 1)
        self.assertEqual(self._dup_warnings(log), [])
        self.assertFalse(tasker._routing_wake)

    def test_wake_without_tick_runs_once(self):
        handler = _Handler()
        tasker = _tasker(handler)
        tasker.wake_routing()
        with mock.patch.object(ct, 'log_throttled') as log:
            tasker.popt_core_task()
        self.assertEqual(handler.engine.runs, 1)
        self.assertEqual(self._dup_warnings(log), [])

    def test_task_left_from_overload_still_warns(self):
        """ a routing task still waiting from an overloaded round: the tick reports it, wake-up or not """
        handler = _Handler()
        tasker = _tasker(handler)
        tasker._tasker_q.buffer_write(tasker._routing_task)       # left over from the round before
        self._tick_due(tasker)
        tasker.wake_routing()
        with mock.patch.object(ct, 'log_throttled') as log:
            tasker.popt_core_task()
        self.assertEqual(len(self._dup_warnings(log)), 1)
        self.assertEqual(handler.engine.runs, 1)                 # and it is not queued twice


class TestCoreWrappers(unittest.TestCase):

    def test_without_tasker(self):
        core = PoPTCore.__new__(PoPTCore)
        self.assertFalse(core.core_tasker_running())
        core.wake_routing_task()                        # no error during the core start

    def test_with_tasker(self):
        core = PoPTCore.__new__(PoPTCore)
        core._core_tasker = mock.Mock(**{'is_ticking.return_value': True})
        self.assertTrue(core.core_tasker_running())
        core.wake_routing_task()
        core._core_tasker.wake_routing.assert_called_once_with()

    def test_broken_tasker_is_not_running(self):
        core = PoPTCore.__new__(PoPTCore)
        core._core_tasker = mock.Mock(**{'is_ticking.side_effect': RuntimeError('boom')})
        self.assertFalse(core.core_tasker_running())


if __name__ == '__main__':
    unittest.main()


class TestFailingTask(unittest.TestCase):
    """ CLEANUP>CORE-7 M1 (R38): a task that raises must not end the round - the other tasks of the round
    still run, and the log line names the failing task (throttled per task) """

    @staticmethod
    def _exc_logs(log):
        return [c for c in log.call_args_list if isinstance(c.args[2], tuple) and c.args[2][0] == 'core_tasker_exc']

    def test_queued_task_raises_others_run_and_name_logged(self):
        tasker = _tasker(_Handler())
        done = []

        def bad_task():
            raise ValueError('boom')

        tasker._tasker_q.buffer_write(lambda: done.append('before'))
        tasker._tasker_q.buffer_write(bad_task)
        tasker._tasker_q.buffer_write(lambda: done.append('after'))
        with mock.patch.object(ct, 'log_throttled') as log:
            tasker.popt_core_task()
        self.assertEqual(done, ['before', 'after'])
        logs = self._exc_logs(log)
        self.assertEqual(len(logs), 1)
        self.assertIn('bad_task', logs[0].args[2][1])        # throttle key per task
        self.assertIn('bad_task', logs[0].args[3])           # and the name in the text
        self.assertTrue(tasker._tasker_q.is_empty)

    def test_timed_step_raises_later_steps_and_queue_run(self):
        tasker = _tasker(_Handler())
        done = []

        def broken_tick():
            raise AttributeError('no bbs')

        tasker._prio_task = broken_tick
        tasker._30sec_task = lambda: done.append('30s')
        tasker._tasker_q.buffer_write(lambda: done.append('queued'))
        with mock.patch.object(ct, 'log_throttled') as log:
            tasker.popt_core_task()
        self.assertEqual(done, ['30s', 'queued'])
        self.assertIn('broken_tick', self._exc_logs(log)[0].args[3])
