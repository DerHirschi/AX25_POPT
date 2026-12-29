"""Find GUI>KOORDINATION-513 (R79): the helper threads of the message center (HoldRunner) and of the routing window
(AdminRunner) kept the last job in their locals while they waited for the next one. After a window was closed the
thread dropped the last reference to it when it woke up - the window's Tk variables were then freed outside the
Tk thread ('main thread is not in main loop', every such call waits), and in the test the third message center
in a row never finished its reads. Now a job goes back whole and the thread keeps nothing: the last reference goes
in the Tk thread; jobs still running when the window closes are taken back by the Tk thread (stop(widget)).
Each wait is bounded (no hang of the test run)."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import os
import threading
import time
import tkinter as tk
import unittest
import weakref

from cfg.logger_config import logger
from gui.bbs_gui.bbs_MSGcenter_gui.hold_view import HoldRunner
from gui.routing.admin_runner import AdminRunner
from tests.display_ok import display_ok

WAIT_S = 3.0


class Owner:
    """ stands for a window: its bound method is the job's callback """
    def __init__(self):
        self.got = []

    def done(self, result, error):
        self.got.append((result, error))


def freed_in(owner) -> list:
    where = []
    weakref.finalize(owner, lambda: where.append(threading.current_thread().name))
    return where


class _RunnerCase:
    make = None

    def runner(self):
        runner = type(self).make()
        self.addCleanup(runner.stop)
        return runner

    def deliver(self, runner):
        end = time.monotonic() + WAIT_S
        while runner.busy and time.monotonic() < end:
            runner.poll()
            time.sleep(0.01)
        self.assertFalse(runner.busy, 'the job did not come back')

    def test_last_reference_goes_in_the_calling_thread(self):
        runner = self.runner()
        owner = Owner()
        where = freed_in(owner)
        runner.submit(lambda: 42, on_done=owner.done)
        self.deliver(runner)
        self.assertEqual(owner.got, [(42, None)])
        del owner                                       # the window is gone: nothing else may hold it
        self.assertEqual(where, [threading.current_thread().name])

    def test_job_function_not_kept_either(self):
        runner = self.runner()
        owner = Owner()
        where = freed_in(owner)
        runner.submit(owner.done, 1, None)              # the window's own method as the job, no callback
        self.deliver(runner)
        del owner
        self.assertEqual(where, [threading.current_thread().name])

    def test_error_comes_back_and_the_reference_still_goes_here(self):
        runner = self.runner()
        owner = Owner()
        where = freed_in(owner)

        def fail():
            raise ValueError('no')
        with self.assertLogs(logger, level='WARNING'):        # the runner says the job failed
            runner.submit(fail, on_done=owner.done)
            self.deliver(runner)
        self.assertIsInstance(owner.got[0][1], ValueError)
        del owner, fail
        self.assertEqual(where, [threading.current_thread().name])


class TestHoldRunner(_RunnerCase, unittest.TestCase):
    make = HoldRunner


class TestAdminRunner(_RunnerCase, unittest.TestCase):
    make = AdminRunner


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class TestStopWithWidget(unittest.TestCase):
    """ a job still running when the message center closes: the Tk thread takes it back and drops it """

    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.root.withdraw()
        self.addCleanup(self.root.destroy)

    def test_late_job_dropped_in_the_tk_thread_without_callback(self):
        runner = HoldRunner(name='TestRunnerLate')
        gate = threading.Event()
        owner = Owner()
        where = freed_in(owner)
        runner.submit(lambda: gate.wait(WAIT_S), on_done=owner.done)
        win = tk.Toplevel(self.root)
        runner.stop(win)
        win.destroy()
        got = owner.got
        del owner
        self.assertEqual(where, [])                     # still with the running job
        gate.set()
        end = time.monotonic() + WAIT_S
        while not where and time.monotonic() < end:
            self.root.update()
            time.sleep(0.01)
        self.assertEqual(where, [threading.current_thread().name])
        self.assertEqual(got, [])                       # a closed window gets no callback
        runner._thread.join(WAIT_S)
        self.assertFalse(runner.is_alive())


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class TestMessageCentersInARow(unittest.TestCase):
    """ the case of the find: several message centers one after the other over the helper thread path, no
        gc.collect between them; each one has to finish its reads (pump fails after its 3 s) """

    def test_windows_in_a_row_with_new_roots(self):
        import test_gui_msgcenter_window as mw

        class Case(mw._Base):
            def runTest(self):
                for _ in range(5):
                    win = self.open()
                    self.assertFalse(win.busy)
                    win.destroy_win()
                    del win
        result = unittest.TestResult()
        for _ in range(4):                  # each with its own Tk root, as separate tests (before the fix the
            Case().run(result)              # second or third hung: 'the reads did not finish')
        self.assertEqual([str(e[1]).splitlines()[-1] for e in result.failures + result.errors], [])


if __name__ == '__main__':
    unittest.main()
