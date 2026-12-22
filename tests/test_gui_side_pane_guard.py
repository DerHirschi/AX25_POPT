import cli  # noqa: F401  (import order: avoids circular imports)
""" User report 22.12.: in the side frame the tab row showed twice, one half hidden - the upper notebook pane was
only as high as its tab row. Both panes now keep a minimum height. Needs a display: xvfb-run -a. """
import inspect
import tkinter as tk
import unittest
from tkinter import ttk

from gui.guiMain.frames import side_pane_guard as guard


class TestGuard(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError:
            self.skipTest('Tk not available')
        self.root.geometry('400x560+0+0')
        self.pw = ttk.PanedWindow(self.root, orient='vertical')
        self.pw.pack(fill='both', expand=True)
        for _ in range(2):
            nb = ttk.Notebook(self.pw)
            for name in ('Kanal', 'Global', 'MH'):
                nb.add(ttk.Frame(nb), text=name)
            self.pw.add(nb, weight=1)
        self.root.update()

    def tearDown(self):
        self.root.destroy()

    def test_without_guard_the_upper_pane_collapses(self):
        self.pw.sashpos(0, 26)
        self.root.update()
        self.assertLess(self.pw.sashpos(0), guard.MIN_PX)

    def test_upper_pane_kept(self):
        check = guard.install(self.pw)
        self.pw.sashpos(0, 26)
        self.assertTrue(check())
        self.root.update()
        self.assertGreaterEqual(self.pw.sashpos(0), guard.MIN_PX)

    def test_lower_pane_kept(self):
        check = guard.install(self.pw)
        self.pw.sashpos(0, self.pw.winfo_height() - 20)
        check()
        self.root.update()
        self.assertLessEqual(self.pw.sashpos(0), self.pw.winfo_height() - guard.MIN_PX)

    def test_normal_position_untouched(self):
        check = guard.install(self.pw)
        self.pw.sashpos(0, 250)
        self.assertFalse(check())
        self.assertEqual(self.pw.sashpos(0), 250)

    def test_small_window_half_each(self):
        self.assertEqual(guard.min_height(120), 60)
        self.assertEqual(guard.min_height(1000), guard.MIN_PX)


class TestMainWindowUsesIt(unittest.TestCase):
    def test_installed_and_after_restore(self):
        from gui.guiMain import guiMain
        src = inspect.getsource(guiMain)
        self.assertIn('side_pane_guard.install(self._side_pw)', src)
        restore = src[src.index('# _side_pw (vertical)'):]
        self.assertLess(restore.index('self._side_guard()'), restore.index('# _pw (vertical)'))


if __name__ == '__main__':
    unittest.main()
