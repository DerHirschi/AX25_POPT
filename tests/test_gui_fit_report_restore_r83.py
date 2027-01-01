"""
R83 (TESTWACHE Win desktop, m5): fit_report, tree_report and scroll_report try the window in the fit SIZES and put
the old geometry back. The caller measures right after them (overflow); the old size must be applied by then, not
only asked for - on Windows overflow saw the widgets of 1536x810 in a 1140x640 window (a button 376x164 px "out").
Needs DISPLAY (xvfb-run).
"""
import tkinter as tk
import unittest
from tkinter import ttk

import cli  # noqa: F401  (import order, circular imports in PoPT)
from gui.gui_classes import guiCL_fit


class RestoreTest(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.root.withdraw()
        self.addCleanup(self.root.destroy)

    def window(self):
        top = tk.Toplevel(self.root)
        top.geometry('900x500+0+0')
        bar = ttk.Frame(top)
        bar.pack(side='bottom', fill='x')
        ttk.Button(bar, text='OK').pack(side='right')
        ttk.Label(top, text='body').pack(fill='both', expand=True)
        for _ in range(3):
            top.update()
        self.addCleanup(top.destroy)
        return top

    def test_every_report_leaves_the_old_size_applied(self):
        for report in (guiCL_fit.fit_report, guiCL_fit.tree_report, guiCL_fit.scroll_report):
            with self.subTest(report=report.__name__):
                top = self.window()
                report(top)
                self.assertEqual((top.winfo_width(), top.winfo_height()), (900, 500))
                self.assertEqual(guiCL_fit.overflow(top), [])


if __name__ == '__main__':
    unittest.main()
