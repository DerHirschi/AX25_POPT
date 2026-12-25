"""PRIO 28 (DEV-Statistik review of the graph windows, berichte/DURCHSICHT_PRIO28_GRAPHEN.md):
no pyplot figures (G2), copies of the MH data of the port threads (G3/G5), 'close all' reaches the BBS
forward path plot (G4), the Pacman tab draws only when visible and without flush_events (G1/G6)."""
import tkinter as tk
from datetime import datetime
import unittest
from tkinter import ttk
from types import SimpleNamespace
from unittest import mock

from gui import plt


class _MutatingRoutes(dict):
    """ a port thread adding a route while the GUI reads one (RuntimeError on live iteration) """
    def __getitem__(self, key):
        value = dict.__getitem__(self, key)
        self.setdefault(f'MD{len(self)}ZZZ', datetime.now())
        return value


class _Tk(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.root.withdraw()
        plt.close('all')

    def tearDown(self):
        self.root.destroy()
        plt.close('all')


class TestConnPathPlots(_Tk):
    def _mh(self):
        now = datetime.now()
        routes = _MutatingRoutes({'MD2AAA': now, '': now})
        entry = SimpleNamespace(to_calls={'MD3BBB': routes}, own_call='MD1AAA', route=['MD2AAA'],
                                last_dest='MD3BBB', last_seen=now)
        return SimpleNamespace(get_mh_db_by_port=lambda port: {'MD1AAA': entry},
                               MH_db={0: {'MD1AAA': entry}}, get_netplan_data=lambda: {})

    def test_conn_path_plot_no_pyplot_and_mutating_routes(self):
        from gui.guiMH.gui_ConnPath_plot import ConnPathsPlot
        frame = ttk.Frame(self.root)
        plot = ConnPathsPlot(frame, SimpleNamespace(get_mh=self._mh))
        plot._show_last_route_var.set(False)
        plot._update_Graph()                                    # G3: no RuntimeError
        self.assertTrue(plot._path_data)
        self.assertEqual(plt.get_fignums(), [])                 # G2
        plot.destroy_plot()

    def test_netplan_plot_no_pyplot(self):
        from gui.guiMH.gui_EnhancedConnPathsPlot import EnhancedConnPathsPlot
        frame = ttk.Frame(self.root)
        plot = EnhancedConnPathsPlot(frame, SimpleNamespace(get_mh=self._mh))
        plot._update_graph()                                    # G5
        self.assertIn('HOME', plot._g.nodes)
        self.assertEqual(plt.get_fignums(), [])                 # G2
        plot.destroy()


class TestGraphsDrawWhenShown(_Tk):
    """ Pi measurement (10 000 user DB / 5 000 MH entries): the path graph drew while the MH window opened
        (2.3 s of 6.1 s), the Netplan graph even in its hidden tab. Both draw when first shown (<Map>). """
    _mh = TestConnPathPlots._mh

    def _check(self, cls, name):
        frame = ttk.Frame(self.root)
        with mock.patch.object(cls, name) as draw:
            plot = cls(frame, SimpleNamespace(get_mh=self._mh))
            self.root.update()
            draw.assert_not_called()                            # not on construction
            plot.event_generate('<Map>')
            plot.event_generate('<Map>')                        # only the first one
            self.root.update()
            draw.assert_called_once_with()
        plot.destroy()

    def test_conn_path_plot(self):
        from gui.guiMH.gui_ConnPath_plot import ConnPathsPlot
        self._check(ConnPathsPlot, '_update_Graph')

    def test_netplan_plot(self):
        from gui.guiMH.gui_EnhancedConnPathsPlot import EnhancedConnPathsPlot
        self._check(EnhancedConnPathsPlot, '_update_graph')

    def test_closed_before_the_first_draw(self):
        from gui.guiMH.gui_ConnPath_plot import ConnPathsPlot
        frame = ttk.Frame(self.root)
        plot = ConnPathsPlot(frame, SimpleNamespace(get_mh=self._mh))
        with mock.patch.object(ConnPathsPlot, '_update_Graph') as draw:
            plot.event_generate('<Map>')
            plot.destroy()
            self.root.update()
        draw.assert_not_called()


class TestBbsFwdPathPlot(unittest.TestCase):
    def test_close_all_reaches_the_window(self):
        from gui.plots.guiBBS_fwdPath_Plot import FwdGraph
        self.assertIs(FwdGraph.destroy_win, FwdGraph._destroy_plot)     # G4


class TestPacmanTab(_Tk):
    def _tab(self):
        from gui.plots import guiLiveConnPath as lcp
        # R57 (KOORDINATION>GUI-183): the paths come from the GUI's own area gui_pacman, not from the MH list
        stored = {1: ({'HOME': ['MD2AAA'], 'MD2AAA': ['MD3BBB']}, 'MD3BBB', 7)}
        nb = ttk.Notebook(self.root)
        nb.pack()
        with mock.patch.object(lcp, 'mirror_of', return_value=SimpleNamespace(get_pacman_data=lambda: stored)):
            tab = lcp.LiveConnPath(SimpleNamespace(channel_index=1), nb)
        nb.add(tab, text='x')
        return tab

    def test_hidden_tab_does_not_draw_and_catches_up(self):
        tab = self._tab()                                       # root withdrawn: not viewable
        with mock.patch.object(tab, '_update_node_pos') as layout:
            tab.update_plot_f_ch(1)
            tab._redraw()                                       # R58 P2: drawn after REDRAW_MS - here at once
            layout.assert_not_called()                          # G6
            self.assertEqual(tab._pending_ch, 1)
            with mock.patch.object(tab, '_visible', return_value=True):
                tab._on_map()
            layout.assert_called_once_with(1)
        self.assertIsNone(tab._pending_ch)

    def test_visible_tab_draws_idle_without_flush(self):
        tab = self._tab()
        with mock.patch.object(tab, '_visible', return_value=True), \
                mock.patch.object(tab._canvas, 'flush_events') as flush, \
                mock.patch.object(tab._canvas, 'draw_idle') as draw_idle:
            tab.update_plot_f_ch(1)
            tab._redraw()                                       # R58 P2: drawn after REDRAW_MS - here at once
        draw_idle.assert_called_once_with()                     # G1
        flush.assert_not_called()
        self.assertEqual(plt.get_fignums(), [])                 # G2


if __name__ == '__main__':
    unittest.main()
