""" PRP-136 (R82): test_gui_compare_p176.TestFrame.test_routing was once red in a full run (local != remote): over a
slow remote round (2.9 s) the comparison (gui_compare/drive._settle) took two equal takes of a still empty remote
window (status, problems and log text empty, debug "not read yet") as settled. The routing window had no busy(),
so the driver asked Tk's own Misc.busy (Python 3.13: tk_busy_hold, None). Now RoutingWindow.busy() - on the
Toplevel too - is True until routing.health, the first snapshot and the debug state (once asked) are there and
none of their queries is out; at most BUSY_MAX_S after the opening. """
import unittest
from unittest import mock

from gui.guiMain.ui_query_cache import QueryCache
from gui.routing import routing_window as rw
from gui.routing.routing_window import RoutingWindow


def _window(now=100.0):
    win = RoutingWindow.__new__(RoutingWindow)
    win.pending = []

    def ask_async(_name, _args, done):
        win.pending.append(done)
        return len(win.pending)
    win._ports_cache = QueryCache(lambda name, default, **_a: default, ask_async, lambda _t: None)
    win._opened_at = now
    win._quit = False
    win._present = None
    win._health_ticket = 0
    win._snap_ticket = 0
    win.snap = None
    return win


class TestBusy(unittest.TestCase):
    def busy(self, win, at=101.0):
        with mock.patch.object(rw.time, 'monotonic', return_value=at):
            return win.busy()

    def test_until_the_first_answers_are_there(self):
        win = _window()
        self.assertTrue(self.busy(win))                     # routing.health not answered
        win._present, win._health_ticket = True, 0
        win._snap_ticket = 5
        self.assertTrue(self.busy(win))                     # the snapshot query is out
        win._snap_ticket = 0
        self.assertTrue(self.busy(win))                     # ... and none shown yet
        win.snap = {'time': 1.0, 'parts': {'status'}}
        self.assertFalse(self.busy(win))
        win._health_ticket = 3
        self.assertTrue(self.busy(win))                     # health asked again
        win._health_ticket = 0
        win._present, win.snap = False, None
        self.assertFalse(self.busy(win))                    # no engine: no snapshot to wait for

    def test_the_debug_state_once_it_was_asked(self):
        win = _window()
        win._present, win.snap = True, {'time': 1.0, 'parts': {'status'}}
        self.assertFalse(self.busy(win))                    # not asked: nothing to wait for
        self.assertIsNone(win.debug_status_read())          # the debug tab asks (without waiting)
        self.assertTrue(self.busy(win))
        win.pending.pop(0)(True, '', {'file': ''})
        self.assertFalse(self.busy(win))

    def test_never_longer_than_busy_max(self):
        win = _window(now=100.0)
        self.assertTrue(self.busy(win, at=100.0 + rw.BUSY_MAX_S - 0.1))
        self.assertFalse(self.busy(win, at=100.0 + rw.BUSY_MAX_S + 0.1))     # a refused query never ends
        win._quit = True
        self.assertFalse(self.busy(win, at=100.5))

    def test_the_toplevel_answers_with_it(self):
        """ the driver asks the Toplevel: its busy is the window's, not Tk's Misc.busy (tk_busy_hold) """
        import inspect
        src = inspect.getsource(RoutingWindow.__init__)
        self.assertIn('self._window.busy = self.busy', src)


if __name__ == '__main__':
    unittest.main()
