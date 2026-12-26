"""
PRIO 98 (Koordination, DEV-GUI find): the setup center and 'Modules …' unregister when their Toplevel is destroyed
another way than close() (a helper destroying raw Toplevels, the main window going) - else the next open found a dead
window and ended in a TclError. Pattern of DEV-GUI d70e31db4 (routing window).
"""
import types
import unittest
from unittest import mock

from gui import gui_modules as gm


def _destroy(root):
    try:
        root.destroy()
    except Exception:
        pass


class _Base(unittest.TestCase):
    def setUp(self):
        import tkinter as tk
        try:
            self.root = tk.Tk()
        except tk.TclError:
            self.skipTest('Tk not available')
        self.addCleanup(_destroy, self.root)
        self.root.withdraw()
        self.tk = tk


class TestModulesWindow(_Base):
    def open(self):
        from gui.wizard import modules_app
        gui = types.SimpleNamespace(main_win=self.root)
        with mock.patch('gui.guiMain.module_hint.modules_cfg', return_value=gm.make_cfg(gm.PROFILES['all'])):
            return modules_app.open_modules_window(gui)

    def setUp(self):
        super().setUp()
        from gui.wizard import modules_app
        self.reg = modules_app._OPEN
        self.reg.clear()
        self.addCleanup(self.reg.clear)

    def test_destroyed_raw_unregisters_and_reopens(self):
        first = self.open()
        first.win.destroy()                         # not close(): e.g. a helper destroying raw Toplevels
        self.root.update_idletasks()
        self.assertTrue(first._closed)
        self.assertNotIn('win', self.reg)
        second = self.open()                        # no TclError, a new window
        self.assertIsNot(second, first)
        self.assertTrue(second.win.winfo_exists())
        second.close()

    def test_child_destroyed_keeps_the_window(self):    # counter-check
        win = self.open()
        self.tk.Frame(win.win).destroy()
        self.root.update_idletasks()
        self.assertFalse(win._closed)
        self.assertIs(self.reg.get('win'), win)
        self.assertIs(self.open(), win)
        win.close()
        self.assertNotIn('win', self.reg)

    def test_close_calls_on_close_once(self):
        from gui.wizard.modules_app import ModulesWindow
        calls = []
        win = ModulesWindow(self.root, 0, gm.make_cfg(gm.PROFILES['all']), lambda v: None,
                            on_close=lambda: calls.append(1))
        win.close()
        self.root.update_idletasks()
        self.assertEqual(calls, [1])


class TestSetupCenter(_Base):
    def make(self, calls):
        from gui.wizard.center_app import SetupCenter
        return SetupCenter(self.root, lang=0, check=lambda: [], opener=lambda name: None,
                           on_close=lambda: calls.append(1))

    def test_destroyed_raw_calls_on_close(self):
        calls = []
        win = self.make(calls)
        win.win.destroy()
        self.root.update_idletasks()
        self.assertTrue(win._closed)
        self.assertEqual(calls, [1])

    def test_child_destroyed_keeps_the_window(self):    # counter-check
        calls = []
        win = self.make(calls)
        self.tk.Frame(win.win).destroy()
        self.root.update_idletasks()
        self.assertFalse(win._closed)
        self.assertEqual(calls, [])
        win.close()
        self.assertEqual(calls, [1])

    def test_main_window_going(self):
        calls = []
        self.make(calls)
        self.root.destroy()
        self.assertEqual(calls, [1])


if __name__ == '__main__':
    unittest.main()
