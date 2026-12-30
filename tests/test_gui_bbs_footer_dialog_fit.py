import cli  # noqa: F401  (import order: avoids circular imports)
"""R65 L7 (decision E): the mail footer dialog of the BBS settings fits on 1280x720 - every GUI language, every ttk
theme, normal and 10 % wider fonts, with the longest own line (79 characters) in the grey preview and an error note
shown. No cut widget, no scroll bar; the dialog is not resizable, so its natural size must fit."""
import copy
import os
import tkinter as tk
import tkinter.font as tkfont
import unittest
from tkinter import ttk
from unittest import mock

from bbs_settings_link import DirectLink
from settings_fit_base import THEMES, all_langs
from tests.display_ok import display_ok

TITLE_BAR = 40           # px window decoration
MAX_W, MAX_H = 1280, 720 - TITLE_BAR
LONG = {'on': True, 'full_version': True, 'machine': True, 'bl': True, 'auto': True, 'extra': 'W' * 79}


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class TestFooterDialogFits(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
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
        patch = mock.patch.dict(POPT_CFG._config, {'pms_footer': copy.deepcopy(LONG)})
        patch.start()
        self.addCleanup(patch.stop)

    def misfits(self) -> list:
        from fnc.str_fnc import get_strTab
        from gui.bbs_gui.bbs_settings.footer_group import FooterArea, FooterDialog
        from gui.gui_classes import guiCL_fit
        rows = []
        for lang in all_langs():
            link = DirectLink(mock.Mock())
            area = FooterArea(link)
            area.read(self.root, lambda _ok: None)
            for _ in range(3):
                self.root.update()
            dlg = FooterDialog(self.root, link, area, lambda k, lang=lang: get_strTab(k, lang),
                               lambda k, lang=lang: get_strTab(k, lang, warning=False), lang)
            try:
                for _ in range(3):
                    dlg.update()
                self.assertIn('W' * 79, dlg.group.preview_text())
                dlg._say(get_strTab('bbs_footer_not_saved', lang).format('StaleVersion: pms_footer: base 3, current 4'))
                dlg.update()
                w, h = dlg.winfo_reqwidth(), dlg.winfo_reqheight()
                if w > MAX_W or h > MAX_H:
                    rows.append((lang, 'size', w, h))
                dlg.geometry(f'{w}x{h}+0+0')
                dlg.update()
                rows += [(lang, row) for row in guiCL_fit.overflow(dlg)]
                rows += [(lang, ('scroll',) + r[1:]) for r in guiCL_fit.form_scrolls(dlg)]
            finally:
                dlg.destroy()
        return rows

    def check(self, theme):
        from gui.gui_classes import guiCL_fit
        style = ttk.Style(self.root)
        __import__('fit_themes').ready(style)          # GUI-2-101: awdark/awlight loaded
        if theme not in style.theme_names():
            self.skipTest(f'theme {theme} missing')
        theme0 = style.theme_use()
        style.theme_use(theme)
        sizes = {n: tkfont.nametofont(n).cget('size') for n in guiCL_fit.NAMED_FONTS}
        try:
            self.assertEqual(self.misfits(), [], 'normal fonts')
            guiCL_fit.scale_fonts(self.root, 1.1)
            self.assertEqual(self.misfits(), [], '10 % wider fonts')
        finally:
            for name, size in sizes.items():
                tkfont.nametofont(name).configure(size=size)
            style.theme_use(theme0)


def _theme_test(theme):
    def test(self):
        self.check(theme)
    test.__doc__ = f'mail footer dialog, theme {theme}, every language, normal and +10 % fonts'
    return test


for _theme in THEMES:
    setattr(TestFooterDialogFits, f'test_fits_{_theme}', _theme_test(_theme))


if __name__ == '__main__':
    unittest.main()
