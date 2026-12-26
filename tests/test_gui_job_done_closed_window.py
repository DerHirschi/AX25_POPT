"""
KOORDINATION>GUI-196 (GUI-2-177 Fund 1): a window closed while its command (core_call_then) or slow query ran -
its done reaches destroyed widgets. The TclError is logged as debug, the other events of the round go on; any other
exception of a done stays as before.
"""
import tkinter as tk
import unittest
from types import SimpleNamespace
from unittest import mock

from gui.guiMain import ui_events_tk
from gui.guiMain.ui_events_tk import TkUiCollector


class Bus:
    def subscribe(self, handler, name=None, **kw):
        return SimpleNamespace(has_work=lambda: False)

    def unsubscribe(self, sub):
        pass


class ClosedWindowTest(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        self.col = TkUiCollector(SimpleNamespace(main_win=None), Bus())
        win = tk.Toplevel(self.root)
        self.tree = tk.Listbox(win)
        win.destroy()                                   # closed while the command ran

    def refresh(self, *args):
        self.tree.insert('end', 'x')                    # the window's done: refresh_users on its gone tree

    def test_command_done_on_a_closed_window(self):
        heard = []
        self.col.job_waiters = {7: self.refresh, 8: lambda ok, error: heard.append(ok)}
        with mock.patch.object(ui_events_tk.logger, 'debug') as debug:
            self.col.handle('job_done', {'id': 7, 'ok': True, 'error': ''})
            self.col.handle('job_done', {'id': 8, 'ok': True, 'error': ''})     # the next event of the round
        self.assertEqual(heard, [True])
        debug.assert_called_once()
        self.assertEqual(self.col.job_waiters, {})

    def test_slow_query_done_on_a_closed_window(self):
        self.col.result_waiters = {9: self.refresh}
        with mock.patch.object(ui_events_tk.logger, 'debug') as debug:
            self.col._result('job_done', {'id': 9, 'ok': True, 'error': '', 'result': [1]})
        debug.assert_called_once()

    def test_other_exceptions_stay(self):
        def broken(ok, error):
            raise ValueError('a bug in the window')
        self.col.job_waiters = {5: broken}
        with self.assertRaises(ValueError):
            self.col.handle('job_done', {'id': 5, 'ok': True, 'error': ''})


if __name__ == '__main__':
    unittest.main()
