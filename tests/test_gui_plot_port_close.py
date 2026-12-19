import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""gui/plots/guiPlotPort.py: closing the port statistics window frees its pyplot figures (Cleanup AP-13b)."""
import unittest
from types import SimpleNamespace

from gui import plt
from gui.plots.guiPlotPort import PlotWindow


class TestPlotPortClose(unittest.TestCase):
    def test_destroy_plot_closes_panel_figures(self):
        figs = [plt.figure(), plt.figure()]
        nums = [f.number for f in figs]
        self.assertTrue(all(plt.fignum_exists(n) for n in nums))
        win = object.__new__(PlotWindow)
        win._panels = [SimpleNamespace(_fig=f) for f in figs] + [SimpleNamespace()]
        win._root_win = SimpleNamespace(toplevel_manager=SimpleNamespace(port_stat_win=win))
        win.destroy_plot()
        self.assertFalse(any(plt.fignum_exists(n) for n in nums))
        self.assertEqual(win._panels, [])
        self.assertIsNone(win._root_win.toplevel_manager.port_stat_win)


if __name__ == '__main__':
    unittest.main()
