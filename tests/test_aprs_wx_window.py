"""APRS weather window (PRIO 23 G2) under xvfb with the REAL hub and provider 'aprs': opens, lists the
stations, choosing one draws its graphs (gap kept), the period switch asks the hub again, and no DB call
ever runs in the Tk thread. Fake DB with invented calls (MD<n>xxx)."""
import cli  # noqa: F401  (import order: avoids circular imports)
import math
import threading
import time
import tkinter as tk
import unittest
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest import mock

from ax25aprs.aprs_stat_provider import APRSStatProvider
from core.statistics.hub import StatisticsHub

NOW = datetime.now().replace(second=0, microsecond=0)


def _t(minutes_ago):
    return (NOW - timedelta(minutes=minutes_ago)).strftime('%Y-%m-%d %H:%M:%S')


def wx_row(call, minutes_ago, temp, port='1'):
    return ('1013.0', '80', '', '', '', temp, '270', '', '2.0', '', call, 'c', 'JO31AA', '51.5', '7.5',
            _t(minutes_ago), '4.2', port)


def tree_row(call, minutes_ago, temp, port='1'):
    return (_t(minutes_ago), call, port, 'JO31AA', '4.2', '1013.0', '80', '', '', '0.5', temp, '270', '', '2.0',
            '', 'Garten')


class _DB:
    def __init__(self):
        rows = []
        for m in range(300, 0, -10):            # every 10 min over 5 h; temperature missing at 150 min ago
            rows.append(wx_row('MD3WXA', m, '' if m == 150 else str(m / 10.0)))
        rows.append(wx_row('MD1WXB', 20, '9.0', port='I-NET'))
        self.rows = rows
        self.tree = [tree_row('MD3WXA', 10, '1.0'), tree_row('MD1WXB', 20, '9.0', port='I-NET')]
        self.threads = []
        self.series_since = []

    def _note(self):
        self.threads.append(threading.current_thread().name)

    def aprsWX_get_data_f_call(self, call):
        self._note()
        return [r for r in self.rows if r[10] == call]

    def aprsWX_get_data_f_wxTree(self, last_rx_days=0):
        self._note()
        return list(self.tree)

    def aprsWX_get_series(self, call, since, until=None):
        self._note()
        self.series_since.append(since)
        return [r for r in self.rows if r[10] == call]

    def aprsWX_get_stations(self, since):
        self._note()
        return list(self.tree)


DIRECT_PATH = ('stats.cached', 'aprs.wx_export')      # facade names the window would take instead


class TestWXWindow(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.root.withdraw()
        self.db = _DB()
        self.hub = StatisticsHub(None, factories=())
        self.hub.register(APRSStatProvider(get_db=lambda: self.db))
        core = SimpleNamespace(get_statistics=lambda: self.hub, get_database=lambda: self.db)
        self.manager = SimpleNamespace(wx_window=None)
        self.root_win = SimpleNamespace(main_win=self.root, toplevel_manager=self.manager,
                                        get_PH_mainGUI=lambda: core)
        # the window settings stay in this test (no POPT_CFG state between tests)
        self.saved = []
        # this file tests the direct path over the hub: pinned, whatever registered stats.cached / aprs.wx_export
        # before (R54: other tests import them - KOORDINATION>APRS-49); the facade path: test_aprs_s2_wx_stats.py
        from gui.guiMain import ui_access
        has_query = ui_access.has_query
        patches = [mock.patch('gui.aprs.guiAPRS_wx_win.load_wx_gui_cfg', return_value={}),
                   mock.patch('gui.aprs.guiAPRS_wx_win.save_wx_gui_cfg',
                              side_effect=lambda cfg, owner=None: self.saved.append(cfg)),
                   mock.patch.object(ui_access, 'has_query', side_effect=lambda name: name not in DIRECT_PATH and
                                     has_query(name))]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)
        from gui.aprs.guiAPRS_wx_win import WXWin
        self.win = WXWin(self.root_win)

    def tearDown(self):
        if hasattr(self, 'win'):
            try:
                self.win.destroy_win()
            except tk.TclError:
                pass
            self.hub.stop(timeout=2.0)
            self.root.destroy()

    def pump(self, until, timeout=8.0):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            self.root.update()
            if until():
                return True
            time.sleep(0.02)
        return False

    def rows(self):
        tree = self.win.tree.tree
        return list(tree.get_children())

    def select(self, call):
        self.assertTrue(self.pump(lambda: call in self.rows()))
        self.win.tree.tree.selection_set(call)
        self.root.update()
        self.assertTrue(self.pump(lambda: bool(self.win.graph.lines)))

    def test_opens_and_lists_stations(self):
        self.assertIs(self.manager.wx_window, self.win)
        self.assertTrue(self.pump(lambda: len(self.rows()) == 2))
        self.assertEqual(sorted(self.rows()), ['MD1WXB', 'MD3WXA'])
        self.win.source_var.set('rf')
        self.win._filter_changed()
        self.assertEqual(self.rows(), ['MD3WXA'])

    def test_station_graphs_keep_gap_and_no_db_in_tk_thread(self):
        self.select('MD3WXA')
        times, ys = self.win.graph.lines['wx_temp']
        self.assertTrue(any(math.isnan(y) for y in ys))                  # 150 min ago: no temperature
        self.assertEqual(len(self.win.graph.fig.axes), 5)                # temp, pressure, wind (+dir), hum; no rain data
        self.assertIn('MD3WXA', self.win.graph.info_var.get())
        self.assertNotIn('MainThread', self.db.threads)
        self.assertTrue(self.db.threads)

    def test_period_switch_and_graph_toggle(self):
        self.select('MD3WXA')
        asked = len(self.db.series_since)
        self.win.graph.period_var.set('7d')
        self.win.graph._period_changed()
        self.assertTrue(self.pump(lambda: len(self.db.series_since) > asked))
        since = datetime.strptime(self.db.series_since[-1], '%Y-%m-%d %H:%M:%S')
        self.assertLess(since, NOW - timedelta(days=6))
        self.win.graph.graph_vars['pressure'].set(False)
        self.win.graph._graph_toggled('pressure')
        self.assertNotIn('pressure', self.win.model.graphs)
        self.assertNotIn('pressure', self.saved[-1]['graphs'])          # F6: the choice is stored
        self.assertEqual(self.saved[-1]['plot_period'], '7d')
        self.assertEqual(len(self.win.graph.fig.axes), 4)
        self.assertNotIn('MainThread', self.db.threads)

    def test_new_window_and_live_update(self):
        self.select('MD3WXA')
        self.win._open_new_window('MD1WXB')
        graph_win = self.win._graph_wins[-1]
        self.assertTrue(self.pump(lambda: bool(graph_win.graph.lines)))
        n = len(self.db.threads)
        self.win.update_tree_data()                                       # manager: new WX packets
        self.assertTrue(self.pump(lambda: len(self.db.threads) > n))
        self.assertNotIn('MainThread', self.db.threads)

    def test_small_window_keeps_controls_and_readable_graphs(self):
        """ GUI>APRS-6 #3/#4 and the closed graph window leaves the list """
        self.select('MD3WXA')
        for name in ('lum', 'dewpoint'):
            self.win.graph.graph_vars[name].set(True)
            self.win.graph._graph_toggled(name)
        self.win.geometry('480x320')
        self.assertTrue(self.pump(lambda: self.win.winfo_width() >= 760 and self.win.winfo_height() >= 540))
        self.root.update()
        self.win.graph._resize_done()
        self.assertGreaterEqual(self.win.paned.winfo_height() - self.win.paned.sashpos(0), 300)  # list gave way
        heights = [ax.get_window_extent().height for ax in self.win.graph.fig.axes]
        self.assertTrue(heights)
        self.assertGreaterEqual(min(heights), 40, heights)
        title = self.win.graph.fig.axes[0].title.get_window_extent()
        self.assertLessEqual(title.y1, self.win.graph.fig.bbox.height)    # first title inside the figure
        twin = [ax for ax in self.win.graph.fig.axes if ax.get_ylim() == (0.0, 360.0)]
        self.assertTrue(twin)
        for spine in twin[0].spines.values():
            self.assertEqual(spine.get_edgecolor()[:3],
                             tuple(int(self.win.graph.grid_color[i:i + 2], 16) / 255 for i in (1, 3, 5)))
        self.win._open_new_window('MD1WXB')
        graph_win = self.win._graph_wins[-1]
        graph_win.destroy_win()
        self.assertNotIn(graph_win, self.win._graph_wins)

    def test_theme_dark_and_light(self):
        import os
        from tkinter import ttk
        from cfg.constant import STYLES_AWTHEMES_PATH
        from gui.aprs.guiAPRS_wx_win import WXWin
        from gui.guiToplevelBase import apply_theme_background, theme_mismatches
        names = ['clam']
        if os.path.isdir(STYLES_AWTHEMES_PATH):
            try:
                self.root.tk.call('lappend', 'auto_path', STYLES_AWTHEMES_PATH)
                self.root.tk.call('package', 'require', 'awdark')
                names.append('awdark')
            except tk.TclError:
                pass
        for name in names:
            with self.subTest(theme=name):
                ttk.Style(self.root).theme_use(name)
                bg = apply_theme_background(self.root)
                self.win.destroy_win()
                self.win = WXWin(self.root_win)
                self.select('MD3WXA')
                self.assertEqual(theme_mismatches(self.win), [])
                self.assertEqual(self.win.graph.fig.get_facecolor()[:3],
                                 tuple(v / 65535 for v in self.root.winfo_rgb(bg)))


class _HitHub:
    """ hub that answers from its cache: a fresh hit never calls back (statistics_provider spec) """
    def __init__(self, hit):
        self.hit = hit
        self.callbacks = []

    def cached(self, kind, provider_id, callback=None, max_age=30.0, **args):
        self.callbacks.append(callback)
        return self.hit


class TestHubClient(unittest.TestCase):
    """ GUI>APRS-6 #1/#2 """

    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.root.withdraw()
        self.addCleanup(self.root.destroy)

    def pump(self, until, timeout=3.0):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            self.root.update()
            if until():
                return True
            time.sleep(0.02)
        return False

    def test_fresh_hit_does_not_poll_forever(self):
        from gui.aprs import guiAPRS_wx_win as mod
        client = mod.HubClient(self.root, _HitHub({'rows': []}))
        got = []
        with mock.patch.object(mod, 'HIT_WAIT_S', 0.1):
            for _ in range(5):
                client.request('table', got.append)
        self.assertEqual(len(got), 5)                         # the hit is shown at once
        self.assertTrue(self.pump(lambda: client.pending == 0 and client._poll_id is None))
        self.assertEqual(client._handlers, {})

    def test_late_refresh_of_stale_hit_still_shown(self):
        from gui.aprs import guiAPRS_wx_win as mod
        hub = _HitHub({'n': 1})
        client = mod.HubClient(self.root, hub)
        got = []
        client.request('table', got.append)
        threading.Thread(target=hub.callbacks[-1], args=({'n': 2},)).start()
        self.assertTrue(self.pump(lambda: got == [{'n': 1}, {'n': 2}]))
        self.assertTrue(self.pump(lambda: client._poll_id is None))

    def test_error_in_handler_does_not_end_poll_chain(self):
        from gui.aprs import guiAPRS_wx_win as mod
        hub = _HitHub(None)
        client = mod.HubClient(self.root, hub)
        got = []

        def bad(_result):
            raise ValueError('broken result')
        client.request('table', bad)
        client.request('table', got.append)
        hub.callbacks[0]({'n': 1})
        self.root.update()
        with self.assertLogs(level='ERROR'):
            self.assertTrue(self.pump(lambda: client.pending == 1))
        hub.callbacks[1]({'n': 2})
        self.assertTrue(self.pump(lambda: got == [{'n': 2}]))
        self.assertTrue(self.pump(lambda: client._poll_id is None))


if __name__ == '__main__':
    unittest.main()
