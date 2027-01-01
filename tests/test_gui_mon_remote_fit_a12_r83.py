import cli  # noqa: F401  (import order: avoids circular imports)
"""
A12 remote monitor (KOORDINATION>GUI-2-178): fit of the hint texts (11 languages, all themes, +10 % fonts; the side
measures as R50 takes them for 1280x720 / 1536x810). The side page 'Monitor' shows 'Monitor: admin only' in the
filter's one-line info row (its room: the R50 page, not wider than Set > CH); the station monitor shows the full
reason in its status line (not wider than the window's minimum width, 560 px). The monitor line of the main window
wraps (text widget). Counter-check: a 3-line sentence in the side's info row does not fit.
"""
import tkinter as tk
from tkinter import font, ttk
import unittest
from unittest import mock

from fnc.str_fnc import get_strTab
from tests.test_gui_side_kanal_mon import DEV_W
from tests.test_gui_side_mon_tabs_r50 import LOWER_PAGE_H, _Mon
from tests.test_gui_side_pages import _themes

STATION_MON_MIN_W = 560     # gui/station_monitor/window.py minsize


class TestHintsFit(_Mon):
    def _each(self, check):
        self.root.deiconify()
        fonts = [font.nametofont(n) for n in ('TkDefaultFont', 'TkTextFont', 'TkHeadingFont')]
        sizes = [f.cget('size') for f in fonts]
        bad = {}
        try:
            for theme in _themes(self.root):
                style = ttk.Style(self.root)
                __import__('fit_themes').ready(style)
                style.theme_use(theme)
                for scale in (1.0, 1.1):
                    for f, size in zip(fonts, sizes):
                        f.configure(size=int(round(size * scale)))
                    for lang in range(11):
                        got = check(lang)
                        if got:
                            bad[f'{theme} x{scale} lang {lang}'] = got
        finally:
            for f, size in zip(fonts, sizes):
                f.configure(size=size)
        return bad

    def _side(self, lang, text=None):
        self.side._getTabStr = lambda k, lang=lang: get_strTab(k, lang)
        with mock.patch('gui.prp.prp_mon_option.POPT_CFG.get_guiCFG_language', return_value=lang):
            frame = tk.Frame(self.root)
            nb = self.build(frame, 8)
            self.side._mon_filter_info_var.set(get_strTab('mon_locked_short', lang) if text is None else text)
            self.root.update()
            w, h = nb.winfo_reqwidth(), nb.winfo_reqheight()
            frame.destroy()
        return (w, h) if w > DEV_W or h > LOWER_PAGE_H else None

    def test_side_page_with_the_locked_line(self):
        self.assertEqual(self._each(self._side), {})

    def test_station_monitor_status_line(self):
        def status(lang):
            lbl = ttk.Label(self.root, anchor='w', text=get_strTab('mon_admin_only', lang))
            w = lbl.winfo_reqwidth()
            lbl.destroy()
            return w if w + 12 > STATION_MON_MIN_W else None
        self.assertEqual(self._each(status), {})

    def test_counter_check_long_text_does_not_fit(self):
        long = '\n'.join([get_strTab('mon_admin_only', 8)] * 3) + ' ' + 'x' * 120
        self.assertIsNotNone(self._side(8, long))


if __name__ == '__main__':
    unittest.main()
