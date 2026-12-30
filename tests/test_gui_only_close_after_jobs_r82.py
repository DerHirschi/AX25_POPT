""" R82 only_close (test_gui_only_close_r81 test_twice red since P182): 'close GUI only' cancels every pending after() job
    before the root goes. It deleted the job's Python command over the root, the widget that had scheduled it (the
    GPIO side tab's timer) failed on it in its destroy() ("can't delete Tcl command"), Tk.destroy stopped half way and
    the Tk root stayed alive. Now only the Tcl job is cancelled. Besides, the GPIO frame's timer ends with the frame.
    Tk: xvfb-run -a. """
import cli  # noqa: F401  (import order)
import gc
import tkinter as tk
import unittest
import weakref

from gui.guiMain.gpio_status_view import GpioStatusFrame


def _frame(root, asks):
    def ask(name, done, /, **args):
        asks.append(name)
        return 0
    return GpioStatusFrame(root, ask, poll_ms=10)


class TestTickEndsWithTheFrame(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.root.withdraw()

    def tearDown(self):
        self.root.destroy()

    def _pending(self) -> list:
        return [j for j in self.root.tk.splitlist(self.root.tk.call('after', 'info'))]

    def test_destroy_stops_the_timer(self):
        frame = _frame(self.root, [])
        frame.start()
        self.assertIsNotNone(frame._job)
        frame.destroy()
        self.assertIsNone(frame._job)
        self.assertEqual(self._pending(), [])

    def test_a_late_tick_schedules_nothing(self):
        """ the tick already queued when the frame goes (the case of close GUI only) """
        frame = _frame(self.root, [])
        frame.start()
        tick = frame._tick
        frame.destroy()
        tick()                                  # as Tk would run a tick that was due
        self.assertIsNone(frame._job)
        self.assertEqual(self._pending(), [])

    def test_the_frame_is_freed(self):
        frame = _frame(self.root, [])
        frame.start()
        tick = frame._tick
        ref = weakref.ref(frame)
        frame.destroy()
        tick()
        del frame, tick
        gc.collect()
        self.assertIsNone(ref(), 'a Tcl command still holds the destroyed frame')

    def test_still_ticks_while_alive(self):
        frame = _frame(self.root, [])
        frame.start()
        first = frame._job
        frame._tick()
        self.assertIsNotNone(frame._job)
        self.assertNotEqual(first, frame._job)
        frame.stop()


class TestCancelPendingAfter(unittest.TestCase):
    """ GuiTasker._cancel_pending_after, then destroy(): the root goes completely """
    def test_root_destroys_after_the_cancel(self):
        from gui.guiMain.guiMain_Tasker import GuiTasker
        try:
            root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        root.withdraw()
        frame = _frame(root, [])
        frame.start()                           # a pending job scheduled by a widget, not by the root
        holder = type('T', (), {'_gui_main_win': root, '_logTag': 'test: '})()
        self.assertGreaterEqual(GuiTasker._cancel_pending_after(holder), 1)
        self.assertEqual(root.tk.splitlist(root.tk.call('after', 'info')), ())
        root.destroy()                          # raised TclError("can't delete Tcl command") before
        self.assertIsNot(getattr(tk, '_default_root', None), root)
        ref = weakref.ref(root)
        del root, frame, holder
        gc.collect()
        self.assertIsNone(ref(), 'the Tk root is still alive')


if __name__ == '__main__':
    unittest.main()
