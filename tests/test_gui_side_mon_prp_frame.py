""" Monitor > Display: the PRP choice (DEV-PRP, laid out with place()) sits in a frame of side_monitor. The frame
had a fixed 160x46 px; in classic with the DejaVu fonts (vps) the choice asked 165 px and was cut (Testwache
stress run 23.12.). The frame now takes the size its placed children reach, at least 160x46. """
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import tkinter as tk
import unittest
from tkinter import ttk

from gui.guiMain.frames import side_monitor as sm


class TestPlaceFrame(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError:
            self.skipTest('Tk not available')
        self.root.withdraw()
        self.addCleanup(self.root.destroy)

    def frame(self, child_width, y=30):
        frame = ttk.Frame(self.root, width=160, height=46)
        frame.pack()
        tk.Frame(frame, width=child_width, height=20).place(x=4, y=y)
        sm.fit_place_frame(frame)
        self.root.update_idletasks()
        return frame

    def test_grows_to_what_the_children_reach(self):
        frame = self.frame(165)
        self.assertEqual(int(frame.cget('width')), 169)
        self.assertEqual(int(frame.cget('height')), 50)

    def test_never_below_the_old_size(self):
        frame = self.frame(40, y=10)
        self.assertEqual((int(frame.cget('width')), int(frame.cget('height'))), (160, 46))

    def test_wired_in_the_monitor_page(self):
        import inspect
        src = inspect.getsource(sm.build_mon_options)
        self.assertIn('fit_place_frame(prp)', src)
        self.assertIn('<<ThemeChanged>>', src)


if __name__ == '__main__':
    unittest.main()
