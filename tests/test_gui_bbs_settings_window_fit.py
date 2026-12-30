import cli  # noqa: F401  (import order: avoids circular imports)
"""BBS settings window (GUI>KOORDINATION-340 item 1, KOORDINATION>BBS-134): every tab measured in the REAL window
(BBSSettingsMain, fixed 1200x660 with the navigation column, the error line and the buttons), not in the rooms of
the big settings window - in every language and ttk theme, with normal and 10 % wider fonts. No cut widget, no form
scroll bar. The Mail-Server tab is filled as in its own fit test (warning, long state line, 12 users, long user
message). The window reaches the core through a DirectLink over a stand-in BBS. Geometry under xvfb."""
import os
import tkinter as tk
import tkinter.font as tkfont
import unittest
from tkinter import ttk
from types import SimpleNamespace
from unittest import mock

from bbs_settings_link import open_settings_main
from settings_fit_base import THEMES, all_langs, filled_config
from tests.display_ok import display_ok


class _MailMgr:
    """ the mail servers of the stand-in BBS, as the facade bbs.mailsrv_* reads them """

    @staticmethod
    def cfg():
        from cfg.mail_srv_cfg import getNew_mail_srv_cfg
        return getNew_mail_srv_cfg()

    @staticmethod
    def state():
        return {'pop3': {'running': True, 'problem': '', 'bind': '2001:db8:1234:5678::10', 'port': 10094,
                         'clients': 8, 'logged_in': 8, 'tls': True, 'tls_reason': '', 'on': True,
                         'allow_plain': True, 'security': True}}

    @staticmethod
    def users():
        return [{'call': f'MD{n}ABC', 'access': n % 2 == 0, 'pw': n % 3 == 0} for n in range(1, 13)]


def _fill_mail(win):
    from test_gui_bbs_mail_settings_fit import filled, filled_access
    filled(win._tab_list['mail_srv_settings'])
    if 'mail_access_settings' in win._tab_list:         # R70 (N179)
        filled_access(win._tab_list['mail_access_settings'])


class TestBbsWindowFits(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not display_ok():
            raise unittest.SkipTest('no display (use xvfb-run)')
        try:
            cls.root = tk.Tk()
        except tk.TclError:
            raise unittest.SkipTest('Tk not available')
        cls.root.withdraw()

    @classmethod
    def tearDownClass(cls):
        cls.root.destroy()

    def setUp(self):
        from cfg.popt_config import POPT_CFG
        cfg_patch = mock.patch.dict(POPT_CFG._config, filled_config())
        cfg_patch.start()
        self.addCleanup(cfg_patch.stop)
        self.bbs = mock.Mock()
        self.bbs.get_partner_states.return_value = {}
        self.bbs.get_bid.return_value = 1
        self.bbs.mail_servers.return_value = _MailMgr()

    def window(self, theme):
        from gui.bbs_gui.bbs_settings.guiBBS_Settings_Main import BBSSettingsMain
        style = ttk.Style(self.root)
        __import__('fit_themes').ready(style)          # GUI-2-101: awdark/awlight loaded
        style.theme_use(theme)
        root_win = SimpleNamespace(main_win=self.root, style=style, style_name=theme,
                                   toplevel_manager=SimpleNamespace(settings_win=None),
                                   sysMsg_to_monitor=lambda _m: None)
        win = open_settings_main(BBSSettingsMain, root_win, self.bbs)
        win.geometry('1200x660+0+0')
        for _ in range(3):
            win.update()
        _fill_mail(win)
        for _ in range(2):
            win.update()
        return win

    def misfits(self, theme) -> list:
        from cfg.popt_config import POPT_CFG
        from gui.gui_classes import guiCL_fit
        rows = []
        for lang in all_langs():
            with mock.patch.object(POPT_CFG, 'get_guiCFG_language', return_value=lang):
                win = self.window(theme)
                try:
                    for path in guiCL_fit.each_tab(win):
                        rows += [(lang, path, row) for row in guiCL_fit.overflow(win)]
                        rows += [(lang, path, ('scroll',) + r[1:]) for r in guiCL_fit.form_scrolls(win)
                                 if r[2] - r[4] > guiCL_fit.TOLERANCE or r[1] - r[3] > guiCL_fit.TOLERANCE]
                finally:
                    win.destroy()
        return rows

    def check(self, theme):
        from gui.gui_classes import guiCL_fit
        style = ttk.Style(self.root)
        __import__('fit_themes').ready(style)          # GUI-2-101: awdark/awlight loaded
        if theme not in style.theme_names():
            self.skipTest(f'theme {theme} missing')
        theme0 = style.theme_use()
        sizes = {n: tkfont.nametofont(n).cget('size') for n in guiCL_fit.NAMED_FONTS}
        try:
            self.assertEqual(self.misfits(theme), [], 'normal fonts')
            guiCL_fit.scale_fonts(self.root, 1.1)
            self.assertEqual(self.misfits(theme), [], '10 % wider fonts')
        finally:
            for name, size in sizes.items():
                tkfont.nametofont(name).configure(size=size)
            style.theme_use(theme0)


def _theme_test(theme):
    def test(self):
        self.check(theme)
    test.__doc__ = f'every BBS tab in the real window, theme {theme}, every language, normal and +10 % fonts'
    return test


for _theme in THEMES:
    setattr(TestBbsWindowFits, f'test_fits_{_theme}', _theme_test(_theme))


if __name__ == '__main__':
    unittest.main()
