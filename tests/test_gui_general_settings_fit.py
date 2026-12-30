import cli  # noqa: F401  (import order: avoids circular imports)
"""Settings > General without scroll bars (user 22.12., approved sketch 'Einstellungen ohne Scrollbalken'):
inner tabs location & units, display, saving & shutdown, guestbook, logs; long hints behind ⓘ. Every inner tab
fits at the room the settings window leaves at 1280x720 and 1536x810, also with 10 % wider fonts
(KOORDINATION 22.12.: a host with other fonts failed fit tests). Geometry under xvfb."""
import tkinter as tk
import tkinter.font as tkfont
import unittest
from tkinter import ttk

from test_cfg_general_settings import TabTest
from fit_themes import each_theme  # noqa: E402

# room of a page in the settings window: window minus side navigation, buttons and title
ROOMS = ((1280 - 216, 720 - 110), (1536 - 216, 810 - 110))


@each_theme      # GUI-2-101: every ttk theme, awdark/awlight where the host has them
class TestGeneralFits(TabTest):

    def rebuild(self, width, height):
        from gui.settings.guiGeneralSettings import GeneralSettings
        top = tk.Toplevel(self.root)
        top.geometry(f'{width}x{height}+0+0')
        notebook = ttk.Notebook(top)
        notebook.pack(fill='both', expand=True)
        tab = GeneralSettings(notebook, self.tab._root_win)
        notebook.add(tab, text='x')
        for _ in range(3):
            top.update()
        return top, tab

    def check(self):
        from gui.gui_classes import guiCL_fit
        for width, height in ROOMS:
            top, tab = self.rebuild(width, height)
            self.assertFalse(hasattr(tab, '_scroll'))
            rows = []
            for path in guiCL_fit.each_tab(top):
                rows += [(width, path, row) for row in guiCL_fit.overflow(top)]
                rows += [(width, path, r) for r in guiCL_fit.form_scrolls(top)
                         if r[2] - r[4] > guiCL_fit.TOLERANCE or r[1] - r[3] > guiCL_fit.TOLERANCE]
            self.assertEqual(rows, [])
            top.destroy()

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
        _top, tab = self.rebuild(*ROOMS[0])
        self.assertEqual(list(tab._inner_pages), ['gtab_location', 'cfg_gen_display', 'gtab_save',
                                                  'cfg_gen_guestbook', 'cfg_gen_logs', 'gen_tab_speech'])   # PRIO 193

    def test_hints_are_info_icons(self):
        from gui.gui_classes.guiCL_info import INFO
        _top, tab = self.rebuild(*ROOMS[0])
        found = []

        def walk(w):
            if w.winfo_class() == 'TLabel' and w.cget('text') == INFO:
                found.append(w.info_text)
            for c in w.winfo_children():
                walk(c)
        walk(tab)
        from fnc.str_fnc import get_strTab
        lang = tab._lang if hasattr(tab, '_lang') else 0
        for key in ('cfg_gen_locator_hint', 'cfg_gen_gb_hint', 'cfg_gen_logs_hint', 'cfg_gen_autosave_hint'):
            self.assertIn(get_strTab(key, lang), found, key)


del TabTest     # run the base tests only in their own module

if __name__ == '__main__':
    unittest.main()
