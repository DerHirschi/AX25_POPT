"""
GCV-55: the note 'charset <call> -> <enc> (automatic)' in the lower status bar (ConnStatusBar.show_charset_note)
fits in all 11 languages x 6 themes, with the bar font +10 %, in the bar room of both main window sizes
(1280x720 and 1536x810 with the factory divider, as tests/test_gui_r65_fit_f3.py): the bar may take a second line,
the note, the time and the encoding stay inside the bar; a note too wide is shortened with '…' (whole text in the
tooltip), on the wide room it is whole. The note goes away after CHARSET_NOTE_S.
"""
import cli  # noqa: F401  (import order: avoids circular imports)

import math
import tkinter as tk
import unittest
from tkinter import ttk
from unittest import mock

from gui.gui_classes import guiCL_fit
from gui.guiMain.frames import guiMain_ConnStatusFrame as M
from gui.guiMain.frames.statusbar_compact import STAT_BAR_SIZE
from tests.test_gui_main_status_bars import _Gui

ROOMS = (280, 536)                  # bar room at 1280x720 and 1536x810 (factory divider, tests/test_gui_r65_fit_f3)
THEMES = ('default', 'clam', 'alt', 'classic', 'awdark', 'awlight')
LANGS = range(11)
CALL, ENC = 'MD1ABC-15', 'UTF-8'    # the longest call form with the longest usual charset name


class TestCharsetNoteFit(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError:
            self.skipTest('Tk not available')
        self.addCleanup(self.root.destroy)
        self.style = ttk.Style(self.root)
        __import__('fit_themes').ready(self.style)

    def bar(self, room, theme, lang):
        self.style.theme_use(theme)
        holder = ttk.Frame(self.root, width=room, height=80)
        holder.pack_propagate(False)
        holder.pack(anchor='w')
        bar = M.ConnStatusBar(_Gui(self.root), holder)
        bar.pack(fill='x')
        with mock.patch.object(M, 'core_query', return_value=None):
            bar.update_station_info()
        bar._stat_info_timer_var.set('00:00:00')
        with mock.patch.object(M.POPT_CFG, 'get_guiCFG_language', return_value=lang):
            bar.show_charset_note((CALL, ENC))
        self.root.update()
        bar.apply_size(size=int(math.ceil(STAT_BAR_SIZE * 1.1)))
        self.root.update()
        bar.update_charset_note()               # the 1-s tasker fits the note to the room
        self.root.update()
        return bar

    def test_fits_all_languages_themes_rooms(self):
        worst = None
        for room in ROOMS:
            for theme in THEMES:
                for lang in LANGS:
                    bar = self.bar(room, theme, lang)
                    try:
                        self.assertTrue(bar.cs_label.winfo_ismapped(), (room, theme, lang))
                        right = bar.winfo_rootx() + bar.winfo_width() + guiCL_fit.TOLERANCE
                        for w in (bar.cs_label, bar._tail):
                            edge = w.winfo_rootx() + w.winfo_width()
                            self.assertLessEqual(edge, right, (room, theme, lang, bar._cs_var.get()))
                            gap = right - edge
                            worst = gap if worst is None else min(worst, gap)
                        self.assertLessEqual(bar.winfo_reqwidth(), room + guiCL_fit.TOLERANCE,
                                             (room, theme, lang))
                    finally:
                        bar.master.destroy()
        self.assertIsNotNone(worst)

    def test_whole_text_on_the_wide_room(self):
        for lang in LANGS:
            bar = self.bar(536, 'default', lang)
            try:
                self.assertEqual(bar._cs_var.get(), bar._cs_full, lang)
            finally:
                bar.master.destroy()

    def test_note_goes_away(self):
        bar = self.bar(536, 'default', 1)
        self.assertIn(CALL, bar._cs_var.get())
        self.assertIn(ENC, bar._cs_var.get())
        bar._cs_until = 0
        bar.update_charset_note()
        self.root.update()
        self.assertEqual(bar._cs_var.get(), '')
        self.assertFalse(bar.cs_label.winfo_ismapped())


if __name__ == '__main__':
    unittest.main()
