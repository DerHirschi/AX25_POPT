import cli  # noqa: F401  (import order: avoids circular imports)
"""Settings > Web without a scroll bar (user 22.12., approved sketch 'Einstellungen ohne Scrollbalken'): with 10 %
wider fonts the connection column of the BBS web was 13-32 px too high at 1280x720. The functions of the web page
(registration, approval, map, converse, mails, bulletins, map background) are on an inner tab of their own; the
system web has none. Every tab fits at the room of 1280x720 and 1536x810, also with the plain text warning and a
run state shown, in German and English. Fields and config keys unchanged."""
import unittest
from unittest.mock import patch

from settings_fit_base import PageFitTest, ROOMS


def page_cls():
    from gui.settings.guiWebSettings import WebSettings
    return WebSettings


def warnings_on(page):
    """ plain text allowed in both areas (warning lines) and a run state in every area """
    from cfg.web_cfg import AREAS
    for area in AREAS:
        page._vars[area]['allow_plain'].set(True)
        page._update_hints(area)
        page._run_labels[area].configure(text='Running: listening on 192.0.2.10:10093.')


class TestWebFits(PageFitTest):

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

    def test_functions_on_their_own_inner_tab(self):
        from gui.settings import guiWebSettings as mod
        from gui.settings import web_model as wm
        _top, page = self.build(page_cls(), *ROOMS[0])
        self.assertEqual(list(page._inner_tabs), ['bbs'])
        inner = page._inner_tabs['bbs']
        self.assertEqual(len(inner.tabs()), 2)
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
