import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""KOORDINATION (PRIO 98): the fit reports resize the window and wait for the new size with settle() - geometry and
window events, never the program's after() timers (top.update() ran them nested: in the 200 ms GUI smoke other
steps closed windows under a report)."""
import tkinter as tk
import unittest
from tkinter import ttk

from gui.gui_classes import guiCL_fit as fit


class TestSettle(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError:
            self.skipTest('Tk not available')
        self.addCleanup(self.root.destroy)
        ttk.Label(self.root, text='MD2ABC').pack()
        self.root.geometry('300x200')
        self.root.update()
        self.ran = []

    def test_reports_run_no_timer(self):
        for report in (fit.fit_report, fit.tree_report, fit.scroll_report):
            self.root.after(0, lambda r=report: self.ran.append(r.__name__))
            report(self.root, sizes=((320, 240),))
            self.assertEqual(self.ran, [], report.__name__)
            self.root.update()
            self.assertEqual(self.ran, [report.__name__])
            self.ran.clear()

    def test_new_size_applied(self):
        self.root.geometry('320x240')
        fit.settle(self.root)
        self.assertEqual((self.root.winfo_width(), self.root.winfo_height()), (320, 240))


if __name__ == '__main__':
    unittest.main()
