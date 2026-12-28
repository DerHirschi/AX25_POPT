"""DEV-Core TB-FG-3 (WEB>CORE-22): a fast UI job wakes the core tasker (no GUI).

Before, the own tasker thread slept a fixed 0.25 s after each round, and a query or command from another thread
(GUI listener, remote GUI) waited for the next round: about 250 ms on every job, also on loopback. Now
JobRunner.submit calls on_fast -> PoPTCoreTasker.wake_ui, the pause runs ui_task at once and then waits out the
rest of the pause. Checked: the latency before / after, the full rounds keep their beat under a flood of jobs
(not starved, never run twice in a row), stop() leaves the pause at once."""
import statistics
import threading
import time
import unittest

import cli  # noqa: F401  (import order: avoids circular imports)
from core import core_tasker as ct
from core.core_tasker import PoPTCoreTasker
from core.ui_port.jobs import JobRunner


class _Handler:
    def __init__(self):
        self.is_running = True
        self.ui_jobs = JobRunner()
        self.ui_task_runs = 0
        self.ui_task_threads = set()

    def ui_task(self):
        self.ui_task_runs += 1
        self.ui_task_threads.add(threading.current_thread().name)
        self.ui_jobs.run_fast()


class _Tasker(PoPTCoreTasker):
    """ the real loop and pause; the timed tasks only count the full rounds """
    def __init__(self, handler, wake=True):
        self.full_rounds = []
        self._wake_on = wake
        super().__init__(handler, gui_app=False)

    def _init_PH_tasker(self):
        if not self._wake_on:
            self._popt_handler.ui_jobs.on_fast = None       # the old behaviour: no wake-up
        super()._init_PH_tasker()

    def _prio_task(self):
        self.full_rounds.append(time.monotonic())
        self._run_task(self._popt_handler.ui_task)

    def _05sec_task(self):
        pass

    _1sec_task = _2sec_task = _10sec_task = _30sec_task = _05sec_task


def _latency(handler, n=12):
    """ seconds from submit to the job's run, n jobs at random points of the pause """
    out = []
    for i in range(n):
        time.sleep(0.03 + (i * 0.017) % 0.2)
        done = threading.Event()
        t0 = time.monotonic()
        handler.ui_jobs.submit(f'lat{i}', done.set, notify=False)
        if not done.wait(2.0):
            raise AssertionError('job not run within 2 s')
        out.append(time.monotonic() - t0)
    return out


class Wake(unittest.TestCase):
    def start(self, wake=True):
        handler = _Handler()
        tasker = _Tasker(handler, wake)
        self.addCleanup(self.stop, handler, tasker)
        time.sleep(0.05)
        return handler, tasker

    @staticmethod
    def stop(handler, tasker):
        handler.is_running = False
        tasker.stop(timeout=2)

    def test_latency_before_and_after(self):
        handler, _t = self.start(wake=False)
        before = _latency(handler)
        self.stop(handler, _t)
        handler, tasker = self.start(wake=True)
        after = _latency(handler)
        print(f'\nTB-FG-3 job latency: before median {statistics.median(before) * 1000:.0f} ms '
              f'max {max(before) * 1000:.0f} ms; after median {statistics.median(after) * 1000:.1f} ms '
              f'max {max(after) * 1000:.1f} ms')
        self.assertGreater(statistics.median(before), 0.05)          # the old pause: on average ~125 ms
        self.assertLess(statistics.median(after), 0.03)
        self.assertLess(max(after), 0.1)
        self.assertGreater(tasker.ui_wake_rounds, 0)
        self.assertEqual(handler.ui_task_threads, {'core_tasker'})   # always on the tasker thread

    def test_full_rounds_keep_their_beat_under_a_flood(self):
        handler, tasker = self.start()
        stop = threading.Event()

        def flood():
            i = 0
            while not stop.is_set():
                handler.ui_jobs.submit(f'f{i}', lambda: None, notify=False)
                i += 1
                time.sleep(0.001)
        th = threading.Thread(target=flood, daemon=True)
        th.start()
        t0, n0 = time.monotonic(), len(tasker.full_rounds)
        time.sleep(1.5)
        stop.set()
        th.join()
        rounds = tasker.full_rounds[n0:]
        took = time.monotonic() - t0
        # one round per pause as without jobs (1.5 s / 0.25 s = 6), not starved, not more often
        self.assertGreaterEqual(len(rounds), int(took / ct.ROUND_PAUSE_S) - 2)
        self.assertLessEqual(len(rounds), int(took / ct.ROUND_PAUSE_S) + 1)
        gaps = [b - a for a, b in zip(rounds, rounds[1:])]
        self.assertGreater(min(gaps), ct.ROUND_PAUSE_S * 0.8)
        self.assertLess(max(gaps), ct.ROUND_PAUSE_S * 2)
        # bounded UI rounds per pause
        self.assertLessEqual(tasker.ui_wake_rounds, (len(rounds) + 1) * ct.UI_WAKES_PER_PAUSE)

    def test_no_wake_without_jobs(self):
        _h, tasker = self.start()
        time.sleep(0.6)
        self.assertEqual(tasker.ui_wake_rounds, 0)

    def test_stop_leaves_the_pause_at_once(self):
        handler, tasker = self.start()
        time.sleep(0.02)
        handler.is_running = False
        t0 = time.monotonic()
        self.assertTrue(tasker.stop(timeout=2))
        self.assertLess(time.monotonic() - t0, 0.15)
        runs = handler.ui_task_runs
        handler.ui_jobs.submit('late', lambda: None, notify=False)
        time.sleep(0.05)
        self.assertEqual(handler.ui_task_runs, runs)                 # nothing runs after the stop


class WakeHook(unittest.TestCase):
    def test_submit_calls_on_fast_only_for_fast_jobs(self):
        jobs, calls = JobRunner(), []
        jobs.on_fast = lambda: calls.append(1)
        jobs.submit('a', lambda: None, notify=False)
        self.assertEqual(calls, [1])
        jobs.submit('b', lambda: None, notify=False, lane='net')
        self.assertEqual(calls, [1, 1])
        jobs.submit('s', lambda: None, slow=True, notify=False)
        self.assertEqual(calls, [1, 1])                              # slow: its own worker thread
        jobs.submit('a', lambda: None, notify=False)                 # refused (same name waits): no wake
        self.assertEqual(calls, [1, 1])

    def test_a_failing_hook_keeps_the_job(self):
        jobs = JobRunner()

        def bad():
            raise RuntimeError('x')
        jobs.on_fast = bad
        with self.assertLogs('PoPT', 'WARNING'):
            self.assertGreater(jobs.submit('a', lambda: None, notify=False), 0)
        self.assertEqual(jobs.run_fast(), 1)

    def test_gui_tasker_sets_no_hook(self):
        h = _Handler()
        PoPTCoreTasker(h, gui_app=True)
        self.assertIsNone(h.ui_jobs.on_fast)


if __name__ == '__main__':
    unittest.main()
