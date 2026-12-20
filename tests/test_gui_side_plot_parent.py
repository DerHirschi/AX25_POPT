import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""B11 (PRIO 30): the plot frames of the side frame are children of its notebook; B10: the tab title is
translated (stat_bw_tab)."""
import tkinter as tk
import unittest
from tkinter import ttk
from types import SimpleNamespace

from fnc.str_fnc import get_strTab
from gui.guiMain.frames.guiMain_TabbedSideFrame import SideTabbedFrame


class TestSidePlotParent(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as e:
            self.skipTest(f'no display: {e}')
        self.root.withdraw()
        self.nb = ttk.Notebook(self.root)
        self.side = SimpleNamespace(_tabControl=self.nb)

    def tearDown(self):
        self.root.destroy()

    def test_factory_gets_the_notebook(self):
        frame = SideTabbedFrame._side_frame(self.side, lambda nb: ttk.Frame(nb))
        self.assertIs(frame.master, self.nb)
        self.nb.add(frame, text='x')                    # a child of the notebook can be a tab

    def test_ready_frame_kept(self):                    # old callers that pass a frame
        frame = ttk.Frame(self.root)
        self.assertIs(SideTabbedFrame._side_frame(self.side, frame), frame)

    def test_tab_title_translated(self):
        self.assertEqual((get_strTab('stat_bw_tab', 0), get_strTab('stat_bw_tab', 1)), ('Last', 'Load'))


if __name__ == '__main__':
    unittest.main()
