import cli  # noqa: F401  (import order: avoids circular imports)
"""Settings > Converse without a scroll bar (user 22.12., approved sketch 'Einstellungen ohne Scrollbalken',
release CONVERSE>GUI-2-1): the rows with the grey hints side by side made the page 44 px (DejaVu Sans) up to 368 px
(10 % wider fonts, three ports) too wide at 1280x720. Two inner tabs now - this node with the host links, and the
partners with editor and list -, the hints behind ⓘ (same string keys), the state and warning line below both.
Every tab fits at the room of 1280x720 and 1536x810, German and English, normal and 10 % wider fonts, with a long
warning shown. Fields, model and config keys unchanged (tests/test_converse_settings.py)."""
import tkinter.font as tkfont
import unittest
from unittest.mock import patch

from settings_fit_base import PageFitTest, ROOMS
from fit_themes import each_theme  # noqa: E402

LANG = 'gui.settings.settings_base.POPT_CFG.get_guiCFG_language'
HINTS = ('cv_host_enabled_hint', 'cv_hostname_hint', 'cv_axip_hint', 'cv_name_hint', 'cv_host_hint', 'cv_via_hint',
         'cv_tcp_hint', 'cv_tcp_server_hint')


def page_cls():
    from gui.settings.guiConverseSettings import ConverseSettings
    return ConverseSettings


def long_warning(page):
    """ the warning line with a TCP server error, as wide as it gets """
    page._master_warn.configure(text='✕ ' + 'TCP server not running: address already in use 192.0.2.10:10093 ' * 3)


@each_theme      # GUI-2-101: every ttk theme, awdark/awlight where the host has them
class TestConverseFits(PageFitTest):

    def test_fits(self):
        for lang in (0, 1):
            with self.subTest(lang=lang), patch(LANG, return_value=lang):
                self.assertFits(page_cls(), owner=None, prepare=long_warning)

    def test_fits_with_ten_percent_wider_fonts(self):
        for lang in (0, 1):
            with self.subTest(lang=lang), patch(LANG, return_value=lang):
                self.assertFitsWiderFonts(page_cls(), prepare=long_warning)

    def test_fits_in_every_language(self):
        """ U7-8: the limits tab (third inner tab) has the longest labels; every language, 10 % wider fonts """
        from settings_fit_base import all_langs
        self.assertFitsWiderFonts(page_cls(), prepare=long_warning, langs=all_langs())

    def test_list_columns_fit_the_list(self):
        """ GUI-2 tree fit R45: the 8 columns of the partner list (1040 px) were 13-34 px wider than the list """
        from gui.gui_classes import guiCL_fit
        from gui.settings.guiConverseSettings import column_widths
        self.assertLessEqual(sum(column_widths([('a', 600), ('b', 440)], 700)), 700)
        self.assertEqual(min(column_widths([('a', 600), ('b', 40)], 100)), 40)
        sizes = {n: tkfont.nametofont(n).cget('size') for n in guiCL_fit.NAMED_FONTS}
        try:
            guiCL_fit.scale_fonts(self.root, 1.1)
            for room in ROOMS:
                top, page = self.build(page_cls(), *room)
                page._inner.select(1)
                for _ in range(3):
                    top.update()
                tree = page._tree
                total = sum(int(tree.column(c, 'width')) for c in tree.cget('columns'))
                self.assertLessEqual(total - tree.winfo_width(), guiCL_fit.TOLERANCE, room)
        finally:
            for name, size in sizes.items():
                tkfont.nametofont(name).configure(size=size)

    def test_inner_tabs_and_state_line_outside(self):
        _top, page = self.build(page_cls(), *ROOMS[0])
        inner = page._inner
        self.assertEqual([inner.tab(t, 'text').strip() for t in inner.tabs()],
                         [page._get('cv_local'), page._get('cv_partner'), page._get('cv_limits')])
        # the state and warning stay visible whatever inner tab is shown
        for tab in inner.tabs():
            inner.select(tab)
            page.update_idletasks()
            self.assertTrue(page._status.winfo_ismapped())
            self.assertTrue(page._master_warn.winfo_ismapped())

    def test_hints_are_info_icons(self):
        from gui.gui_classes.guiCL_info import INFO
        _top, page = self.build(page_cls(), *ROOMS[0])
        found, labels = [], []

        def walk(w):
            if w.winfo_class() == 'TLabel':
                if w.cget('text') == INFO:
                    found.append(w.info_text)
                else:
                    labels.append(str(w.cget('text')))
            for c in w.winfo_children():
                walk(c)
        walk(page)
        for key in HINTS:
            self.assertTrue(any(page._get(key) in text for text in found), key)
            self.assertNotIn(page._get(key), labels, key)
        # station and AXIP share one ⓘ (CONVERSE>GUI-2-2)
        self.assertIn('\n\n'.join((page._get('cv_station_hint'), page._get('cv_axip_hint'))), found)

    def test_server_state_only_a_dict(self):
        _top, page = self.build(page_cls(), *ROOMS[0])     # owner MagicMock: tcp_server_state() is no dict
        self.assertEqual(page._server_state(), {})
        page._show_master_warning()
        self.assertNotIn('MagicMock', str(page._master_warn.cget('text')))


if __name__ == '__main__':
    unittest.main()
