"""R66 (GUI-2 bug hunt): ToplevelManager.open_settings_window returned None always. The wizards' buttons use the
window (gui/wizard/aprs_app.open_aprs_bulletins: show_tab), so 'APRS bulletins' opened the APRS settings on the
first page instead of the messages page. Now: the window opened or lifted (an exclusive one already open: that
one), None if none opened."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import tkinter as tk
import unittest
from types import SimpleNamespace
from unittest import mock

from gui.guiMain import guiMain_ToplevelManager as tlm


class _Win(tk.Toplevel):
    def __init__(self, root):
        super().__init__(root.main_win)
        self.tabs = []

    def show_tab(self, key):
        self.tabs.append(key)
        return True


class _Other(_Win):
    pass


class _NoWin:
    def __init__(self, root):
        pass                        # opened nothing (e.g. refused)


class SettingsReturnTest(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        self.gui = SimpleNamespace(main_win=self.root, style=None, get_PH_mainGUI=lambda: None)
        self.tm = tlm.ToplevelManager(self.gui)
        self.gui.toplevel_manager = self.tm
        mock.patch.dict(tlm.SETTINGS_WINDOWS, {'aprs_sett': _Win, 'all_sett': _Other, 'zz_none': _NoWin}).start()
        self.addCleanup(mock.patch.stopall)

    def test_new_then_lifted_window_is_returned(self):
        win = self.tm.open_settings_window('aprs_sett')
        self.assertIsInstance(win, _Win)
        self.assertIs(self.tm.open_settings_window('aprs_sett'), win)       # second open: the same one

    def test_exclusive_open_one_is_returned(self):
        other = self.tm.open_settings_window('all_sett')
        self.assertIs(self.tm.open_settings_window('aprs_sett'), other)

    def test_none_when_nothing_opened(self):
        self.assertIsNone(self.tm.open_settings_window('zz_none'))
        self.assertIsNone(self.tm.open_settings_window('no_such_key'))
        self.assertIsNone(self.tm.open_settings_window(''))

    def test_aprs_wizard_button_reaches_the_messages_page(self):
        from gui.wizard import aprs_app
        win = aprs_app.open_aprs_bulletins(self.gui)
        self.assertEqual(win.tabs, [aprs_app.APRS_BLN_TAB])


if __name__ == '__main__':
    unittest.main()
