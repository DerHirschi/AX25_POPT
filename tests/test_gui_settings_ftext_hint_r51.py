"""R51 (KOORDINATION, 1200-px pages): the hint on Settings > F-Text wrapped at a fixed 1000 px and was cut by
12-19 px at the factory window size 1200x660 (NL/RU/PT/ES, +10 % fonts). It wraps at the page width now. Checked in
the real settings window at 1200x660, 1280x720 and 1536x810, 11 languages, +10 % fonts, every F tab; the other wide
pages (port, beacon, converse) have no cut there either. Needs a display (xvfb)."""
import cli  # noqa: F401  (import order: avoids circular imports)
import unittest
from unittest.mock import patch

import gui.settings.port_settings.device_model  # noqa: F401  (patched in the nav window)
import test_gui_settings_nav as nav
from settings_fit_base import all_langs
from test_bbs_settings_bs3 import wider_fonts

SIZES = ((1200, 660), (1280, 720), (1536, 810))
PAGES = ('F-Text', 'port', 'beacon_settings', 'converse_settings')


class TestWidePagesAt1200(nav._Window):

    def cuts(self, langs, sizes, pages):
        from cfg.popt_config import POPT_CFG
        from gui.gui_classes import guiCL_fit
        rows = []
        with wider_fonts(self.root):
            for lang in langs:
                with patch.object(POPT_CFG, 'get_guiCFG_language', return_value=lang):
                    for size in sizes:
                        win = self.window(lang, size)
                        for name in pages:
                            win._tabControl.select(name)
                            for _ in range(3):
                                win.update()
                            for path in guiCL_fit.each_tab(win._tabControl.page(name)):
                                for _ in range(2):
                                    win.update()
                                rows += [(lang, size, name, path, r) for r in guiCL_fit.overflow(win)]
                        win.destroy()
        return rows

    def test_ftext_hint_inside_the_page(self):
        self.assertEqual(self.cuts(all_langs(), SIZES[:1], ('F-Text',)), [])

    def test_ftext_hint_wraps_at_the_page_width(self):
        from cfg.popt_config import POPT_CFG
        with patch.object(POPT_CFG, 'get_guiCFG_language', return_value=2):
            win = self.window(2, SIZES[0])
            win._tabControl.select('F-Text')
            for _ in range(3):
                win.update()
            page = win._tabControl.page('F-Text')
            wrap = int(page._hint.cget('wraplength'))
            self.assertLessEqual(wrap, page.winfo_width())
            self.assertGreater(wrap, page.winfo_width() - 40)
            win.geometry('1536x810')
            for _ in range(3):
                win.update()
            self.assertGreater(int(page._hint.cget('wraplength')), wrap)     # follows a larger window
            win.destroy()

    def test_wide_pages_no_cut(self):
        self.assertEqual(self.cuts((0, 2, 6, 8, 10), SIZES, PAGES), [])


if __name__ == '__main__':
    unittest.main()
