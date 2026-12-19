import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import tkinter as tk
import unittest
from types import SimpleNamespace
from unittest import mock

from gui.guiMain import guiMain_ToplevelManager as tlm


def _tk_root():
    try:
        root = tk.Tk()
    except tk.TclError as ex:   # no display
        raise unittest.SkipTest(f'no display: {ex}')
    root.withdraw()
    return root


def _make_classes(tk_root):
    """ Fake settings windows that mimic the two registration styles found in PoPT. """
    class SelfRegistering(tk.Toplevel):
        """ like SettingsMain: registers in __init__, deregisters BEFORE destroy() """
        ticks = []      # shared by subclasses

        def __init__(self, gui_root):
            super().__init__(tk_root)
            gui_root.toplevel_manager.settings_win = self
            self._gui_root = gui_root

        def destroy_win(self):
            self._gui_root.toplevel_manager.settings_win = None
            self.destroy()

        def tasker(self):
            SelfRegistering.ticks.append(type(self).__name__)

    class ReturnRegistered(tk.Toplevel):
        """ like About: no registration in __init__, deregisters AFTER destroy() """
        def __init__(self, gui_root):
            super().__init__(tk_root)
            self._gui_root = gui_root

        def destroy_win(self):
            self.destroy()
            self._gui_root.toplevel_manager.settings_win = None

    class EditorA(SelfRegistering):
        pass

    class EditorB(SelfRegistering):
        pass

    return SelfRegistering, ReturnRegistered, EditorA, EditorB


class TestSettingsSlots(unittest.TestCase):
    def setUp(self):
        self.tk_root = _tk_root()
        self.Tool, self.Info, self.EditorA, self.EditorB = _make_classes(self.tk_root)
        windows = {'tool': self.Tool, 'info': self.Info, 'ed_a': self.EditorA, 'ed_b': self.EditorB}
        p1 = mock.patch.object(tlm, 'SETTINGS_WINDOWS', windows)
        p2 = mock.patch.object(tlm, 'SETTINGS_EXCLUSIVE', ('ed_a', 'ed_b'))
        p1.start(); p2.start()
        self.addCleanup(p1.stop); self.addCleanup(p2.stop)
        self.gui_root = SimpleNamespace(get_PH_mainGUI=lambda: None)
        self.tm = tlm.ToplevelManager(self.gui_root)
        self.gui_root.toplevel_manager = self.tm

    def tearDown(self):
        self.tk_root.destroy()

    def test_empty(self):
        self.assertIsNone(self.tm.settings_win)
        self.assertEqual(self.tm.get_settings_windows(), [])

    def test_info_window_does_not_block_editor(self):
        self.tm.open_settings_window('info')
        info = self.tm.settings_win
        self.assertIsInstance(info, self.Info)
        self.tm.open_settings_window('ed_a')
        self.assertIsInstance(self.tm.settings_win, self.EditorA)
        self.assertEqual(len(self.tm.get_settings_windows()), 2)
        self.assertTrue(info.winfo_exists())

    def test_editors_stay_exclusive(self):
        self.tm.open_settings_window('ed_a')
        self.tm.open_settings_window('ed_b')
        wins = self.tm.get_settings_windows()
        self.assertEqual(len(wins), 1)
        self.assertIsInstance(wins[0], self.EditorA)

    def test_reopen_same_key_lifts(self):
        self.tm.open_settings_window('tool')
        first = self.tm.settings_win
        self.tm.open_settings_window('tool')
        self.assertIs(self.tm.settings_win, first)
        self.assertEqual(len(self.tm.get_settings_windows()), 1)

    def test_close_deregisters_both_styles(self):
        self.tm.open_settings_window('info')
        self.tm.open_settings_window('tool')
        self.tm.settings_win.destroy_win()          # tool: None before destroy()
        self.assertIsInstance(self.tm.settings_win, self.Info)
        self.tm.settings_win.destroy_win()          # info: None after destroy()
        self.assertIsNone(self.tm.settings_win)

    def test_unknown_key(self):
        self.tm.open_settings_window('nope')
        self.tm.open_settings_window('')
        self.assertIsNone(self.tm.settings_win)

    def test_tasker_reaches_all_windows(self):
        self.tm.open_settings_window('tool')
        self.tm.open_settings_window('ed_a')
        del self.Tool.ticks[:]
        self.tm.tasker_1_sec()
        self.assertEqual(sorted(self.Tool.ticks), ['EditorA', 'SelfRegistering'])


class TestRealSettingsMap(unittest.TestCase):
    def test_exclusive_keys_exist(self):
        for key in tlm.SETTINGS_EXCLUSIVE:
            self.assertIn(key, tlm.SETTINGS_WINDOWS)

    def test_info_windows_not_exclusive(self):
        for key in ('about', 'keybinds'):
            self.assertNotIn(key, tlm.SETTINGS_EXCLUSIVE)


class TestShutdownPath(unittest.TestCase):
    """ ToplevelManager.destroy_win() at program end (no Tk needed). """
    def setUp(self):
        self.calls = []
        self.tm = tlm.ToplevelManager(SimpleNamespace(get_PH_mainGUI=lambda: None))

    def _win(self, name, *methods):
        return SimpleNamespace(**{m: (lambda m=m: self.calls.append(f'{name}.{m}')) for m in methods})

    def test_old_close_name_is_used(self):
        self.tm.prp_remote_win = self._win('prp', '_destroy_win', 'destroy')
        self.tm.destroy_win()
        self.assertEqual(self.calls, ['prp._destroy_win', 'prp.destroy'])

    def test_destroy_win_preferred(self):
        self.tm.mh_window = self._win('mh', 'destroy_win', '_destroy_win', 'destroy')
        self.tm.destroy_win()
        self.assertEqual(self.calls, ['mh.destroy_win', 'mh.destroy'])

    def test_locator_and_file_send_closed_without_raw_destroy(self):
        self.tm.locator_calc_window = self._win('loc', 'destroy_win', 'destroy')
        self.tm.FileSend_win = self._win('fs', 'destroy_win', 'destroy')
        self.tm.destroy_win()
        self.assertEqual(self.calls, ['loc.destroy_win', 'fs.destroy_win'])


if __name__ == '__main__':
    unittest.main()
