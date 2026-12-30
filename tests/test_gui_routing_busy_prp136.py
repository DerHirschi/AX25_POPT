""" PRP-136 (R82): test_gui_compare_p176.TestFrame.test_routing was once red in a full run (local != remote): over a
slow remote round (2.9 s) the comparison (gui_compare/drive._settle) took two equal takes of a still empty remote
window (status, problems and log text empty, debug "not read yet") as settled. The routing window had no busy(),
so the driver asked Tk's own Misc.busy (Python 3.13: tk_busy_hold, None). Now RoutingWindow.busy() - on the
Toplevel too - is True until routing.health, the first snapshot and the debug state (once asked) are there and
none of their queries is out; at most BUSY_MAX_S after the opening. """
import unittest
from types import SimpleNamespace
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

    def test_every_entry_of_the_query_cache(self):
        """ routing.ports (the config tab's port list) like the debug state; an entry's query out also past
        BUSY_MAX_S, its failure (default only) only until then """
        win = _window()
        win._present, win.snap = True, {'time': 1.0, 'parts': {'status'}}
        win._ports_cache.prime('routing.ports', None)
        self.assertTrue(self.busy(win, at=100.0 + rw.BUSY_MAX_S + 5.0))     # out: its answer comes
        win.pending.pop(0)(False, 'query timed out', None)
        self.assertTrue(self.busy(win))                     # no real answer yet
        self.assertFalse(self.busy(win, at=100.0 + rw.BUSY_MAX_S + 5.0))
        win._ports_cache.prime('routing.debug_status', None)
        win.pending.pop(0)(True, '', {'file': ''})
        self.assertTrue(self.busy(win))                     # the debug state is there, routing.ports not yet
        fresh = _window()
        fresh._present, fresh.snap = True, {'time': 1.0, 'parts': {'status'}}
        fresh._ports_cache.prime('routing.ports', None)
        fresh.pending.pop(0)(True, '', {'ports': []})
        self.assertFalse(self.busy(fresh))                  # answered: complete

    def test_never_longer_than_busy_max(self):
        win = _window(now=100.0)
        self.assertTrue(self.busy(win, at=100.0 + rw.BUSY_MAX_S - 0.1))
        self.assertFalse(self.busy(win, at=100.0 + rw.BUSY_MAX_S + 0.1))     # a refused query never ends
        win._health_ticket = 7
        self.assertTrue(self.busy(win, at=100.0 + rw.BUSY_MAX_S + 5.0))     # a query out: its answer comes
        win._health_ticket, win._snap_ticket = 0, 8
        self.assertTrue(self.busy(win, at=100.0 + rw.BUSY_MAX_S + 5.0))
        win._snap_ticket = 0
        win._quit = True
        self.assertFalse(self.busy(win, at=100.5))

    @staticmethod
    def _ports_over(mode, seconds=30.0):
        """ the window open for `seconds`, its tasker every 0.5 s: (sends over the line, drawn calls); mode
        'refused' (every answer done False), 'not_sent' (query_async takes nothing: the cache asks at once),
        'answered' (the answer from 1 s on) """
        clock, sends, pending, drawn = [0.0], [], [], []

        def ask(_name, default, **_a):
            sends.append(('sync', clock[0]))
            return default

        def ask_async(_name, _args, done):
            if mode == 'not_sent':
                return 0
            sends.append(('async', clock[0]))
            pending.append(done)
            return len(sends)
        win = RoutingWindow.__new__(RoutingWindow)
        win._ports_cache = QueryCache(ask, ask_async, lambda _t: None, clock=lambda: clock[0])
        win._tabs = {('config', 'config'): SimpleNamespace(ports_came=lambda: drawn.append(clock[0]) or
                                                          bool(win.port_choices())),
                     ('overview', 'overview'): SimpleNamespace()}
        win.port_choices()                                  # the config tab's build (refused: the default)
        while clock[0] <= seconds:
            win._ports_tick(clock[0])
            while pending:
                done = pending.pop(0)
                if mode == 'answered' and clock[0] >= 1.0:
                    done(True, '', {0: ('P0', 'KISS')})
                else:
                    done(False, 'query refused', None)
            clock[0] += 0.5
        return sends, drawn

    def test_refused_ports_are_asked_again_with_a_growing_wait(self):
        """ KOORDINATION (radio links): never a routing.ports in the tasker's 0.5 s beat - over 30 s the build's
        read, then 0, 2, 6, 14, 30 s (AskAgain 2, 4, 8, 16) """
        sends, drawn = self._ports_over('refused')
        self.assertEqual([at for _kind, at in sends], [0.0, 0.0, 2.0, 6.0, 14.0, 30.0])
        self.assertEqual(drawn, [0.0, 2.0, 6.0, 14.0, 30.0], 'the tabs only after a read of the window')
        later, _ = self._ports_over('refused', seconds=120.0)
        gaps = [b[1] - a[1] for a, b in zip(later, later[1:]) if b[1] > 30.0]
        self.assertTrue(gaps and min(gaps) >= 30.0, gaps)   # then every 30 s at most

    def test_not_sent_ports_wait_too(self):
        """ query_async refused (too many open queries): the cache asks at once (in the Tk thread) - as rarely """
        sends, _ = self._ports_over('not_sent')
        self.assertEqual(sends, [('sync', 0.0), ('sync', 6.0), ('sync', 14.0), ('sync', 30.0)])

    def test_answered_ports_are_never_asked_again_by_the_window(self):
        sends, drawn = self._ports_over('answered')
        self.assertEqual([at for _kind, at in sends], [0.0, 0.0, 2.0])     # answered: the one of 2 s
        self.assertEqual(drawn, [0.0, 2.0, 2.5], 'after each read, at the beat after the answer, then never')
        self.assertLessEqual(len(self._ports_over('answered', seconds=300.0)[0]), 3)

    def test_the_toplevel_answers_with_it(self):
        """ the driver asks the Toplevel: its busy is the window's, not Tk's Misc.busy (tk_busy_hold) """
        import inspect
        src = inspect.getsource(RoutingWindow.__init__)
        self.assertIn('self._window.busy = self.busy', src)


if __name__ == '__main__':
    unittest.main()
