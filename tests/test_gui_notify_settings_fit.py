import cli  # noqa: F401  (import order: avoids circular imports)
"""Settings > Notifications without scroll bars (KOORDINATION round 40, approved sketch 'Einstellungen ohne
Scrollbalken' §1a/§4): inner tabs events, channels, monthly report; long hints behind ⓘ. Every inner tab fits
at the room the settings window leaves at 1280x720 and 1536x810, also with 10 % wider fonts. Geometry under
xvfb (same rooms as test_gui_general_settings_fit)."""
import os
import tkinter as tk
import tkinter.font as tkfont
import unittest
from tkinter import ttk

from unittest.mock import patch

from cfg.popt_config import Main_CFG
from cfg_tmpdir import TmpDataDirMixin
from fit_themes import each_theme  # noqa: E402
from tests.display_ok import display_ok

# room of a page in the settings window: window minus side navigation, buttons and title
ROOMS = ((1280 - 216, 720 - 110), (1536 - 216, 810 - 110))


@unittest.skipUnless(display_ok(), 'no display (use xvfb-run)')
@each_theme      # GUI-2-101: every ttk theme, awdark/awlight where the host has them
class TestNotifyFits(TmpDataDirMixin, unittest.TestCase):
    def setUp(self):                    # same harness as test_gui_notify_settings.TestTab
        super().setUp()
        self.root = tk.Tk()
        self.root.withdraw()
        self.cfg = Main_CFG()
        self._patches = [patch('gui.settings.guiNotifySettings.POPT_CFG', self.cfg),
                         patch('gui.settings.settings_base.POPT_CFG', self.cfg),
                         patch('gui.settings.guiNotifySettings._ask_status', lambda win: None)]
        for p in self._patches:
            p.start()
        self.top, self.tab = self.rebuild(*ROOMS[0])

    def tearDown(self):
        for p in self._patches:
            p.stop()
        self.root.destroy()
        super().tearDown()

    def rebuild(self, width, height):
        from gui.settings.guiNotifySettings import NotifySettings
        top = tk.Toplevel(self.root)
        top.geometry(f'{width}x{height}+0+0')
        notebook = ttk.Notebook(top)
        notebook.pack(fill='both', expand=True)
        tab = NotifySettings(notebook, None)
        notebook.add(tab, text='x')
        for _ in range(3):
            top.update()
        return top, tab

    def check(self):
        from gui.gui_classes import guiCL_fit
        rows = []
        self.top.destroy()
        for width, height in ROOMS:
            top, _tab = self.rebuild(width, height)
            for path in guiCL_fit.each_tab(top):
                rows += [(width, path, row) for row in guiCL_fit.overflow(top)]
                # an inner page smaller than it asks for is cut by the notebook (overflow() does not see that)
                rows += [(width, key, page.winfo_reqwidth() - page.winfo_width(),
                          page.winfo_reqheight() - page.winfo_height())
                         for key, page in _tab._inner_pages.items() if page.winfo_ismapped()
                         and max(page.winfo_reqwidth() - page.winfo_width(),
                                 page.winfo_reqheight() - page.winfo_height()) > guiCL_fit.TOLERANCE]
                rows += [(width, path, r) for r in guiCL_fit.form_scrolls(top)
                         if r[2] - r[4] > guiCL_fit.TOLERANCE or r[1] - r[3] > guiCL_fit.TOLERANCE]
            top.destroy()
        self.assertEqual(rows, [])

    def test_every_inner_tab_fits(self):
        self.check()

    def test_fits_with_ten_percent_wider_fonts(self):
        from gui.gui_classes import guiCL_fit
        sizes = {n: tkfont.nametofont(n).cget('size') for n in guiCL_fit.NAMED_FONTS}
        try:
            guiCL_fit.scale_fonts(self.root, 1.1)
            self.check()
        finally:
            for name, size in sizes.items():
                tkfont.nametofont(name).configure(size=size)

    def test_inner_tabs(self):
        self.assertEqual(list(self.tab._inner_pages), ['notify.events', 'notify.target', 'notify.status_report'])

    def test_hints_are_info_icons(self):
        from gui.gui_classes.guiCL_info import INFO
        found = []

        def walk(w):
            if w.winfo_class() == 'TLabel' and w.cget('text') == INFO:
                found.append(w.info_text)
            for c in w.winfo_children():
                walk(c)
        walk(self.tab)
        for key in ('notify_note', 'notify_report_hint'):
            self.assertIn(self.tab._get(key), found, key)


if __name__ == '__main__':
    unittest.main()
