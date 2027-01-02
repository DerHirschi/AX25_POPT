import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""R83-2 D3: the window "User DB sync" (gui/UserDB/guiUserDBsync.py) with the new refusal texts fits - 11 languages
x 6 themes, 100 % and +10 % fonts, in 1280x720 and 1536x810 (window SIZE, a desktop bar and the title bar off):
the longest cases - NAK not-partner cut and unsigned, the own call at the link with the longest SSID, once without
our PRP login there ('no PRP login at the other station') and once with it ('no partner or no right userdb_sync
there') - in the status line (wraps; the head leaves it out then, not twice): never wider than the same page
without them, in both screens, nothing cut that is not cut without them, no scroll bar. The tightest rest (and
the window's own) goes to the log.
Geometry under xvfb, the fake port of tests/test_userdb_sync_window. Calls invented (MD<n>xxx)."""
import sys
import tkinter as tk
import tkinter.font as tkfont
import unittest
from tkinter import ttk
from unittest import mock

from fit_themes import AWTHEMES, BUILT_IN, THEMES, ready
from settings_fit_base import all_langs
from tests.display_ok import display_ok
from tests.test_userdb_sync_window import FakePort, FakeRoot

AT_LINK = 'MD2AAA-15'
ERROR = 'nak:not-partner:unsi'          # as the facade cuts it (ERROR_MAX)
SCREENS = ((1280, 720), (1536, 810))
BAR = 110                               # px of the screen a desktop bar and the title bar may take


@unittest.skipUnless(display_ok(), 'no display (use xvfb-run)')
class TestRefusalTextsFit(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            cls.root = tk.Tk()
        except tk.TclError as ex:
            raise unittest.SkipTest(f'Tk not available: {ex}')
        cls.root.withdraw()

    @classmethod
    def tearDownClass(cls):
        cls.root.destroy()

    def window(self, lang, login):
        """ login None: the window without an error (the same page), the baseline of this language and theme """
        from gui.UserDB.guiUserDBsync import open_sync_window
        port = FakePort(rows=20)
        port.link.update(error=ERROR if login is not None else '', own=AT_LINK, login=login)
        with mock.patch('gui.guiToplevelBase.POPT_CFG.get_guiCFG_language', return_value=lang):
            win = open_sync_window(FakeRoot(self.root), 'MD2BBB', port=port)
            m = win._model
            if login is not None:
                m._say(m.error_text(ERROR), ok=False)
            win._show()
        return win, m

    def measure(self, win):
        from gui.gui_classes import guiCL_fit
        from gui.UserDB.guiUserDBsync import SIZE
        win.update_idletasks()
        w, h = win.winfo_reqwidth(), win.winfo_reqheight()
        win.geometry(f'{SIZE[0]}x{SIZE[1]}')
        win.update_idletasks()
        return w, h, {where for where, _dx, _dy in guiCL_fit.overflow(win)}

    def test_fits(self):
        """ the texts wrap (never wider than the window without them), the window stays in both screens, nothing
            cut that is not cut without them; the window without them fits its SIZE too (R83-2: 980x600, before
            920x560 was short at +10 % in 'classic' and Russian) """
        from gui.gui_classes import guiCL_fit
        from fnc.str_fnc import get_strTab
        self.assertEqual(THEMES, BUILT_IN + AWTHEMES, 'POPT_FUNK_AWTHEMES_DIR: the six themes')
        sizes = {n: tkfont.nametofont(n).cget('size') for n in guiCL_fit.NAMED_FONTS}
        style = ttk.Style(self.root)
        self.assertEqual(ready(style), THEMES)
        old_theme = style.theme_use()
        rest, cut, seen = {}, [], 0

        def note(what, value, where):
            if what not in rest or value < rest[what][0]:
                rest[what] = (value, where)
        try:
            for scale in (1.0, 1.1):
                for theme in THEMES:
                    for name, size in sizes.items():
                        tkfont.nametofont(name).configure(size=size)
                    guiCL_fit.scale_fonts(self.root, scale)
                    style.theme_use(theme)
                    for lang in all_langs():
                        win, _m = self.window(lang, None)
                        try:
                            w0, h0, cut0 = self.measure(win)
                        finally:
                            win.destroy_win()
                        from gui.UserDB.guiUserDBsync import SIZE
                        note('base width', SIZE[0] - w0, (scale, theme, lang))
                        note('base height', SIZE[1] - h0, (scale, theme, lang))
                        for login in (False, True):
                            where = (scale, theme, lang, 'no login' if login is False else 'login')
                            win, m = self.window(lang, login)
                            try:
                                key = 'sync_win_err_not_logged_in' if login is False \
                                    else 'sync_win_err_not_partner_own'
                                want = get_strTab(key, lang).format(AT_LINK)
                                self.assertIn(want, m.message, where)
                                self.assertIn(want, win._status.cget('text'), where)
                                self.assertNotIn(want, win._head.cget('text'), where)     # not twice
                                seen += 1
                                w, h, cut1 = self.measure(win)
                            finally:
                                win.destroy_win()
                            note('wider than without', max(w0, SIZE[0]) - w, where)
                            note('taller than without', h0 - h, where)
                            for sw, sh in SCREENS:
                                note(f'screen {sw}x{sh}', min(sw - 100 - w, sh - BAR - h), where)
                            cut += [(where, c) for c in sorted(cut1 - cut0)]
        finally:
            for name, size in sizes.items():
                tkfont.nametofont(name).configure(size=size)
            style.theme_use(old_theme)
        print('\nUser DB sync window (refusal texts), tightest rest (px): ' + ', '.join(
            f'{what} {value} {where}' for what, (value, where) in sorted(rest.items())), file=sys.stderr)
        self.assertEqual(seen, 2 * 2 * len(THEMES) * len(all_langs()))
        self.assertEqual({what: v for what, (v, _w) in rest.items() if v < 0 and what != 'taller than without'}, {})
        self.assertEqual(cut[:5], [], f'{len(cut)} cut')

if __name__ == '__main__':
    unittest.main()
