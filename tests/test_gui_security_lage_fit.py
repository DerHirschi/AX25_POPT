import cli  # noqa: F401  (import order: avoids circular imports)
from tests.display_ok import display_ok
"""Security Center, situation tab "Lage" without cut widgets at 1280x720 and 1536x810, also with wider fonts (user
22.12., approved sketch 'Einstellungen ohne Scrollbalken'; GUI smoke on vps with DejaVu Sans: Lage +10 px, +15 px
with 10 % wider fonts). The state sentence and the to-do list stay on the tab itself (DEV-Security, B-0318); the
newest changes and the recent events share an inner notebook below the to-do list, the lists in it shrink before
anything else does. All eleven GUI languages, normal and 10 % wider fonts, a calm, a busy and an unreadable state."""
import os
import time
import tkinter as tk
import tkinter.font as tkfont
import unittest
from tkinter import ttk
from unittest.mock import MagicMock, patch

from cfg.constant import LANG_IND

SIZES = ((1280, 720), (1536, 810))
LANG = 'gui.security.model.POPT_CFG.get_guiCFG_language'
MIN_LIST = 80       # px: header and at least three rows of a list in the inner notebook
from fit_themes import THEMES  # noqa: E402  built in + awdark/awlight where the host has awthemes (GUI-2-101)


def _snapshots():
    now = time.time()
    notices = [dict(id=i, severity='warn', state='open', last=now - i, area='security', text='notice %d ' % i * 6)
               for i in range(12)]
    busy = {'status': {'running': True, 'enabled': True, 'events_1h': 999, 'bans': 12, 'notices_open': 12},
            'alerts': [{'t': now - 60}], 'bans': [{'start': now - 300}], 'notices': notices}
    return (('calm', {'status': {'running': True, 'enabled': True}, 'notices': notices}),
            ('busy', busy),
            ('unreadable', {'notices': notices}))


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class TestSecurityLageFits(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        try:
            cls.root = tk.Tk()
        except tk.TclError:
            raise unittest.SkipTest('Tk not available')
        cls.root.withdraw()

    @classmethod
    def tearDownClass(cls):
        cls.root.destroy()

    def build(self, width, height, snap):
        from gui.security.tab_overview import OverviewTab
        top = tk.Toplevel(self.root)
        top.geometry(f'{width}x{height}+0+0')
        self.addCleanup(top.destroy)
        ttk.Label(top, text='status').pack(side=tk.BOTTOM, fill=tk.X, padx=8, pady=(0, 4))
        book = ttk.Notebook(top)
        book.pack(fill=tk.BOTH, expand=True, padx=4, pady=4)
        tab = OverviewTab(book, MagicMock())
        book.add(tab, text='Lage')
        tab.update_snapshot(snap)
        for _ in range(3):
            top.update()
        return top, tab

    def misfits(self):
        from gui.gui_classes import guiCL_fit
        rows = []
        style = ttk.Style(self.root)
        __import__('fit_themes').ready(style)          # GUI-2-101: awdark/awlight loaded
        theme0 = style.theme_use()
        try:
            for theme in [t for t in THEMES if t in style.theme_names()]:
                style.theme_use(theme)
                for lang in range(len(LANG_IND)):           # all GUI languages (GUI>GUI-2-8)
                    with patch(LANG, return_value=lang):
                        for name, snap in _snapshots():
                            for width, height in SIZES:
                                top, tab = self.build(width, height, snap)
                                for path in guiCL_fit.each_tab(top):
                                    top.update()
                                    rows += [(theme, lang, name, width, path, r) for r in guiCL_fit.overflow(top)]
                                    for tree in (tab._changes, tab._events):
                                        if tree.winfo_ismapped() and tree.winfo_height() < MIN_LIST:
                                            rows.append((theme, lang, name, width, path, 'list',
                                                         tree.winfo_height()))
                                top.destroy()
        finally:
            style.theme_use(theme0)
        return rows

    def test_fits(self):
        self.assertEqual(self.misfits(), [])

    def test_fits_with_ten_percent_wider_fonts(self):
        from gui.gui_classes import guiCL_fit
        sizes = {n: tkfont.nametofont(n).cget('size') for n in guiCL_fit.NAMED_FONTS}
        try:
            guiCL_fit.scale_fonts(self.root, 1.1)
            self.assertEqual(self.misfits(), [])
        finally:
            for name, size in sizes.items():
                tkfont.nametofont(name).configure(size=size)

    def test_state_and_todo_on_the_tab_lists_in_inner_notebook(self):
        from gui.security import model
        with patch(LANG, return_value=0):
            _top, tab = self.build(*SIZES[0], dict(_snapshots())['unreadable'])
            self.assertTrue(tab._state.winfo_ismapped())
            self.assertEqual(tab._state.cget('text'), model.tr('sec_state_down'))     # B-0318 without a click
            self.assertTrue(tab._todo.winfo_ismapped())
            self.assertTrue(tab._todo.tree.get_children())
            self.assertNotIn(tab._lists, [tab._state.master, tab._todo.master])
            self.assertEqual([tab._lists.tab(i, 'text') for i in range(2)],
                             [model.tr('sec_lage_changes'), model.tr('sec_recent_events')])
            self.assertEqual(str(tab._changes.master), tab._lists.tabs()[0])
            self.assertEqual(str(tab._events.master), tab._lists.tabs()[1])


if __name__ == '__main__':
    unittest.main()
