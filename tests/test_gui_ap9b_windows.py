import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""AP-9b (KOORDINATION>GUI-20): windows moved onto PoPTToplevel keep their slot, size, position
and close/reopen behaviour."""
import tkinter as tk
import unittest
from types import SimpleNamespace

from gui.guiMain import guiMain_ToplevelManager as tlm
from gui.guiToplevelBase import PoPTToplevel


def _tk_root():
    try:
        root = tk.Tk()
    except tk.TclError as ex:   # no display
        raise unittest.SkipTest(f'no display: {ex}')
    root.withdraw()
    return root


class _Case(unittest.TestCase):
    def setUp(self):
        self.tk_root = _tk_root()
        self.gui_root = SimpleNamespace(main_win=self.tk_root, style=None, get_PH_mainGUI=lambda: None)
        self.tm = tlm.ToplevelManager(self.gui_root)
        self.gui_root.toplevel_manager = self.tm

    def tearDown(self):
        self.tk_root.destroy()

    def geometry(self, win):
        win.update_idletasks()
        size, x, y = win.geometry().split('+')[0], *win.geometry().split('+')[1:]
        return size, int(x), int(y)

    def check_slot(self, key, cls, size, offset):
        self.tm.open_settings_window(key)
        win = self.tm.settings_win
        self.assertIsInstance(win, cls)
        self.assertIsInstance(win, PoPTToplevel)
        self.assertEqual(win.resizable(), (False, False))
        got_size, x, y = self.geometry(win)
        self.assertEqual(got_size, size)
        self.assertEqual((x - self.tk_root.winfo_x(), y - self.tk_root.winfo_y()), offset)
        self.tm.open_settings_window(key)                       # second open: same window
        self.assertIs(self.tm.settings_win, win)
        win.destroy_win()
        self.assertIsNone(self.tm.settings_win)
        self.tm.open_settings_window(key)                       # reopen after close
        self.assertIsNot(self.tm.settings_win, win)
        self.tm.settings_win.destroy_win()


class TestGroupA(_Case):
    def test_about(self):
        from gui.guiAbout import About
        self.check_slot('about', About, '680x580', (50, 50))

    def test_keybinds(self):
        from gui.guiHelpKeybinds import KeyBindsHelp
        self.check_slot('keybinds', KeyBindsHelp, '600x280', (0, 0))


class TestGroupB(_Case):
    def test_priv(self):
        from gui.guiPriv import PrivilegWin
        self.gui_root.style_name = 'default'
        self.gui_root.get_conn = lambda: None
        self.check_slot('priv_win', PrivilegWin, '840x350', (0, 0))


class TestGroupC(_Case):
    def open_dp(self):
        pm = SimpleNamespace(get_all_dualPorts_primary=lambda: {})
        self.gui_root.get_PH_mainGUI = lambda: SimpleNamespace(port_manager=pm)
        self.gui_root.text_size = 10
        self.tm.open_window('dualPort_monitor')
        return self.tm.dualPortMon_win

    def test_slot_size_and_reopen(self):
        from gui.guiDualPortMon import DualPort_Monitor
        win = self.open_dp()
        self.assertIsInstance(win, DualPort_Monitor)
        self.assertIsInstance(win, PoPTToplevel)
        size, x, y = self.geometry(win)
        self.assertEqual((size, x - self.tk_root.winfo_x(), y - self.tk_root.winfo_y()), ('1250x700', 0, 0))
        self.tm.open_window('dualPort_monitor')                   # second open: same window
        self.assertIs(self.tm.dualPortMon_win, win)
        win._close()                                              # old close name still works
        self.assertIsNone(self.tm.dualPortMon_win)
        self.assertFalse(win.winfo_exists())
        self.assertIsNot(self.open_dp(), win)

    def test_close_hands_buffers_back(self):
        from gui.guiToplevelBase import close_toplevel
        win = self.open_dp()
        closed = []
        win.tab_list = {0: SimpleNamespace(close_tab=lambda: closed.append(0)),
                        1: SimpleNamespace(close_tab=lambda: closed.append(1))}
        close_toplevel(win)                                       # shutdown path
        self.assertEqual(closed, [0, 1])
        self.assertIsNone(self.tm.dualPortMon_win)


if __name__ == '__main__':
    unittest.main()
