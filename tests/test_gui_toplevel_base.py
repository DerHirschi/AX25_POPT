import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import os
import tempfile
import tkinter as tk
import unittest
from types import SimpleNamespace

from gui.guiToplevelBase import PoPTToplevel, close_toplevel, set_popt_icon


def _tk_root():
    try:
        root = tk.Tk()
    except tk.TclError as ex:   # no display
        raise unittest.SkipTest(f'no display: {ex}')
    root.withdraw()
    return root


class TestCloseToplevel(unittest.TestCase):
    def test_none(self):
        self.assertEqual(close_toplevel(None), '')

    def test_preference_order(self):
        calls = []
        win = SimpleNamespace(
            _close=lambda: calls.append('_close'),
            _destroy_win=lambda: calls.append('_destroy_win'),
        )
        self.assertEqual(close_toplevel(win), '_destroy_win')
        self.assertEqual(calls, ['_destroy_win'])

    def test_destroy_win_first(self):
        calls = []
        win = SimpleNamespace(
            destroy_win=lambda: calls.append('destroy_win'),
            close=lambda: calls.append('close'),
        )
        self.assertEqual(close_toplevel(win), 'destroy_win')
        self.assertEqual(calls, ['destroy_win'])

    def test_on_close_is_not_used(self):
        # '_on_close' only hides some windows (MH) - never used as close method
        win = SimpleNamespace(_on_close=lambda: self.fail('must not be called'))
        self.assertEqual(close_toplevel(win), '')


class TestPoPTToplevel(unittest.TestCase):
    def setUp(self):
        self.tk_root = _tk_root()
        self.manager = SimpleNamespace(my_win=None)
        self.root_win = SimpleNamespace(main_win=self.tk_root, toplevel_manager=self.manager)

    def tearDown(self):
        self.tk_root.destroy()

    def test_overridden_lift_not_called_while_building(self):
        # AP-9b: MHWin overrides lift() (refresh + deiconify) - it must not run before the window is built
        calls = []

        class Win(PoPTToplevel):
            def lift(self, *_a):
                calls.append('lift')
        win = Win(self.root_win, title='T')
        self.assertEqual(calls, [])
        win.lift()
        self.assertEqual(calls, ['lift'])
        win.destroy_win()

    def test_register_and_deregister(self):
        win = PoPTToplevel(self.root_win, title='T', size=(200, 100), manager_attr='my_win')
        self.assertIs(self.manager.my_win, win)
        self.assertEqual(win.title(), 'T')
        win.destroy_win()
        self.assertIsNone(self.manager.my_win)
        self.assertFalse(bool(self.tk_root.winfo_children()))

    def test_deregister_only_own_instance(self):
        win = PoPTToplevel(self.root_win, manager_attr='my_win')
        other = object()
        self.manager.my_win = other
        win.destroy_win()
        self.assertIs(self.manager.my_win, other)

    def test_close_toplevel_uses_destroy_win(self):
        win = PoPTToplevel(self.root_win, manager_attr='my_win')
        self.assertEqual(close_toplevel(win), 'destroy_win')
        self.assertIsNone(self.manager.my_win)

    def test_set_popt_icon_never_raises(self):
        # icon files missing everywhere (cwd, bundle, source: cfg.bundled, R53) -> one warning, no exception
        from unittest import mock
        from cfg import bundled
        win = tk.Toplevel(self.tk_root)
        old_cwd = os.getcwd()
        with tempfile.TemporaryDirectory() as tmp:
            os.chdir(tmp)
            try:
                with mock.patch.object(bundled, 'SOURCE_DIR', tmp), \
                        mock.patch.object(bundled.sys, '_MEIPASS', None, create=True), \
                        self.assertLogs('PoPT', level='WARNING'):
                    set_popt_icon(win)
            finally:
                os.chdir(old_cwd)
        win.destroy()


if __name__ == '__main__':
    unittest.main()
