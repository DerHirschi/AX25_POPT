import cli  # noqa: F401  (import order: avoids circular imports)
"""Settings > Web without a scroll bar (user 22.12., approved sketch 'Einstellungen ohne Scrollbalken'): with 10 %
wider fonts the connection column of the BBS web was 13-32 px too high at 1280x720. The functions of the web page
(registration, approval, map, converse, mails, bulletins, map background) are on an inner tab of their own; the
system web has none. Every tab fits at the room of 1280x720 and 1536x810, also with the plain text warning and a
run state shown, in German and English. Fields and config keys unchanged."""
import unittest
from unittest.mock import patch

from fit_rest import Tracker
from settings_fit_base import THEMES, PageFitTest, ROOMS, all_langs


def settings_keys() -> list:
    """ the page keys of the settings window: the room shrinks by the navigation column of each language
    (as DEV-GUI-2 measures, GUI-2>WEB-2) """
    from test_gui_settings_pages_fit import window_pages
    return list(window_pages())


def page_cls():
    from gui.settings.guiWebSettings import WebSettings
    return WebSettings


def warnings_on(page):
    """ plain text allowed in both areas (warning lines) and a run state in every area; System-Web (W3-2): on the
    network without TLS, level public - both red warnings under web.sys.net, the longest form """
    from cfg.web_cfg import AREAS
    for area in AREAS:
        if 'allow_plain' in page._vars[area]:          # System-Web has no such row since W3-2
            page._vars[area]['allow_plain'].set(True)
        if area == 'sys':
            page._vars[area]['host'].set('0.0.0.0')
            page._vars[area]['net'].set('public')
        page._update_hints(area)
        page._run_labels[area].configure(text='Running: listening on 192.0.2.10:10093.')


VIEW = {'running': True,
        'accounts': [{'call': 'MD%dABC' % n, 'state': ('full', 'limited', 'off')[n % 3], 'pw_set': '2026-12-22',
                      'blocked': n == 4} for n in range(1, 10)],
        'open': [{'call': 'MD9XYZ', 'minutes': 30, 'ip': '2001:db8:1234:5678::1'}]}


# title of the System-Web frame in the user DB window (cfg/string_tab_rights.py, r42 after b31ce965): the login
# hint names it; with it the hint gets longest, so the fit is measured with it even before the merge
SYSWEB_TITLE = ('System-Web (Sysop-Zugang)', 'System web (sysop access)', 'Systeem-web (sysop-toegang)',
                'Web système (accès sysop)', 'Systémový web (přístup sysopa)', 'Web systemowy (dostęp sysopa)',
                'Web do sistema (acesso sysop)', 'Web di sistema (accesso sysop)', 'Системный веб (доступ сисопа)',
                'Системний веб (доступ сисопа)', 'Web del sistema (acceso sysop)')


TRACK = Tracker('Settings > Web (System-Web TLS fields, the remote GUI files button, web.sys.net and its '
                'warnings, W3-1/W3-2)')


def ttk_theme(widget) -> str:
    from tkinter import ttk
    return ttk.Style(widget).theme_use()


class TestWebFits(PageFitTest):
    @classmethod
    def tearDownClass(cls):
        TRACK.report()
        super().tearDownClass()

    def setUp(self):
        super().setUp()
        from cfg.string_tab import STR_TABLE
        for p in (patch('web.sysop_accounts.overview', return_value={'accounts': [], 'open': [], 'running': False}),
                  patch.dict(STR_TABLE, {'sysweb_title': STR_TABLE.get('sysweb_title', SYSWEB_TITLE)})):
            p.start()
            self.addCleanup(p.stop)

    def test_fits(self):
        for lang in (0, 1):
            with self.subTest(lang=lang), patch('gui.settings.settings_base.POPT_CFG.get_guiCFG_language',
                                                return_value=lang):
                self.assertFits(page_cls(), prepare=warnings_on)

    def test_fits_with_ten_percent_wider_fonts(self):
        for lang in (0, 1):
            with self.subTest(lang=lang), patch('gui.settings.settings_base.POPT_CFG.get_guiCFG_language',
                                                return_value=lang):
                self.assertFitsWiderFonts(page_cls(), prepare=warnings_on)

    def test_accounts_tab_fits_in_every_language(self):
        """ gap audit A3/A4: the accounts tab (list, seven buttons, state lines) in all languages, both rooms,
        with a full list, a long error line and 10 % wider fonts; in every ttk theme (GUI-2>WEB-1: in classic and
        clam the seventh button was cut by up to 41 px) """
        def filled(page):
            warnings_on(page)
            page._acc_show(VIEW)
            page._acc_done('MD3QWE', 'web_pw_short')
        with patch('web.sysop_accounts.overview', return_value=VIEW):
            self.assertFitsWiderFonts(page_cls(), prepare=filled, langs=all_langs(), themes=THEMES,
                                      tab_keys=settings_keys())

    def test_sys_tab_with_the_tls_button_fits_everywhere(self):
        """ PRIO 100 W3-1 (WEB-74): the System-Web tab with its TLS fields free and the button 'use the remote GUI
        files' - 11 languages x 6 themes, 10 % wider fonts, 1280x720 and 1536x810, plain warning and run state shown;
        the tightest rest goes to the log (FIT-REST) """
        from gui.gui_classes import guiCL_fit

        def filled(page):
            warnings_on(page)
            top = page.winfo_toplevel()
            top.update()
            theme = ttk_theme(page)
            for path in guiCL_fit.each_tab(top):
                TRACK.add((theme, page._lang, top.winfo_width(), path), top)
        self.assertFitsWiderFonts(page_cls(), prepare=filled, langs=all_langs(), themes=THEMES,
                                  tab_keys=settings_keys())
        self.assertGreaterEqual(len(TRACK.rows), len(all_langs()) * 2)

    def test_functions_on_their_own_inner_tab(self):
        from gui.settings import guiWebSettings as mod
        from gui.settings import web_model as wm
        _top, page = self.build(page_cls(), *ROOMS[0])
        self.assertEqual(list(page._inner_tabs), ['bbs'])
        inner = page._inner_tabs['bbs']
        self.assertEqual(len(inner.tabs()), 3)          # connection, functions, accounts (A3/A4)
        funcs = inner.nametowidget(inner.tabs()[1])
        for key in mod.FUNC_KEYS:
            self.assertIn(key, [f['key'] for f in wm.fields('bbs')])
            self.assertIn(page._widgets['bbs'][key], funcs.winfo_children())
        # every field still there, once
        for area in ('bbs', 'sys'):
            self.assertEqual(sorted(page._vars[area]), sorted(f['key'] for f in wm.fields(area)))

    def test_form_unchanged_by_the_layout(self):
        from cfg.popt_config import POPT_CFG
        from gui.settings import web_model as wm
        _top, page = self.build(page_cls(), *ROOMS[0])
        self.assertEqual(page._form_now(), wm.form_from_cfg(POPT_CFG.get_web_cfg()))
        self.assertFalse(page.has_changes())


if __name__ == '__main__':
    unittest.main()
