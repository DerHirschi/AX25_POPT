"""
B7 (R83): the events page of Settings > Notifications got a category (held mails). test_gui_notify_settings_fit
measures the page in the GUI language of the test only (and the page is PENDING in test_gui_settings_pages_fit):
here the HEIGHT of every inner page (a category is one more row) in all 11 languages, every theme, +10 % fonts, both
rooms (1280x720, 1536x810). R83 (KOORDINATION, GUI-2): also the WIDTH - at +10 % three languages (7, 9, 10 of
all_langs) were 7 px too wide on the events page (before B7 already); every page, every language, both rooms, cut
widgets (guiCL_fit.overflow) included. Harness of test_gui_notify_settings_fit.
"""
import cli  # noqa: F401  (import order)
import tkinter.font as tkfont
from tkinter import ttk
import unittest
from unittest.mock import patch

from fit_themes import each_theme
from settings_fit_base import all_langs
from test_gui_notify_settings_fit import ROOMS, TestNotifyFits


@each_theme
class NotifyFitsAllLangs(TestNotifyFits):
    test_every_inner_tab_fits = None            # run in their own module
    test_fits_with_ten_percent_wider_fonts = None
    test_inner_tabs = None
    test_hints_are_info_icons = None

    def test_fit_all_languages_wider_fonts(self):
        from gui.gui_classes import guiCL_fit
        sizes = {n: tkfont.nametofont(n).cget('size') for n in guiCL_fit.NAMED_FONTS}
        rows, seen = [], 0
        self.top.destroy()
        try:
            guiCL_fit.scale_fonts(self.root, 1.1)
            for lang in all_langs():
                with patch.object(self.cfg, 'get_guiCFG_language', return_value=lang):
                    for width, height in ROOMS:
                        top, tab = self.rebuild(width, height)
                        for _path in guiCL_fit.each_tab(top):
                            rows += [(lang, height, key, page.winfo_reqheight() - page.winfo_height())
                                     for key, page in tab._inner_pages.items() if page.winfo_ismapped()
                                     and page.winfo_reqheight() - page.winfo_height() > guiCL_fit.TOLERANCE]
                        top.destroy()
                        seen += 1
        finally:
            for name, size in sizes.items():
                tkfont.nametofont(name).configure(size=size)
            self.top, self.tab = self.rebuild(*ROOMS[0])
        self.assertEqual(seen, len(all_langs()) * len(ROOMS))
        self.assertEqual(rows, [])

    def test_fit_width_all_languages_wider_fonts(self):
        from gui.gui_classes import guiCL_fit
        sizes = {n: tkfont.nametofont(n).cget('size') for n in guiCL_fit.NAMED_FONTS}
        rows, seen, rest = [], 0, None
        self.top.destroy()
        try:
            guiCL_fit.scale_fonts(self.root, 1.1)
            for lang in all_langs():
                with patch.object(self.cfg, 'get_guiCFG_language', return_value=lang):
                    for width, height in ROOMS:
                        top, tab = self.rebuild(width, height)
                        for path in guiCL_fit.each_tab(top):
                            rows += [(lang, width, path, row) for row in guiCL_fit.overflow(top)]
                            for key, page in tab._inner_pages.items():
                                if not page.winfo_ismapped():
                                    continue
                                over = page.winfo_reqwidth() - page.winfo_width()
                                rest = -over if rest is None else min(rest, -over)
                                if over > guiCL_fit.TOLERANCE:
                                    rows.append((lang, width, key, over))
                        top.destroy()
                        seen += 1
        finally:
            for name, size in sizes.items():
                tkfont.nametofont(name).configure(size=size)
            self.top, self.tab = self.rebuild(*ROOMS[0])
        print(f"\nFIT-REST notify width {ttk.Style(self.root).theme_use()}: {rest} px")
        self.assertEqual(seen, len(all_langs()) * len(ROOMS))
        self.assertEqual(rows, [])



del TestNotifyFits

if __name__ == '__main__':
    unittest.main()
