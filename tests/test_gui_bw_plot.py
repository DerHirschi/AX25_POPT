"""BW plot in the main window side frame (PRIO 30, berichte/SKIZZE_BW_PLOT.md) under xvfb against an invented core:
radio ports only, drawn only on screen and on new data, y steps, legend switches ports, removed ports go,
theme colours, no pyplot figure, a click opens the statistics window at Ports > Load.
Fern-GUI S2: the frame reads the query mh_bandwidth and the snapshot ports - here built by the core's own code
(gui_fake_client.CoreRowsClient) over the invented ports and MH."""
import tkinter as tk
import unittest
from tkinter import ttk
from types import SimpleNamespace
from unittest import mock

from matplotlib import pyplot as plt

from gui.guiMain.frames import guiMain_BwPlotFrame as bw
from gui_fake_client import CoreRowsClient
from gui.guiToplevelBase import apply_theme_background, theme_mismatches

PORTS = {1: {'parm_PortTyp': 'KISSSER', 'parm_PortName': 'MD-2m', 'parm_baud': 1200},
         2: {'parm_PortTyp': 'AXIP', 'parm_PortName': 'axip', 'parm_baud': 1200},
         3: {'parm_PortTyp': 'KISSTCP', 'parm_PortName': 'MD-70cm', 'parm_baud': 9600},
         4: {'parm_PortTyp': 'TELNET', 'parm_PortName': 'telnet', 'parm_baud': 1200}}


class _MH:
    def __init__(self):
        self.gen = 1
        self.calls = []
        self.loads = {1: [0.0] * 59 + [4.0], 3: [1.0] * 60}

    def get_bandwidth_all(self, bauds):
        self.calls.append(dict(bauds))
        return self.gen, {pid: list(self.loads.get(pid, [0.0] * 60)) for pid in bauds}


class TestBwPlot(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.root = tk.Tk()
        cls.root.geometry('500x400+0+0')
        cls.cfg = mock.patch.object(bw.POPT_CFG, 'get_port_CFG_fm_id', side_effect=lambda pid: PORTS.get(pid, {}))
        cls.cfg.start()

    @classmethod
    def tearDownClass(cls):
        cls.cfg.stop()
        cls.root.destroy()

    def setUp(self):
        ttk.Style(self.root).theme_use('clam')
        self.mh = _MH()
        self.ports = {pid: SimpleNamespace(portname=cfg['parm_PortName'], _port_cfg=cfg, port_typ=cfg['parm_PortTyp'])
                      for pid, cfg in PORTS.items()}
        self.opened = []
        self.model = mock.Mock()
        self.model.select.return_value = True
        manager = SimpleNamespace(open_window=self.opened.append, port_stat_win=SimpleNamespace(model=self.model))
        self.client = CoreRowsClient(dict, port_manager=SimpleNamespace(ax25_ports=self.ports),
                                     get_mh=lambda: self.mh, api=SimpleNamespace(get_stat_calls_fm_port=lambda _p: []))
        gui_root = SimpleNamespace(ui_client=self.client, toplevel_manager=manager)
        self.nb = ttk.Notebook(self.root)
        self.nb.pack(fill=tk.BOTH, expand=True)
        self.other = ttk.Frame(self.nb)
        self.plot = bw.BwPlotFrame(gui_root, self.nb)
        self.nb.add(self.other, text='other')
        self.nb.add(self.plot, text='BW')
        self.nb.select(self.plot)
        self.root.update()

    def tearDown(self):
        self.root.update_idletasks()
        self.nb.destroy()

    def _tick(self):
        self.plot.update_bw_mon()
        self.root.update_idletasks()

    def test_radio_ports_only_now_on_the_right(self):
        self._tick()
        self.assertEqual(list(self.plot._lines), [1, 3])                    # no AXIP, no Telnet
        self.assertEqual(self.mh.calls[-1], {1: 1200, 3: 9600})
        line = self.plot._lines[1]
        self.assertEqual((line.get_xdata()[-1], line.get_ydata()[-1]), (0.0, 4.0))
        self.assertEqual(self.plot.ax.get_xlim()[1], 0.0)
        labels = [t.get_text() for t in self.plot.ax.get_legend().get_texts()]
        self.assertEqual(labels, ['MD-2m 0 %', 'MD-70cm 1 %'])             # mean of the 10 minutes

    def test_y_steps(self):
        self.assertEqual([bw.y_top(v) for v in ([], [4.0], [9.5], [30.0], [80.0], [100.0])],
                         [10.0, 10.0, 25.0, 50.0, 100.0, 100.0])
        self._tick()
        self.assertEqual(self.plot.ax.get_ylim(), (0.0, 10.0))

    def test_hidden_tab_does_not_read_or_draw(self):
        self._tick()
        n = len(self.mh.calls)
        self.nb.select(self.other)
        self.root.update()
        self.plot.update_bw_mon()
        self.assertEqual(len(self.mh.calls), n)
        self.nb.select(self.plot)                                           # back on screen: catches up
        self.root.update()
        self.assertGreater(len(self.mh.calls), n)

    def test_same_generation_no_redraw(self):
        self._tick()
        with mock.patch.object(self.plot.canvas, 'draw_idle') as draw:
            self._tick()
            draw.assert_not_called()
            self.mh.gen += 1
            self.mh.loads[1] = [30.0] * 60
            self._tick()
            draw.assert_called_once()
        self.assertEqual(self.plot.ax.get_ylim(), (0.0, 50.0))

    def test_legend_switches_port_and_y_follows_shown(self):
        self.mh.loads[3] = [60.0] * 60
        self.mh.gen += 1                                                    # new data: new generation
        self._tick()
        self.assertEqual(self.plot.ax.get_ylim(), (0.0, 100.0))
        text = self.plot.ax.get_legend().get_texts()[1]
        self.plot._picked(SimpleNamespace(artist=text))
        self.assertFalse(self.plot._lines[3].get_visible())
        self.assertEqual(self.plot.ax.get_ylim(), (0.0, 10.0))
        self.plot._picked(SimpleNamespace(artist=self.plot.ax.get_legend().get_texts()[1]))
        self.assertTrue(self.plot._lines[3].get_visible())

    def test_removed_port_goes(self):
        self._tick()
        del self.ports[3]
        self._tick()
        self.assertEqual(list(self.plot._lines), [1])
        self.assertEqual(len(self.plot.ax.get_lines()), 1)

    def test_no_pyplot_figure(self):
        self._tick()
        self.assertEqual(plt.get_fignums(), [])

    def test_dark_theme(self):
        style = ttk.Style(self.root)
        style.configure('TFrame', background='#33393b')
        style.configure('TLabel', foreground='#ffffff')
        apply_theme_background(self.root)
        self.plot._rebuild()
        self.root.update_idletasks()
        self.assertEqual(theme_mismatches(self.plot), [])
        self.assertEqual(self.plot.fig.get_facecolor()[:3], tuple(v / 255 for v in (0x33, 0x39, 0x3b)))
        style.configure('TFrame', background='#dcdad5')
        style.configure('TLabel', foreground='#000000')
        apply_theme_background(self.root)

    def test_click_opens_statistics_at_port_load(self):
        self._tick()
        self.plot._clicked(SimpleNamespace(button=1, inaxes=self.plot.ax, x=-1, y=-1))
        self.assertEqual(self.opened, ['PortStat'])
        self.model.select.assert_called_once_with('ports', 'load')
        self.model.set_period.assert_called_once_with('1h')
        self.plot._clicked(SimpleNamespace(button=3, inaxes=self.plot.ax, x=-1, y=-1))     # right button: no
        self.assertEqual(len(self.opened), 1)

    def test_refused_query_keeps_the_picture(self):
        self._tick()
        before = list(self.plot._lines[1].get_ydata())
        self.mh.gen, self.mh.loads[1] = 2, [9.0] * 60
        with mock.patch.object(self.client, 'query', side_effect=bw_refused):
            self._tick()                                                    # rate limit: no new picture, no error
        self.assertEqual(list(self.plot._lines[1].get_ydata()), before)
        self._tick()
        self.assertEqual(self.plot._lines[1].get_ydata()[-1], 9.0)


def bw_refused(name, **_args):
    from core.ui_port.commands import CommandRefused
    raise CommandRefused(f'{name}: rate limit')


if __name__ == '__main__':
    unittest.main()
