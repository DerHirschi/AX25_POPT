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

    def test_start_after_a_loop_that_raised(self):
        """R25A SOLL-5: a loop that raised before stop() leaves no profile running."""
        prof = tp.LoopProfiler(self.path, 0.2)
        prof.start()
        first = prof._prof
        prof.start()                                         # no stop() in between
        self.assertTrue(prof.active)
        self.assertIsNot(prof._prof, first)
        prof.stop(0.0)
        first.enable()                                       # the old one is really off: can be enabled again
        first.disable()

    def test_big_file_is_cut_at_start(self):
        with open(self.path, 'w') as fh:
            fh.write('x' * (tp.MAX_FILE_BYTES + 1))
        tp.make(self._dir.name, 0.2, environ={tp.ENV: '1'})
        self.assertEqual(os.path.getsize(self.path), 0)
        with open(self.path, 'w') as fh:
            fh.write('keep')
        tp.make(self._dir.name, 0.2, environ={tp.ENV: '1'})
        self.assertEqual(os.path.getsize(self.path), 4)

    def test_tasker_stops_the_profiler_when_the_loop_raises(self):
        from gui.guiMain.guiMain_Tasker import GuiTasker
        stops = []

        class Prof:
            def start(self):
                pass

            def stop(self, t):
                stops.append(t)

        tasker = GuiTasker.__new__(GuiTasker)
        tasker._profiler = Prof()
        tasker._logTag = 'GUI-Tasker: '
        planned = []

        class Win:
            def after(self, delay, fnc):
                planned.append(fnc)
        tasker._gui_main_win = Win()

        def boom():
            raise RuntimeError('x')
        tasker._tasker_loop = boom
        # PRIO 70 K1: the error is logged and the next round is planned (before, it ended the loop)
        with self.assertLogs('PoPT', level='ERROR'):
            tasker.tasker()
        self.assertEqual(stops, [-1.0])
        self.assertEqual(planned, [tasker.tasker])


if __name__ == '__main__':
    unittest.main()
