"""KOORDINATION>GUI-88: opt-in profiling of slow GUI tasker loops (gui/guiMain/tasker_profile.py)."""
import os
import tempfile
import time
import unittest

from gui.guiMain import tasker_profile as tp


def _busy(seconds: float):
    end = time.perf_counter() + seconds
    while time.perf_counter() < end:
        pass


class TestTaskerProfile(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.path = os.path.join(self._dir.name, tp.FILE_NAME)

    def tearDown(self):
        self._dir.cleanup()

    def test_off_without_the_variable(self):
        self.assertIsNone(tp.make(self._dir.name, 0.2, environ={}))
        self.assertIsNone(tp.make(self._dir.name, 0.2, environ={tp.ENV: '0'}))
        self.assertIsNotNone(tp.make(self._dir.name, 0.2, environ={tp.ENV: '1'}))

    def test_only_slow_loops_are_written(self):
        prof = tp.LoopProfiler(self.path, 0.2)
        prof.start()
        self.assertFalse(prof.stop(0.05))                   # fast loop: nothing
        self.assertFalse(os.path.exists(self.path))
        prof.start()
        _busy(0.01)
        self.assertTrue(prof.stop(0.3))                     # slow loop: report with the functions
        with open(self.path, encoding='utf-8') as fh:
            text = fh.read()
        self.assertIn('loop 0.300 s', text)
        self.assertIn('_busy', text)

    def test_report_limit_ends_profiling(self):
        prof = tp.LoopProfiler(self.path, 0.0, max_reports=2)
        for _ in range(3):
            prof.start()
            prof.stop(1.0)
        self.assertEqual(prof.reports, 2)
        self.assertFalse(prof.active)
        prof.start()                                         # inactive: no profiler started
        self.assertFalse(prof.stop(1.0))

    def test_stop_without_start_is_harmless(self):
        self.assertFalse(tp.LoopProfiler(self.path, 0.2).stop(5.0))


if __name__ == '__main__':
    unittest.main()
