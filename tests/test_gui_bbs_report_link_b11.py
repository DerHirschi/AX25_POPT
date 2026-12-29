import cli  # noqa: F401  (import order: avoids circular imports)
"""B11 (gap audit group B, user 29.12.: before the release): the BBS settings say (button row) where the monthly report
of the box is set up (Settings › Notifications, PRIO 54) and lead there. The button closes the BBS settings like
Cancel (one settings window at a time; unsaved changes asked first, 'No' keeps it and opens nothing) and opens the
settings window on the notifications page, inner tab monthly report. Counter-checks: no way without the window gone;
a settings window without the page opens nothing."""
import os
import tkinter as tk
import unittest
from tkinter import ttk
from types import SimpleNamespace
from unittest import mock

from gui.bbs_gui.bbs_settings import report_link as rl


class TestStrings(unittest.TestCase):
    def test_eleven_languages_and_the_page_names(self):
        from cfg.string_tab import STR_TABLE
        for key in ('bbs_report_link', 'bbs_report_link_tip'):
            with self.subTest(key=key):
                row = STR_TABLE[key]
                self.assertEqual(len(row), 11)
                self.assertTrue(all(row))
        for lang in range(11):
            with self.subTest(lang=lang):
                text = rl.button_text(lang)
                self.assertIn(STR_TABLE['settings'][lang], text)
                self.assertIn(STR_TABLE['notify_settings'][lang], text)
                # the tip names the same way as the button
                self.assertIn(STR_TABLE['notify_settings'][lang], STR_TABLE['bbs_report_link_tip'][lang])


class _Win:
    """ a settings window: pages it has, show_tab, page """

    def __init__(self, pages):
        self.pages = pages
        self.shown = None

    def show_tab(self, key):
        if key not in self.pages:
            return False
        self.shown = key
        return True

    def page(self, key):
        return self.pages.get(key)


class TestOpen(unittest.TestCase):
    def main(self, win):
        manager = mock.Mock()
        manager.open_settings_window.return_value = win
        return SimpleNamespace(toplevel_manager=manager), manager

    def test_page_and_inner_tab(self):
        page = mock.Mock()
        win = _Win({'notify_settings': page})
        main, manager = self.main(win)
        self.assertTrue(rl.open_report_settings(main))
        manager.open_settings_window.assert_called_once_with('all_sett')
        self.assertEqual(win.shown, 'notify_settings')
        page.show_report.assert_called_once_with()

    def test_counter_no_page_no_window(self):
        main, _m = self.main(_Win({}))
        self.assertFalse(rl.open_report_settings(main))
        main, _m = self.main(None)
        self.assertFalse(rl.open_report_settings(main))
        self.assertFalse(rl.open_report_settings(SimpleNamespace()))

    def test_jump_only_when_the_bbs_window_went(self):
        main = SimpleNamespace(toplevel_manager=None)
        gone = SimpleNamespace(_root_win=main, _abort_btn=mock.Mock(), winfo_exists=mock.Mock(return_value=False))
        stays = SimpleNamespace(_root_win=main, _abort_btn=mock.Mock(), winfo_exists=mock.Mock(return_value=True))
        with mock.patch.object(rl, 'open_report_settings', return_value=True) as opened:
            self.assertTrue(rl.jump(gone))
            opened.assert_called_once_with(main)
            gone._abort_btn.assert_called_once_with()
            opened.reset_mock()
            self.assertFalse(rl.jump(stays))            # 'No' to discarding: nothing opens
            stays._abort_btn.assert_called_once_with()
            opened.assert_not_called()


@unittest.skipUnless(os.environ.get('DISPLAY'), 'no display (use xvfb-run)')
class TestInWindow(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        from cfg.popt_config import POPT_CFG
        from settings_fit_base import filled_config
        cfg_patch = mock.patch.dict(POPT_CFG._config, filled_config())
        cfg_patch.start()
        self.addCleanup(cfg_patch.stop)

    def window(self):
        from bbs_settings_link import open_settings_main
        from gui.bbs_gui.bbs_settings.guiBBS_Settings_Main import BBSSettingsMain
        bbs = mock.Mock()
        bbs.get_partner_states.return_value = {}
        bbs.get_bid.return_value = 1
        style = ttk.Style(self.root)
        self.manager = SimpleNamespace(settings_win=None)
        self.main = SimpleNamespace(main_win=self.root, style=style, style_name=style.theme_use(),
                                    toplevel_manager=self.manager, sysMsg_to_monitor=lambda _m: None)
        win = open_settings_main(BBSSettingsMain, self.main, bbs)
        win.update()
        return win

    def test_line_in_the_button_row_and_the_jump(self):
        win = self.window()
        link = win.report_link
        self.assertIsInstance(link, rl.ReportLink)
        self.assertEqual(link.winfo_manager(), 'pack')          # in the button row, on every tab
        with mock.patch.object(rl, 'open_report_settings', return_value=True) as opened:
            with mock.patch.object(win, 'has_changes', return_value=True), \
                    mock.patch('gui.bbs_gui.bbs_settings.guiBBS_Settings_Main.messagebox.askyesno',
                               return_value=False):
                link.button.invoke()
            self.assertTrue(win.winfo_exists())                 # changes kept: the window stays
            opened.assert_not_called()
            with mock.patch.object(win, 'has_changes', return_value=False):
                link.button.invoke()
            self.assertFalse(win.winfo_exists())
            opened.assert_called_once_with(self.main)

    def test_notify_page_shows_the_report_tab(self):
        from cfg.popt_config import Main_CFG
        cfg = Main_CFG()
        with mock.patch('gui.settings.guiNotifySettings.POPT_CFG', cfg), \
                mock.patch('gui.settings.settings_base.POPT_CFG', cfg), \
                mock.patch('gui.settings.guiNotifySettings._ask_status', lambda win: None):
            from gui.settings.guiNotifySettings import NotifySettings
            notebook = ttk.Notebook(self.root)
            tab = NotifySettings(notebook, None)
            notebook.add(tab, text='Notify')
            notebook.pack()
            self.root.update()
            first = tab._inner.select()
            tab.show_report()
            self.assertEqual(tab._inner.select(), str(tab._inner_pages['notify.status_report']))
            self.assertNotEqual(first, tab._inner.select())


if __name__ == '__main__':
    unittest.main()
