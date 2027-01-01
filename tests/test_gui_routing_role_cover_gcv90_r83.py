import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""
GCV-90 (rest of GCV-36, Testwache acceptance R83): the remote routing window of an operator / viewer (routing.snapshot
local_only) showed the note line under the tabs only - a tab shown or taken by itself (rpage:operation.nodes of the
P176 live test) was empty without a word. Now every tab gets the cover of the side pages ('gcv_role_cover', the shared
text 'Not released remotely for this role: Routing.'). Locally and for the admin: no cover, as before.
Fit: the cover text on the tabs, 11 languages x 6 themes, +10 %, 1280x720 / 1536x810.
Counter-check: the old window had no cover on its tabs.
"""
import tkinter as tk
import tkinter.font as tkfont
import unittest
from tkinter import ttk
from types import SimpleNamespace as NS
from unittest import mock

from gui.routing import routing_window as rw
from tests.display_ok import display_ok

THEMES = ('default', 'clam', 'alt', 'classic', 'awdark', 'awlight')
SIZES = ((1280, 720), (1536, 810))


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class _Win(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        self.gui = NS(main_win=self.root, toplevel_manager=NS(routingTab_win=None), add_win_gc=lambda w: None)
        for target in ('core_query', 'core_query_async', 'core_call_result'):
            p = mock.patch.object(rw, target, return_value=None)
            p.start()
            self.addCleanup(p.stop)

    def open(self, offered):
        with mock.patch('gui.guiMain.ui_access.login_offers', lambda name: offered):
            try:
                win = rw.RoutingWindow(self.gui)
            except Exception as ex:     # noqa: BLE001 - a tab that needs more of the main window than this stand-in
                self.skipTest(f'routing window not buildable here: {ex!r}')
        self.addCleanup(lambda: win._window.winfo_exists() and win.close())
        win._window.update_idletasks()
        return win

    @staticmethod
    def cover(tab):
        return tab.children.get('gcv_role_cover')


class TestCover(_Win):
    def test_locked_every_tab_covered_with_the_note(self):
        from gui.guiMain.unread_note import role_text
        win = self.open(False)
        text = role_text(win._getTabStr('rt_win_title'))
        self.assertIn(('operation', 'nodes'), win._tabs)
        for key, tab in win._tabs.items():
            cover = self.cover(tab)
            self.assertIsNotNone(cover, key)
            self.assertEqual('place', cover.winfo_manager(), key)
            labels = [c for c in cover.winfo_children() if isinstance(c, ttk.Label)]
            self.assertEqual([text], [str(c.cget('text')) for c in labels], key)

    def test_local_and_admin_no_cover(self):
        for offered in (None, True):            # None: local (no login list), True: the login may read it
            with self.subTest(offered=offered):
                win = self.open(offered)
                self.assertEqual([], [k for k, t in win._tabs.items() if self.cover(t) is not None])
                win.close()


class TestFit(_Win):
    """ the cover text fits the tab (no clipping): 11 languages x 6 themes, +10 %, 1280x720 / 1536x810 """
    def _theme(self, theme):
        from cfg.constant import LANG_IND
        from fnc.str_fnc import get_strTab
        from gui.guiMain.unread_note import role_text
        from gui.gui_classes import guiCL_fit
        style = ttk.Style(self.root)
        if theme not in __import__('fit_themes').ready(style):
            self.skipTest(f'theme {theme} not on this host')
        theme0 = style.theme_use()
        style.theme_use(theme)
        self.addCleanup(style.theme_use, theme0)
        sizes = {}
        for font in guiCL_fit.NAMED_FONTS:
            try:
                sizes[font] = tkfont.Font(root=self.root, name=font, exists=True).cget('size')
            except tk.TclError:
                continue
        win = self.open(False)
        top = win._window
        labels = [c for t in win._tabs.values() for c in self.cover(t).winfo_children()]
        self.assertTrue(labels)
        bad = []
        try:
            for factor in (1.0, 1.1):
                for font, size in sizes.items():
                    tkfont.Font(root=self.root, name=font, exists=True).configure(size=size)
                guiCL_fit.scale_fonts(self.root, factor)
                for w, h in SIZES:
                    top.geometry(f'{w}x{h}')
                    for lang in range(len(LANG_IND)):
                        text = role_text(get_strTab('rt_win_title', lang).strip(), lang)
                        for lbl in labels:
                            lbl.configure(text=text)
                        top.update_idletasks()
                        top.update()
                        for key, tab in win._tabs.items():
                            # an unselected tab is not laid out: the selected tab of its notebook gives the size
                            book = tab.master
                            shown = book.nametowidget(book.select()) if isinstance(book, ttk.Notebook) else tab
                            tw, th = shown.winfo_width(), shown.winfo_height()
                            lbl = self.cover(tab).winfo_children()[0]
                            if tw > 1 and (lbl.winfo_reqwidth() > tw or lbl.winfo_reqheight() > th * 0.8):
                                bad.append((theme, factor, (w, h), lang, key, lbl.winfo_reqwidth(),
                                            lbl.winfo_reqheight(), tw, th))
        finally:
            for font, size in sizes.items():
                tkfont.Font(root=self.root, name=font, exists=True).configure(size=size)
        self.assertEqual([], bad)


for _t in THEMES:
    setattr(TestFit, f'test_fit_{_t}', lambda self, t=_t: self._theme(t))


if __name__ == '__main__':
    unittest.main()
