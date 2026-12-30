import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""B29 (gap audit group B, user 29.12. before release; SKIZZE_BW_PLOT): the BW plot of the side frame
* keeps the ports switched off in the legend over a restart - gui_main_parm gui_cfg_bw_plot_hidden, read at the start,
  saved with the main window's GUI values; a port missing for a while keeps its choice;
* frees its figure and canvas on destroy (axes, lines, legend held the data).
Under xvfb against the invented core of test_gui_bw_plot. Calls MD<n>xxx only."""
import inspect
import tkinter as tk
import unittest
from unittest import mock

from gui.guiMain.frames import guiMain_BwPlotFrame as bw
from test_gui_bw_plot import TestBwPlot


class TestSavedHidden(unittest.TestCase):
    def test_parse(self):
        self.assertEqual(bw.saved_hidden({bw.HIDDEN_KEY: [3, '1', 'x', None]}), {1, 3})
        self.assertEqual(bw.saved_hidden({}), set())
        self.assertEqual(bw.saved_hidden(None), set())

    def test_main_window_saves_it(self):
        try:
            from gui.guiMain.guiMain import PoPT_GUI_Main
        except ImportError as ex:           # aprslib and friends: the test hosts have them
            self.skipTest(f'main window not importable here: {ex}')
        src = inspect.getsource(PoPT_GUI_Main)
        self.assertIn("guiCfg['gui_cfg_bw_plot_hidden'] = bw_plot.hidden_ports()", src)


class TestLegendKept(TestBwPlot):
    """ the frame of test_gui_bw_plot, built with a saved choice """
    def setUp(self):
        with mock.patch.object(bw.POPT_CFG, 'load_guiPARM_main', return_value={bw.HIDDEN_KEY: [3, 7]}):
            super().setUp()

    def test_saved_choice_at_the_start(self):
        self._tick()
        self.assertEqual(list(self.plot._lines), [1, 3])
        self.assertFalse(self.plot._lines[3].get_visible())                 # switched off before the restart
        self.assertTrue(self.plot._lines[1].get_visible())
        self.assertEqual(self.plot.hidden_ports(), [3, 7])                  # port 7 missing now: kept

    def test_switch_on_again_is_saved(self):
        self._tick()
        legend = self.plot.ax.get_legend()
        text = next(t for t in legend.get_texts() if t.get_text().startswith('MD-70cm'))
        self.plot._picked(mock.Mock(artist=text))
        self.assertEqual(self.plot.hidden_ports(), [7])
        self.assertTrue(self.plot._lines[3].get_visible())


class TestDestroy(TestBwPlot):
    def test_destroy_frees_figure_and_canvas(self):
        self._tick()
        fig, widget = self.plot.fig, self.plot.canvas.get_tk_widget()
        self.assertTrue(fig.axes)
        self.plot.destroy()
        self.assertEqual(fig.axes, [])                                      # lines and legend gone with the axes
        self.assertFalse(widget.winfo_exists())
        self.assertIsNone(self.plot.fig)
        self.plot.update_bw_mon()                                           # a late tasker call: nothing breaks
        self.nb.destroy()
        self.nb = tk.Frame(self.root)                                       # for tearDown


# the inherited tests run in test_gui_bw_plot already
for _cls in (TestLegendKept, TestDestroy):
    for _name in [n for n in dir(TestBwPlot) if n.startswith('test_')]:
        if _name not in vars(_cls):
            setattr(_cls, _name, None)

if __name__ == '__main__':
    unittest.main()
