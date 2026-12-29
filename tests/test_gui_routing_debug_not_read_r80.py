""" R80 (KOORDINATION>PRP-100/-103): the debug tab of the remote GUI was built with the defaults after
routing.debug_status timed out ("not active" while the log ran) - an Apply then sent the defaults as the state.
Now: "not read yet", Apply locked, asked without waiting and again after a failure; filled once the answer came;
after an own Apply filled again only from a newer answer. """
import tkinter as tk
import unittest
from unittest import mock

from gui.guiMain.ui_query_cache import QueryCache
from gui.routing.routing_window import RoutingWindow
from gui.routing.tab_debug import DebugTab

STATE = {'file': 'data/logs/routing.log', 'categories': ['l3'], 'frames': True, 'frame_calls': ['MD1ABC'],
         'anonymize': True, 'log_mb': 7}


def _window():
    win = RoutingWindow.__new__(RoutingWindow)
    win.waited, win.pending, win.sent = [], [], []

    def ask(name, default, **_args):
        win.waited.append(name)
        return default

    def ask_async(name, _args, done):
        win.pending.append(done)
        return len(win.pending)
    win._ports_cache = QueryCache(ask, ask_async, lambda _t: None)
    win.has_routing = lambda: True
    win.command = lambda name, on_done=None, **kw: win.sent.append((name, kw, on_done))
    return win


class TestDebugNotRead(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.root.withdraw()
        self.win = _window()
        with mock.patch.object(DebugTab, 'after'):
            self.tab = DebugTab(self.root, self.win)

    def tearDown(self):
        self.root.destroy()

    def _answer(self, ok=True, value=None):
        self.win.pending.pop(0)(ok, '' if ok else 'query timed out', value)
        with mock.patch.object(DebugTab, 'after'):
            self.tab._poll()

    def test_not_read_then_filled(self):
        tab, win = self.tab, self.win
        self.assertEqual(win.waited, [], 'no wait in the Tk thread')
        self.assertIn('disabled', tab._apply_btn.state())
        self.assertEqual(tab._file_var.get(), tab._getTabStr('rt_dbg_not_read'))
        tab._apply()
        self.assertEqual(win.sent, [], 'counter-check: never the defaults as the state')
        self._answer(ok=False)                              # a timeout: still not read
        self.assertIn('disabled', tab._apply_btn.state())
        self.assertEqual(tab._file_var.get(), tab._getTabStr('rt_dbg_not_read'))
        win._ports_cache._entries[('routing.debug_status', '[]')].again.due = lambda: True    # its retry is due
        with mock.patch.object(DebugTab, 'after'):
            tab._poll()
        self.assertEqual(len(win.pending), 1, 'asked again')
        self._answer(value=dict(STATE))
        self.assertNotIn('disabled', tab._apply_btn.state())
        self.assertIn('routing.log', tab._file_var.get())
        self.assertTrue(tab._cat_vars['l3'].get() and tab._frames.get() and tab._anon.get())
        self.assertEqual((tab._calls.get(), tab._lim['log_mb'].get()), ('MD1ABC', '7'))

    def test_after_apply_filled_from_the_newer_answer(self):
        tab, win = self.tab, self.win
        self._answer(value=dict(STATE))
        tab._apply()
        name, _kw, on_done = win.sent[0]
        self.assertEqual(name, 'routing.debug_set')
        with mock.patch.object(DebugTab, 'after'):
            on_done(None, None)
        self.assertIn('disabled', tab._apply_btn.state(), 'until the new state came')
        self._answer(value=dict(STATE, frame_calls=['MD2XYZ'], log_mb=9))
        self.assertEqual((tab._calls.get(), tab._lim['log_mb'].get()), ('MD2XYZ', '9'))
        self.assertNotIn('disabled', tab._apply_btn.state())
        self.assertEqual(win.waited, [])


if __name__ == '__main__':
    unittest.main()
