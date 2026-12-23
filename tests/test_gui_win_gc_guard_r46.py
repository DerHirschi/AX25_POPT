"""
Testwache R46 (KOORDINATION>TESTWACHE-37, old windows, tasker guard): the window GC of the GUI tasker.

R46 guards the window taskers of ToplevelManager one by one (an error in one window no longer skips the others).
The window GC (_win_gc_tasker: closed windows waiting for their threads) has the same pattern: one closed window
whose tasker raises must not keep the windows after it from their tasker and from being released, and must not
make the GC run in every round of the loop instead of once a second. No Tk needed.
"""
import time
import unittest
from unittest import mock

from classes.CLbuffers import ListBuffer
from gui.guiMain import guiMain_Tasker as gt


class _Win:
    def __init__(self, broken=False, dead=False):
        self.broken, self.is_destroyed, self._dead, self.calls = broken, True, dead, 0

    def all_dead(self):
        return self._dead

    def tasker(self):
        self.calls += 1
        if self.broken:
            raise RuntimeError('closed window: widget gone')


class TestWinGcGuard(unittest.TestCase):
    def setUp(self):
        self.t = gt.GuiTasker.__new__(gt.GuiTasker)
        self.t._win_gc = ListBuffer()
        self.t._win_gc_task_timer = 0
        self.t._logTag = 'GUI-Tasker: '

    def _run(self):
        with mock.patch.object(gt, 'logger'):
            self.t._guarded('win_gc', self.t._win_gc_tasker)

    def test_broken_window_does_not_stop_the_others(self):
        bad, waiting, done = _Win(broken=True), _Win(), _Win(dead=True)
        for win in (bad, waiting, done):
            self.t._win_gc.buffer_write(win)
        self._run()
        self.assertEqual(waiting.calls, 1, 'the tasker of a window after the broken one did not run')
        self.assertNotIn(done, self.t._win_gc.buffer_get, 'a window after the broken one was never released')

    def test_broken_window_does_not_make_it_run_every_round(self):
        self.t._win_gc.buffer_write(_Win(broken=True))
        self._run()
        self.assertGreater(self.t._win_gc_task_timer, time.time() + 0.5,
                           'after an error the window GC runs again in the next round (every loop, not 1 s)')


if __name__ == '__main__':
    unittest.main()
