"""
Live log 2.127.88 (KOORDINATION R71): _routing_task held the core thread 2.5 s and the overload line could only
name the task afterwards. core/diag/stall_watch reports a task that runs STALL_S or longer while it still runs,
with the stack of the core thread (paths relative to the program folder).
"""
import os
import threading
import time
import unittest
from unittest import mock

import cli  # noqa: F401  # Must be imported before UserDB/cfg to avoid circular imports.
from cfg import log_helpers
from core.core_tasker import PoPTCoreTasker
from core.diag import stall_watch as W


def hangs_here(gate):
    gate.wait(5.0)


class TestStallWatch(unittest.TestCase):
    def setUp(self):
        log_helpers._THROTTLE.reset()

    def test_names_the_line_it_hangs_in(self):
        now = [100.0]
        watch = W.StallWatch(stall_s=1.5, clock=lambda: now[0])
        watch._stop.set()                       # no thread: check() by hand
        gate, ready = threading.Event(), threading.Event()

        def task():
            watch.begin('_routing_task')
            ready.set()
            hangs_here(gate)
            watch.end()
        th = threading.Thread(target=task)
        th.start()
        other = threading.Thread(target=gate.wait, args=(5.0,), name='OtherWorker')
        other.start()
        self.addCleanup(other.join, 5)
        self.addCleanup(th.join, 5)
        self.addCleanup(gate.set)
        self.assertTrue(ready.wait(2))
        time.sleep(0.05)
        now[0] += 1.0
        self.assertFalse(watch.check())         # under STALL_S: nothing
        now[0] += 1.0
        with self.assertLogs('PoPT', 'WARNING') as cm:
            self.assertTrue(watch.check())
        text = '\n'.join(cm.output)
        self.assertIn('_routing_task runs for 2.0 s', text)
        self.assertIn('hangs_here', text)
        self.assertIn('tests/test_core_stall_watch_r71.py', text)
        self.assertIn('other threads:', text)
        self.assertIn('[OtherWorker]', text)            # BBS>CORE-24: every other thread too
        self.assertIn('full GC in this task', text)
        self.assertNotIn(W._ROOT + os.sep, text)
        self.assertFalse(watch.check())         # once per task run
        gate.set()
        th.join(5)
        self.assertIsNone(watch._task)
        self.assertFalse(watch.check())

    def test_gc_clock(self):
        clock = W.GcClock()
        clock('start', {'generation': 1})
        clock('stop', {'generation': 1})
        self.assertEqual(clock.count, 0)            # only full collections
        clock('start', {'generation': 2})
        time.sleep(0.02)
        clock('stop', {'generation': 2})
        self.assertEqual(clock.count, 1)
        self.assertGreater(clock.last, 0.01)
        import gc
        W._install_gc_clock()
        W._install_gc_clock()
        self.assertEqual(gc.callbacks.count(W.GC), 1)
        before = W.GC.count
        gc.collect()
        self.assertEqual(W.GC.count, before + 1)

    def test_slow_gc_is_logged(self):
        """ KOORDINATION: a collection of 0.5 s or more is logged with generation and time, throttled """
        clock = W.GcClock(slow_s=0.05)
        clock('start', {'generation': 0})
        clock('stop', {'generation': 0, 'collected': 3})
        with self.assertLogs('PoPT', 'WARNING') as cm:
            clock('start', {'generation': 1})
            time.sleep(0.07)
            clock('stop', {'generation': 1, 'collected': 5, 'uncollectable': 0})
            clock('start', {'generation': 1})
            time.sleep(0.07)
            clock('stop', {'generation': 1, 'collected': 5, 'uncollectable': 0})
        self.assertEqual(len(cm.output), 1)                 # throttled
        self.assertIn('generation 1 took', cm.output[0])

    def test_quick_gc_not_logged(self):
        from unittest import mock
        clock = W.GcClock(slow_s=0.5)
        with mock.patch.object(W.logger, 'log') as log, mock.patch.object(W.logger, 'warning') as warn:
            clock('start', {'generation': 2})
            clock('stop', {'generation': 2, 'collected': 1})
        log.assert_not_called()
        warn.assert_not_called()
        self.assertEqual(clock.count, 1)

    def test_throttled_per_task_name(self):
        now = [0.0]
        watch = W.StallWatch(stall_s=1.0, clock=lambda: now[0])
        watch._stop.set()
        with self.assertLogs('PoPT', 'WARNING'):
            for _ in range(3):
                watch.begin('_bbs_task')
                now[0] += 2.0
                watch.check()
                watch.end()
        self.assertEqual(watch.reports, 3)      # seen three times, logged once in REPORT_EVERY_S

    def test_tasker_reports_a_slow_task_while_it_runs(self):
        """ the real thread, in the tasker's _run_timed """
        tasker = PoPTCoreTasker.__new__(PoPTCoreTasker)
        tasker._slowest = (0.0, '')
        tasker._stall = W.StallWatch(stall_s=0.1, check_s=0.02)
        self.addCleanup(tasker._stall.stop)

        def _slow_core_step():
            time.sleep(0.4)
        with self.assertLogs('PoPT', 'WARNING') as cm:
            tasker._run_timed(_slow_core_step)
        self.assertIn('_slow_core_step', '\n'.join(cm.output))
        self.assertEqual(tasker._slowest[1], task_name_of(_slow_core_step))
        self.assertIsNone(tasker._stall._task)

    def test_quick_task_no_report(self):
        tasker = PoPTCoreTasker.__new__(PoPTCoreTasker)
        tasker._slowest = (0.0, '')
        tasker._stall = W.StallWatch(stall_s=0.5, check_s=0.02)
        self.addCleanup(tasker._stall.stop)
        tasker._run_timed(lambda: time.sleep(0.05))
        time.sleep(0.1)
        self.assertEqual(tasker._stall.reports, 0)

    def test_stop_ends_the_watch(self):
        tasker = PoPTCoreTasker.__new__(PoPTCoreTasker)
        tasker._slowest = (0.0, '')
        tasker._tasker_th = None
        tasker._run_timed(lambda: None)         # made at the first task
        watch = tasker._stall
        self.assertTrue(watch._thread.is_alive())
        tasker.stop()
        self.assertFalse(watch._thread.is_alive())
        self.assertTrue(tasker._stall_off)


    def test_stop_while_the_thread_starts(self):
        """ KOORDINATION (R72 full run): SIGTERM right after the start - stop() in another thread while begin() makes
        the watch thread; join must not meet a thread made but not started (RuntimeError) """
        watch = W.StallWatch()
        made, go = threading.Event(), threading.Event()
        real = threading.Thread

        class SlowStart(real):
            def start(self):
                made.set()
                go.wait(2.0)                    # stop() comes now, between making and starting
                super().start()

        errors = []
        with mock.patch.object(W.threading, 'Thread', SlowStart):
            starter = real(target=lambda: watch.begin('t'))
            starter.start()
            self.assertTrue(made.wait(2.0))
            stopper = real(target=lambda: self._call(watch.stop, errors))
            stopper.start()
            time.sleep(0.05)
            go.set()
            starter.join(2.0)
            stopper.join(2.0)
        self.assertEqual(errors, [])
        self.assertFalse(stopper.is_alive())
        watch._thread.join(2.0)
        self.assertFalse(watch._thread.is_alive())       # the stop is set: the watch ends at once

    def test_stop_before_any_task(self):
        watch = W.StallWatch()
        watch.stop()
        watch.begin('t')                                  # after stop: no thread any more
        self.assertIsNone(watch._thread)

    @staticmethod
    def _call(fnc, errors):
        try:
            fnc()
        except Exception as ex:     # noqa: BLE001  collected for the assert
            errors.append(ex)


def task_name_of(fnc):
    from core.core_tasker import task_name
    return task_name(fnc)


if __name__ == '__main__':
    unittest.main()
