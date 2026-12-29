"""guiCL_fit.tree_cuts / tree_report (KOORDINATION R45, hint DEV-UserDB USERDB>GUI-2-10): overflow() counts a
Treeview as able to shrink, so columns wider than the table were never reported, although without horizontal
scrolling the right columns are cut off unseen. tree_cuts reports them. Since R45 overflow() counts them (strict); this test checks the tool on its own small windows."""
import os
import tkinter as tk
import unittest
from tkinter import ttk

from gui.gui_classes import guiCL_fit as fit
from tests.display_ok import display_ok


@unittest.skipUnless(display_ok(), 'no display (use xvfb-run)')
class TestTreeCuts(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.addCleanup(self.root.destroy)
        self.root.geometry('400x300')

    def _tree(self, widths, show='headings', xscroll=False, stretch=False):
        cols = [f'c{i}' for i in range(len(widths))]
        tree = ttk.Treeview(self.root, columns=cols, show=show)
        for col, width in zip(cols, widths):
            tree.column(col, width=width, minwidth=width, stretch=stretch)
        tree.column('#0', width=100, minwidth=100, stretch=False)
        if xscroll:
            bar = ttk.Scrollbar(self.root, orient='horizontal', command=tree.xview)
            tree.configure(xscrollcommand=bar.set)
        tree.pack(fill='both', expand=True)
        self.root.update()
        return tree

    def test_wider_columns_are_reported(self):
        tree = self._tree([300, 300])
        rows = fit.tree_cuts(self.root)
        self.assertEqual([r[0] for r in rows], [str(tree)])
        where, total, width = rows[0]
        self.assertEqual(total, 600)
        self.assertLess(width, 410)

    def test_fitting_columns_are_not(self):
        self._tree([150, 150])
        self.assertEqual(fit.tree_cuts(self.root), [])

    def test_horizontal_scrolling_is_fine(self):
        self._tree([300, 300], xscroll=True)
        self.assertEqual(fit.tree_cuts(self.root), [])

    def test_tree_column_counts_when_shown(self):
        self._tree([170, 170])                       # 340 + no #0: fits in about 400
        self.assertEqual(fit.tree_cuts(self.root), [])
        for w in self.root.winfo_children():
            w.destroy()
        self._tree([170, 170], show='tree headings')  # 340 + #0 100: too wide
        self.assertEqual(len(fit.tree_cuts(self.root)), 1)

    def test_display_columns(self):
        tree = self._tree([300, 300])
        tree.configure(displaycolumns=('c0',))
        self.root.update()
        self.assertEqual(fit.tree_cuts(self.root), [])

    def test_report_and_line(self):
        self._tree([300, 300])
        rows = fit.tree_report(self.root, sizes=((400, 300),))
        self.assertEqual(len(rows), 1)
        line = fit.tree_line('win', rows[0])
        self.assertTrue(line.startswith('TREE win 400x300 [-] '), line)
        self.assertIn('columns 600 in', line)

    def test_fit_report_counts_it(self):
        """ R45 strict: overflow()/fit_report report such a table, a fitting one or one that scrolls not """
        tree = self._tree([300, 300])
        rows = fit.fit_report(self.root, sizes=((400, 300),))
        self.assertEqual([r['where'] for r in rows], [f'tree({tree})'])
        self.assertGreater(rows[0]['dx'], 150)
        tree.configure(xscrollcommand=lambda *_a: None)
        self.assertEqual(fit.fit_report(self.root, sizes=((400, 300),)), [])


if __name__ == '__main__':
    unittest.main()
