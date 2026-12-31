import cli  # noqa: F401  (import order: avoids circular imports)
"""
GCV-30 GUI part (KOORDINATION>GUI-2-181): a remote login whose role may not read the APRS messages (aprs.msg_pool not
in its query list: operator / viewer) saw an empty side tab APRS and an empty message window without a word. Now both
say 'Not released remotely for this role: APRS messages.' (the shared text of
unread_note.role_text / role_refused, the GCV-20 note line in the window); locally and for a login with the query as before ('No APRS messages'). Fit: the
side tab's status line (wrapped at WRAP) is not higher than with the texts it had, the window's heading line fits
the window's minimum width - 11 languages, all themes, +10 % fonts. Counter-check: the old code showed the empty text.
Calls MD<n>xxx.
"""
import tkinter as tk
from tkinter import font, ttk
import unittest
from types import SimpleNamespace as NS
from unittest import mock

from fnc.str_fnc import get_strTab
from gui.guiMain import ui_access


def login(test, names):
    client = NS(query_names=None if names is None else frozenset(names))
    p = mock.patch.object(ui_access, '_MAIN_CLIENT', [client])
    p.start()
    test.addCleanup(p.stop)


class TestNotOffered(unittest.TestCase):
    def test_only_a_remote_list_without_the_query(self):
        from gui.aprs import aprs_ui
        login(self, None)
        self.assertFalse(aprs_ui.not_offered(None, 'aprs.msg_pool'))       # local
        login(self, {'aprs.msg_pool'})
        self.assertFalse(aprs_ui.not_offered(None, 'aprs.msg_pool'))       # remote admin
        login(self, {'channels'})
        self.assertTrue(aprs_ui.not_offered(None, 'aprs.msg_pool'))        # remote operator / viewer


class _Tk(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError:
            self.skipTest('Tk not available')
        self.root.withdraw()

    def tearDown(self):
        self.root.destroy()


class TestSideTab(_Tk):
    def view(self):
        from gui.aprs.aprs_side_view import APRSMsgSideView
        marks = NS(refresh=lambda: None, is_new=lambda k, ts: False, until=lambda k: 0.0, get=lambda k, d=0.0: 0.0)
        with mock.patch('gui.aprs.aprs_side_view.aprs_ui.kept', lambda *a, **k: None), \
                mock.patch('gui.aprs.aprs_side_view.aprs_ui.cfg', lambda w: NS(get_stat_CFG_keys=lambda: [])):
            v = APRSMsgSideView(self.root, NS(), lambda k: get_strTab(k, 0), marks=marks)
            v.refresh()
        return v

    def test_role_locked_says_so(self):
        from gui.guiMain.unread_note import role_text
        login(self, {'channels'})
        view = self.view()
        self.assertEqual(view._locked.cget('text'), role_text(get_strTab('aprs_mw_title', 0)))
        self.assertTrue(view._locked.winfo_manager())               # over the empty list

    def test_local_and_admin_as_before(self):
        for names in (None, {'aprs.msg_pool'}):
            login(self, names)
            view = self.view()
            self.assertEqual(view._state.cget('text'), get_strTab('aprs_side_empty', 0))
            self.assertIsNone(view._locked)


class TestWindow(unittest.TestCase):
    def test_heading_says_so_without_conversation(self):
        from gui.aprs.guiAPRS_SMS import guiAPRS_msg_win as mw
        noted = []
        win = NS(_refresh_job=1, _gone=lambda: False, _mark_bulletins_read=lambda: None,
                 _pool=lambda: {'message': [], 'bulletin': []}, _fill_conversations=lambda m: None,
                 _fill_thread=lambda m: None, _fill_bulletins=lambda b: None, _conv_key=None)
        with mock.patch('gui.guiMain.unread_note.role_refused', lambda w, what: noted.append(what)):
            login(self, {'channels'})
            mw.APRSMessageWindow._refresh(win)
            login(self, {'aprs.msg_pool'})
            mw.APRSMessageWindow._refresh(win)
        self.assertEqual(noted, [mw._tr('aprs_mw_title')])          # the GCV-20 note line of the window


class TestFit(_Tk):
    def test_hint_fits_all_languages_themes_wider_fonts(self):
        from gui.aprs.aprs_side_view import WRAP
        from tests.test_gui_side_pages import _themes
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
                        def high(text):
                            lbl = ttk.Label(self.root, text=text, wraplength=WRAP, justify='left')
                            h = lbl.winfo_reqheight()
                            lbl.destroy()
                            return h
                        from gui.guiMain.unread_note import role_text
                        hint = role_text(get_strTab('aprs_mw_title', lang), lang)
                        # the overlay in the empty list: within its 8 rows (below the heading), the tab keeps its size
                        had = 6 * font.nametofont('TkDefaultFont').metrics('linespace')
                        if high(hint) > had:
                            bad[f'{theme} x{scale} lang {lang} side'] = (high(hint), had)
                        # the window: the GCV-20 note line, wrapped at the window width (900 px less the padding)
                        line = ttk.Label(self.root, text=hint, wraplength=900 - 16)
                        if line.winfo_reqheight() > 2 * font.nametofont('TkDefaultFont').metrics('linespace') + 4:
                            bad[f'{theme} x{scale} lang {lang} window'] = line.winfo_reqheight()
                        line.destroy()
        finally:
            for f, size in zip(fonts, sizes):
                f.configure(size=size)
        self.assertEqual(bad, {})



if __name__ == '__main__':
    unittest.main()
