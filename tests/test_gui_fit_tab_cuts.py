"""guiCL_fit.tab_cuts (KOORDINATION>GUI-2-149, found with PRIO 193): a ttk.Notebook whose tab row is wider than the
notebook cuts the last tabs off without a sign - the pages shrink, so overflow() saw no cut (Settings > General had
its inner tab row 63 px too wide in RU and the fit was green). tab_cuts reports it, overflow() counts it. The tool
on its own small windows, every theme; counter-checks: a fitting row, a page that is the wide one, a hidden notebook,
side tabs."""
import os
import tkinter as tk
import unittest
from tkinter import ttk

from gui.gui_classes import guiCL_fit as fit

LONG = ['Location and units', 'Display', 'Saving and shutdown', 'Guestbook (node CLI)', 'Log files',
        'Speech output']


@unittest.skipUnless(os.environ.get('DISPLAY'), 'no display (use xvfb-run)')
class TestTabCuts(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.addCleanup(self.root.destroy)
        self.root.geometry('300x200')

    def book(self, texts, page_w=20, parent=None, **kw):
        nb = ttk.Notebook(parent or self.root, **kw)
        for text in texts:
            nb.add(ttk.Frame(nb, width=page_w, height=20), text=text)
        nb.pack(fill='both', expand=True)
        self.root.update()
        return nb

    def themes(self):
        style = ttk.Style(self.root)
        return [t for t in ('default', 'clam', 'alt', 'classic') if t in style.theme_names()]

    def test_too_wide_row_is_reported_in_every_theme(self):
        style = ttk.Style(self.root)
        for theme in self.themes():
            with self.subTest(theme=theme):
                style.theme_use(theme)
                nb = self.book(LONG)
                rows = fit.tab_cuts(self.root)
                self.assertEqual([r[0] for r in rows], [str(nb)])
                self.assertGreater(rows[0][1], 200)            # six long tabs in 300 px
                self.assertIn((f'tabs({nb})', rows[0][1], 0), fit.overflow(self.root))
                nb.destroy()

    def test_fitting_row_is_not(self):
        self.book(['A', 'B', 'C'])
        self.assertEqual(fit.tab_cuts(self.root), [])
        self.assertFalse([r for r in fit.overflow(self.root) if r[0].startswith('tabs(')])

    def test_wide_page_is_not_a_tab_cut(self):
        """ counter-check: the page asks for the width (the window row tells that), not the tab row """
        self.book(['A', 'B'], page_w=600)
        self.assertEqual(fit.tab_cuts(self.root), [])

    def test_hidden_notebook_and_side_tabs_are_left_out(self):
        style = ttk.Style(self.root)
        style.configure('West.TNotebook', tabposition='wn')
        self.book(LONG, style='West.TNotebook')
        self.assertEqual(fit.tab_cuts(self.root), [])             # tabs on the left: no row to cut
        frame = ttk.Frame(self.root)
        nb = self.book(LONG, parent=frame)
        self.root.update()
        self.assertFalse(nb.winfo_ismapped())
        self.assertEqual(fit.tab_cuts(self.root), [])             # never packed frame: not shown

    def test_inner_notebook_of_an_unselected_tab_is_left_out(self):
        outer = self.book(['one', 'two'], page_w=20)
        inner = ttk.Notebook(outer.nametowidget(outer.tabs()[1]))
        for text in LONG:
            inner.add(ttk.Frame(inner, width=10, height=10), text=text)
        inner.pack()
        self.root.update()
        self.assertEqual(fit.tab_cuts(self.root), [])             # tab 'one' shown
        outer.select(1)
        self.root.update()
        self.assertEqual([r[0] for r in fit.tab_cuts(self.root)], [str(inner)])


if __name__ == '__main__':
    unittest.main()
