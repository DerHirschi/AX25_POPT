import cli  # noqa: F401  (import order: avoids circular imports)
""" User 22.12.: the main window is accepted "as long as the real monitor frame is still there, not only the table
monitor". The text monitor keeps at least a few lines when the window gets smaller (before: it had the only weight
and ended at 1 px at 1280x720 with a fresh profile). Needs a display: xvfb-run -a. """
import inspect
import tkinter as tk
import unittest
from tkinter import ttk

from gui.guiMain.frames import mon_pane_guard as guard


class _Panes(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError:
            self.skipTest('Tk not available')
        self.root.geometry('500x700+0+0')

    def tearDown(self):
        self.root.destroy()

    def build(self, middle=False):
        """ like guiMain._init_monitor_frame: text monitor weight 1, (Direwolf pane), table monitor weight 0 """
        pw = ttk.PanedWindow(self.root, orient='vertical')
        pw.pack(fill='both', expand=True)
        text_f = ttk.Frame(pw)
        self.text = tk.Text(text_f, font=('Courier', 13), height=5)
        self.text.pack(fill='both', expand=True)
        pw.add(text_f, weight=1)
        if middle:
            self.mid = ttk.Frame(pw, height=60)
            pw.add(self.mid, weight=0)
        tree_f = ttk.Frame(pw)
        ttk.Treeview(tree_f, height=8).pack(fill='both', expand=True)
        pw.add(tree_f, weight=0)
        self.check = guard.install(pw, self.text)
        self.root.update()
        return pw

    def settle(self):
        for _ in range(4):
            self.root.update()

    def shrink(self, pw, height=260):
        self.root.geometry(f'500x{height}')
        self.settle()


class TestGuard(_Panes):
    def test_text_monitor_survives_a_smaller_window(self):
        pw = self.build()
        pw.sashpos(0, 200)
        self.settle()
        self.shrink(pw)
        want = guard.min_text_height(self.text, pw.winfo_height())
        self.assertGreater(want, 40)
        self.assertGreaterEqual(pw.sashpos(0), want)

    def test_without_guard_ttk_would_hide_it(self):
        """ the reason for the guard: the same layout without it loses the text monitor """
        pw = ttk.PanedWindow(self.root, orient='vertical')
        pw.pack(fill='both', expand=True)
        text_f = ttk.Frame(pw)
        tk.Text(text_f, height=5).pack(fill='both', expand=True)
        pw.add(text_f, weight=1)
        tree_f = ttk.Frame(pw)
        ttk.Treeview(tree_f, height=8).pack(fill='both', expand=True)
        pw.add(tree_f, weight=0)
        self.root.update()
        pw.sashpos(0, 200)
        self.settle()
        self.shrink(pw)
        self.assertLess(pw.sashpos(0), 20)

    def test_middle_pane_keeps_its_height(self):
        pw = self.build(middle=True)
        pw.sashpos(1, 500)
        pw.sashpos(0, 440)
        self.settle()
        mid_before = pw.sashpos(1) - pw.sashpos(0)
        self.shrink(pw, 300)
        want = guard.min_text_height(self.text, pw.winfo_height())
        self.assertGreaterEqual(pw.sashpos(0), want)
        self.assertEqual(pw.sashpos(1) - pw.sashpos(0), mid_before)

    def test_large_enough_is_left_alone(self):
        pw = self.build()
        pw.sashpos(0, 300)
        self.settle()
        self.assertFalse(guard.keep_text_pane(pw, self.text))
        self.assertEqual(pw.sashpos(0), 300)

    def test_at_most_half_of_the_area(self):
        self.assertEqual(guard.min_text_height(self.root, 60), 30)


class TestMainWindowUsesIt(unittest.TestCase):
    def test_text_monitor_first_and_guarded(self):
        from gui.guiMain.guiMain import PoPT_GUI_Main
        init = inspect.getsource(PoPT_GUI_Main._init_monitor_frame)
        self.assertLess(init.index('self._mon_pw.add(self.monFrame'), init.index('self._mon_pw.add(self.mon_tree_frame'))
        self.assertIn('mon_pane_guard.install(self._mon_pw, self.mon_txt)', init)
        self.assertIn('self._mon_guard()', inspect.getsource(PoPT_GUI_Main._load_pw_pos))


if __name__ == '__main__':
    unittest.main()
