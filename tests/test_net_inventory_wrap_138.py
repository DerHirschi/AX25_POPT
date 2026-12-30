import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""
USERDB-138 (vps fit, R82): the page hint of the station inventory page had a fixed wrap of 1030 px and stood out of
the 1036 px page with the DejaVu fonts of vps (RU +10 %); a fixed 990 made FR one line taller in awdark/awlight.
Now the hint and error lines wrap at the width the grid gives them.
"""
import tkinter as tk
import unittest
from tkinter import ttk


class TestFollowWidth(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.addCleanup(self.root.destroy)

    def label_in(self, width):
        from gui.settings.guiNetInventorySettings import follow_width, WRAP_WIDE
        frame = ttk.Frame(self.root, width=width, height=300)
        frame.grid_propagate(False)
        frame.columnconfigure(0, weight=1)
        frame.pack()
        label = ttk.Label(frame, text='Wort ' * 400, wraplength=WRAP_WIDE)
        label.grid(row=0, column=0, sticky='we')
        follow_width(label)
        for _ in range(3):
            self.root.update()
        if not frame.winfo_ismapped():
            self.skipTest('the display maps no window (win VM with a locked desktop): no width to follow')
        return label

    def test_narrow_never_out(self):
        label = self.label_in(600)
        self.assertLessEqual(int(str(label.cget('wraplength'))), 600)
        self.assertLessEqual(label.winfo_reqwidth(), 600)

    def test_wide_uses_the_room(self):
        label = self.label_in(900)          # under the 1030 of before and within small test screens (win VM)
        self.assertGreater(int(str(label.cget('wraplength'))), 850)


if __name__ == '__main__':
    unittest.main()
