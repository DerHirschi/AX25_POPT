"""KOORDINATION>GUI-2-176 (R83): the band 'connection to the core lost (why, hh:mm)' of the remote GUI's main
window fits: 11 languages x every theme (fit_themes) x +10 % fonts x 1280x720 / 1536x810, with the longest reason
of every language; nothing cut, the band stays low (it wraps, it never widens the window) and the button
'Reconnect ...' keeps its full text. The tightest rest is printed. Needs a display (xvfb)."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import time
import tkinter as tk
import unittest
from tkinter import ttk

SIZES = ((1280, 720), (1536, 810))
BAND_MAX_H = 90             # px: three lines of the heading font at +10 % and the padding
REST = {}


def _shown(win, timeout=3.0) -> bool:
    end = time.monotonic() + timeout
    while not win.winfo_viewable() and time.monotonic() < end:
        win.update()
        time.sleep(0.02)
    return bool(win.winfo_viewable())


class Fit(unittest.TestCase):
    def test_band_fits_all_langs_themes(self):
        import fit_themes
        from cfg.string_tab import STR_TABLE
        from gui.remote_connect.connect_model import WHY_KEYS
        from gui.gui_classes.guiCL_fit import fit_report
        from gui.remote_connect.lost_banner import LostBanner
        from settings_fit_base import all_langs
        from test_bbs_settings_bs3 import wider_fonts
        try:
            root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.addCleanup(root.destroy)
        root.withdraw()
        style = ttk.Style(root)
        themes = fit_themes.ready(style)
        rows, heights = [], []
        with wider_fonts(root):
            for theme in themes:
                style.theme_use(theme)
                for lang in all_langs():
                    def tr(key, _l=lang):
                        row = STR_TABLE.get(key)
                        return row[_l] if row and len(row) > _l else (row[1] if row else key)
                    why = max((tr(k) for k in set(WHY_KEYS.values()) | {'rcon_why_other'}), key=len)
                    win = tk.Toplevel(root)
                    pane = ttk.Frame(win)
                    pane.pack(fill='both', expand=True)
                    band = LostBanner(win, tr, lambda: None, before=pane)
                    band.show(why, '23:59', asks_password=(lang % 2 == 0))
                    win.deiconify()
                    if not _shown(win):
                        win.destroy()
                        self.skipTest('this host shows no new window (Win test VM): nothing to measure')
                    rows += [(theme, lang, r) for r in fit_report(win, SIZES)]
                    for size in SIZES:
                        win.geometry(f'{size[0]}x{size[1]}')
                        win.update()
                        heights.append((band.frame.winfo_height(), theme, lang, size))
                        btn = band.button
                        self.assertGreaterEqual(btn.winfo_width(), btn.winfo_reqwidth(), (theme, lang, size))
                        key = (f'{size[0]}x{size[1]}', theme)
                        rest = (size[0] - band.frame.winfo_reqwidth(), size[1] - band.frame.winfo_reqheight())
                        old = REST.get(key, rest)
                        REST[key] = (min(old[0], rest[0]), min(old[1], rest[1]))
                    win.destroy()
        tight = min(REST.items(), key=lambda kv: min(kv[1]))
        tallest = max(heights)
        print(f'\nFIT GUI-2-176 band: {len(REST)} size x theme, tightest rest {tight[1]} px at {tight[0]}, '
              f'tallest band {tallest[0]} px ({tallest[1]}, lang {tallest[2]}, {tallest[3]})')
        self.assertEqual(rows, [])
        self.assertLessEqual(tallest[0], BAND_MAX_H, tallest)
        self.assertEqual(len(REST), len(themes) * len(SIZES))


if __name__ == '__main__':
    unittest.main()
