"""Statistics window frame (DEV-Statistik S4b) under xvfb: navigation, period bar, hub round trip, close."""
import time
import tkinter as tk
import unittest
from types import SimpleNamespace

from core.statistics.hub import StatisticsHub
from core.statistics.provider import StatProvider
from core.statistics.types import MetricDef, PanelDef, Series, SeriesSet, Table, TableDef, ColumnDef, ViewDef, Kpi
from gui.plots.statistic.model import AUDIT, OVERVIEW
from stats_facade_fake import stats_facade


class _Prov(StatProvider):
    id = 'ports'
    title_key = 'stat_area_ports'
    order = 10

    def metrics(self):
        return [MetricDef('frames', 'stat_m_frames', 'count', 'counter', 'port')]

    def tables(self):
        return [TableDef('types', 'stat_t_types', [ColumnDef('type', 'stat_c_type', 'text'),
                                                   ColumnDef('count', 'stat_c_count', 'count')])]

    def views(self):
        return [ViewDef('traffic', 'stat_v_port_traffic', [PanelDef('timeseries', ['frames']),
                                                           PanelDef('table', ['types'])]),
                ViewDef('state', 'stat_v_port_load', [PanelDef('kpi', ['frames']),          # like 'mcast'
                                                      PanelDef('table', ['types'])])]

    def series(self, query):
        return SeriesSet(resolution='hour', buckets=[query.start], series=[Series('frames', [3.0], '0')])

    def table(self, table_id, start, end, entity_ids=None, limit=200):
        return Table('types', [['I', 3]])

    def kpis(self, start, end):
        return [Kpi('frames', 'stat_k_frames', 3.0), Kpi('ports', 'stat_k_ports', 2.0)]


class _Off(StatProvider):
    id = 'routing'
    title_key = 'stat_area_ports'
    order = 40

    def available(self):
        return False, 'stat_no_db'


class _KpiOnly(StatProvider):
    """ like 'aprs' after APRS>STATISTIK-5: overview KPIs, no views """
    id = 'aprs'
    title_key = 'stat_area_aprs'
    order = 50

    def kpis(self, start, end):
        return [Kpi('rx_10m', 'stat_k_frames', 7.0)]


def datetime_text(ts, fmt):
    from datetime import datetime
    return datetime.fromtimestamp(ts).strftime(fmt)


class TestStatWindow(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.root.withdraw()
        self.hub = StatisticsHub(None, factories=())
        self.hub.register(_Prov())
        self.hub.register(_Off())
        self.hub.register(_KpiOnly())
        core = SimpleNamespace(get_statistics=lambda: self.hub)
        self.manager = SimpleNamespace(stat_test=None)
        self.root_win = SimpleNamespace(main_win=self.root, toplevel_manager=self.manager,
                                        get_PH_mainGUI=lambda: core,
                                        get_ui_client=lambda: stats_facade(core))
        from gui.plots.statistic.window import StatWindow
        self.win = StatWindow(self.root_win, manager_attr='stat_test')

    def tearDown(self):
        if hasattr(self, 'win'):
            try:
                self.win.destroy_win()
            except tk.TclError:
                pass
            self.hub.stop(timeout=2.0)
            self.root.destroy()

    def pump(self, until, timeout=5.0):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            self.root.update()
            if until():
                return True
            time.sleep(0.02)
        return False

    def test_overview_loads_through_hub(self):
        self.assertIs(self.manager.stat_test, self.win)
        self.assertTrue(self.pump(lambda: self.win._pending == 0))
        self.assertEqual(self.win._tiles.tiles, {('ports', 'frames'): '3', ('ports', 'ports'): '2',
                                                 ('aprs', 'rx_10m'): '7'})         # KPIs without a view stay
        self.assertIn('aprs', self.win._area_titles)

    def test_period_label_fits_every_language(self):
        """ period bar: two-digit year, label width from the longest language (vps classic +12 px, GUI-2) """
        from datetime import datetime
        from cfg.string_tab import STR_TABLE
        from gui.plots.statistic.window import RANGE_FMT, RANGE_WIDTH
        stamp = datetime(2026, 12, 23, 23, 59).strftime(RANGE_FMT)
        lengths = [len(f.format(stamp, stamp)) for f in STR_TABLE['stat_win_from_to']]
        self.assertEqual(max(lengths), RANGE_WIDTH, lengths)
        self.assertLess(RANGE_WIDTH, 36, 'shorter than the old label: the bar is narrower')

    def test_period_label_shows_the_short_date(self):
        from gui.plots.statistic.window import RANGE_FMT
        self.assertTrue(self.pump(lambda: self.win._pending == 0))
        text = self.win._range_lbl.cget('text')
        m = self.win.model
        self.assertIn(datetime_text(m.start, RANGE_FMT), text)
        self.assertIn(datetime_text(m.end, RANGE_FMT), text)
        from gui.plots.statistic.window import RANGE_WIDTH
        self.assertEqual(int(str(self.win._range_lbl.cget('width'))), RANGE_WIDTH)

    def test_chart_without_neighbour_takes_the_whole_row(self):
        from gui.plots.statistic.panels import ChartPanel
        self.assertTrue(self.win.model.select('ports', 'traffic'))       # one chart, then a table
        self.assertTrue(self.pump(lambda: self.win._pending == 0))
        chart = [w for w in self.win._widgets.values() if isinstance(w, ChartPanel)][0]
        self.assertEqual(int(chart.grid_info()['columnspan']), 2)

    def test_reload_from_buffer_finishes(self):
        self.assertTrue(self.pump(lambda: self.win._pending == 0))
        self.win._reload()                                          # fresh buffer: no hub job, no callback
        self.assertTrue(self.pump(lambda: self.win._pending == 0, timeout=1.0))
        self.assertNotIn('…', self.win._status.cget('text'))

    def test_navigation_and_unavailable_area(self):
        nav = self.win._nav
        self.assertEqual(nav.get_children(''), (OVERVIEW, AUDIT, 'ports', 'routing'))   # 'aprs' has no views: hidden
        self.assertIn('off', nav.item('routing', 'tags'))
        nav.selection_set('routing')
        self.root.update()
        self.assertEqual(self.win.model.area, OVERVIEW)
        status = self.win._status.cget('text')
        self.assertTrue('Datenbank' in status or 'database' in status, status)
        self.win._update_status()                       # a late hub result keeps the hint (was flaky)
        status = self.win._status.cget('text')
        self.assertTrue('Datenbank' in status or 'database' in status, status)
        nav.selection_set('ports')
        self.root.update()
        self.assertEqual((self.win.model.area, self.win.model.view_id), ('ports', 'traffic'))
        self.assertTrue(self.pump(lambda: self.win._pending == 0))
        chart, table = self.win._widgets[0], self.win._widgets[1]
        self.assertEqual(chart.result.series[0].values, [3.0])
        self.assertEqual(table.tree.tree.item('0', 'values'), ('I', '3'))
        self.root.update()
        self.win._period_btn['7d'].invoke()                         # new range: same panels, new data
        self.assertIs(self.win._widgets[0], chart)

    def test_kpi_panel_in_a_view_shows_its_tiles(self):
        from gui.plots.statistic.panels import KpiTiles
        self.assertTrue(self.win.model.select('ports', 'state'))
        self.win.model.set_compare('prev')
        self.assertTrue(self.pump(lambda: self.win._pending == 0))
        tiles = self.win._widgets[0]
        self.assertIsInstance(tiles, KpiTiles)
        self.assertEqual(tiles.tiles, {('ports', 'frames'): '3'})           # only the panel's refs
        self.assertEqual([k.id for _pid, k in tiles.compare], ['frames'])

    def test_period_bar(self):
        m = self.win.model
        self.win._period_btn['7d'].invoke()
        self.assertEqual(m.period_name, '7d')
        self.assertIn('pressed', self.win._period_btn['7d'].state())
        self.assertNotIn('pressed', self.win._period_btn['24h'].state())
        span = m.span
        self.win._back_btn.invoke()
        self.assertEqual(m.period_name, '24h')
        self.assertNotEqual(m.span, span)
        self.assertIn('disabled', self.win._back_btn.state())

    def test_menu_delete_all_resets_port_statistics(self):
        from unittest.mock import MagicMock, patch
        from gui.plots.statistic import window as wmod
        mh = MagicMock()
        ui = stats_facade(SimpleNamespace(get_statistics=lambda: self.hub, get_mh=lambda: mh))
        self.root_win.get_ui_client = lambda: ui
        with patch.object(wmod.messagebox, 'askokcancel', return_value=False):
            self.win._reset_port_stat()
        mh.PortStat_reset.assert_not_called()
        with patch.object(wmod.messagebox, 'askokcancel', return_value=True):
            self.win._reset_port_stat()
        mh.PortStat_reset.assert_called_once_with()                     # command stats.port_reset
        self.assertEqual([c[0] for c in ui.calls], ['stats.port_reset'])
        # Fern-S2: no admin - refused, the reason in the status line, nothing reset
        ui.refuse.add('stats.port_reset')
        with patch.object(wmod.messagebox, 'askokcancel', return_value=True), self.assertLogs('PoPT', 'WARNING'):
            self.win._reset_port_stat()
        mh.PortStat_reset.assert_called_once_with()
        self.assertIn('stats.port_reset', self.win._status.cget('text'))

    def test_minimised_no_refresh_no_poll(self):
        from unittest.mock import patch
        self.assertTrue(self.pump(lambda: self.win._pending == 0))
        with patch.object(self.win, 'state', return_value='iconic'), \
                patch.object(self.win.model, 'refresh') as refresh, \
                patch.object(self.win, '_on_result') as on_result:
            self.win._inbox.put((self.win._gen, None, None))
            self.win._poll()
            on_result.assert_not_called()                        # stays in the queue
            for after_id in list(self.win._after_ids):
                self.win.after_cancel(after_id)
            self.win._after_ids = []
            self.win._schedule_refresh()
            tick = self.root.tk.call('after', 'info', self.win._after_ids[0])[0]
            self.root.tk.call(tick)
            refresh.assert_not_called()
        self.assertTrue(self.win._missed_refresh)
        with patch.object(self.win.model, 'refresh') as refresh:
            self.win._on_map()
        refresh.assert_called_once_with()
        self.assertFalse(self.win._missed_refresh)
        self.win._inbox.get_nowait()

    def test_refresh_error_keeps_refreshing(self):
        # PRIO 28: an exception in model.refresh() must not end the refresh loop; logged once per error
        from unittest.mock import patch
        from gui.plots.statistic import window as wmod
        # the first load must be done: a tick while loading skips model.refresh() on purpose (R51 Last-Wackler)
        self.assertTrue(self.pump(lambda: not self.win._loading(), 10))
        for after_id in list(self.win._after_ids):
            self.win.after_cancel(after_id)
        self.win._after_ids = []
        self.win.model.period_name = '24h'
        with patch.object(self.win, '_iconic', return_value=False), \
                patch.object(self.win.model, 'refresh', side_effect=RuntimeError('boom')), \
                patch.object(wmod.logger, 'error') as log_error:
            self.win._schedule_refresh()
            for _ in range(2):
                tick = self.root.tk.call('after', 'info', self.win._after_ids[0])[0]
                self.root.tk.call(tick)
                self.assertEqual(len(self.win._after_ids), 1)    # next tick planned again
        self.assertEqual(log_error.call_count, 1)

    def test_refresh_waits_for_a_running_load(self):
        # bug hunt pi1 (20 ports x 30 days): a view slower than REFRESH_MS was reloaded every 30 s - the answers of
        # the running load were dropped and the view never showed
        from unittest.mock import patch
        from gui.plots.statistic import window as wmod
        for after_id in list(self.win._after_ids):
            self.win.after_cancel(after_id)
        self.win._after_ids = []
        self.win.model.period_name = '24h'

        def tick():
            self.root.tk.call(self.root.tk.call('after', 'info', self.win._after_ids[0])[0])
        clock = [5000.0]
        with patch.object(self.win, '_iconic', return_value=False), \
                patch.object(wmod.time, 'monotonic', lambda: clock[0]), \
                patch.object(self.win.model, 'refresh') as refresh:
            self.win._reload_t, self.win._pending = clock[0], 2           # a load waits for two answers
            self.win._schedule_refresh()
            tick()
            refresh.assert_not_called()
            clock[0] += wmod.PENDING_MAX_S + 1                              # an answer got lost: refresh again
            tick()
            refresh.assert_called_once_with()
            self.win._pending = 0                                           # loaded: the clock moves on
            clock[0] += 1
            tick()
            self.assertEqual(refresh.call_count, 2)
        self.win._pending = 0

    def test_load_sets_its_start(self):
        from unittest.mock import patch
        from gui.plots.statistic import window as wmod
        with patch.object(wmod.time, 'monotonic', return_value=4242.0):
            self.win._reload()
        self.assertEqual(self.win._reload_t, 4242.0)
        self.assertTrue(self.pump(lambda: self.win._pending == 0))

    def test_no_unthemed_tk_background_shows(self):
        # awdark: white stripes were the tk.Toplevel background between padded children
        kids = [w for w in self.win.winfo_children() if w.winfo_class() != 'Menu']
        self.assertEqual(kids, [self.win.content])
        self.assertEqual(self.win.content.winfo_class(), 'TFrame')
        info = self.win.content.pack_info()
        self.assertEqual((str(info['padx']), str(info['pady'])), ('0', '0'))
        self.win.model.select('ports', 'traffic')
        self.root.update()
        for widget in self.win._widgets.values():
            canvas = getattr(widget, 'canvas', None)
            if canvas is not None:
                self.assertEqual(int(canvas.get_tk_widget().cget('highlightthickness')), 0)

    def test_close_cancels_timers_and_deregisters(self):
        self.assertTrue(self.win._after_ids)
        gen = self.win._gen
        self.win.destroy_win()
        self.assertEqual(self.win._after_ids, [])
        self.assertGreater(self.win._gen, gen)
        self.assertIsNone(self.manager.stat_test)
        self.root.update()                                          # late results do not raise
        del self.win
        self.hub.stop(timeout=2.0)
        self.root.destroy()



class TestPortViewsRender(unittest.TestCase):
    """All views of the real 'ports' provider draw with data (fake MH rows of the last hours)."""

    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.root.withdraw()
        from datetime import datetime, timedelta
        from unittest.mock import MagicMock
        from core.statistics.port_provider import PortStatProvider
        from stat_fake import row
        from test_statistics_port_provider import FakeMH, _port
        mh = FakeMH()
        now = datetime.now().replace(second=0, microsecond=0)
        mh.rows[0] = [row((now - timedelta(hours=h, minutes=m)).strftime('%Y-%m-%d %H:%M:%S'), 0,
                          N_pack=4, n_I=2, I=200, n_UI=1, UI=50, n_REJ=1, n_RR=1, RR=16,
                          DATA_W_HEADER=300, DATA=200) for h in range(1, 6) for m in (5, 25)]
        self.hub = StatisticsHub(None, factories=())
        self.hub.register(PortStatProvider(lambda: mh, lambda: {0: _port('DW'), 1: _port('AXIP')},
                                           get_port_cfgs=lambda: {0: {'parm_baud': 1200}}))
        core = SimpleNamespace(get_statistics=lambda: self.hub)
        root_win = SimpleNamespace(main_win=self.root, toplevel_manager=SimpleNamespace(),
                                   get_PH_mainGUI=lambda: core,
                                   get_ui_client=lambda: stats_facade(core))
        from gui.plots.statistic.window import StatWindow
        self.win = StatWindow(root_win)
        self.MagicMock = MagicMock

    def tearDown(self):
        if hasattr(self, 'win'):
            self.win.destroy_win()
            self.hub.stop(timeout=2.0)
            self.root.destroy()

    def pump(self, until, timeout=5.0):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            self.root.update()
            if until():
                return True
            time.sleep(0.02)
        return False

    def test_every_view_draws(self):
        from gui.plots.statistic.panels import ChartPanel, TablePanel
        self.win.model.set_compare('prev')
        views = [v['id'] for v in self.win.model.describe('ports')['views']]
        self.assertEqual(views, ['traffic', 'ports', 'load', 'quality', 'profile'])
        for view in views:
            self.win.model.select('ports', view)
            self.assertTrue(self.pump(lambda: self.win._pending == 0), view)
            self.root.update()
            self.assertEqual((self.win.model.view_id, self.win._nav.selection()), (view, (f'ports:{view}',)))
            self.assertTrue(self.win._widgets, view)
            for idx, widget in self.win._widgets.items():
                if isinstance(widget, ChartPanel):
                    self.assertIsNotNone(widget.result, (view, idx))
                    self.assertTrue(widget.fig.axes, (view, idx))
                    texts = [t.get_text() for ax in widget.fig.axes for t in ax.texts]
                    if widget.panel['type'] != 'timeseries' or view != 'quality':
                        self.assertNotIn(self.win._getTabStr('stat_win_no_data'), texts, (view, idx))
                else:
                    self.assertIsInstance(widget, TablePanel)
                    self.assertTrue(widget.tree.tree.get_children(''), (view, idx))

    def test_ports_compared_one_line_per_port_and_selection(self):
        self.win.model.select('ports', 'ports')
        self.assertTrue(self.pump(lambda: self.win._pending == 0 and self.win._entity_list))
        self.assertEqual(sorted([e.id for e in self.win._entity_list]), ['0', '1'])     # 2 ports: no preselection
        self.assertIsNone(self.win.model.entities())
        lines = [ln.get_label() for ln in self.win._widgets[0].fig.axes[0].get_lines()]
        self.assertEqual(lines, ['0 DW', '1 AXIP'])
        self.win._apply_entities(['0'])
        self.assertEqual(self.win.model.entities(), ['0'])
        self.assertTrue(self.pump(lambda: self.win._pending == 0))
        self.assertEqual([ln.get_label() for ln in self.win._widgets[0].fig.axes[0].get_lines()], ['0 DW'])
        rows = [self.win._widgets[2].tree.tree.item(i, 'values')[0] for i in self.win._widgets[2].tree.tree.get_children('')]
        self.assertTrue(all(not str(r).startswith('1') for r in rows), rows)

    def test_view_change_disposes_charts(self):
        from unittest.mock import patch
        from gui.plots.statistic import window as wmod
        from gui.plots.statistic.panels import ChartPanel
        self.win.model.select('ports', 'traffic')
        self.assertTrue(self.pump(lambda: self.win._pending == 0))
        charts = [w for w in self.win._widgets.values() if isinstance(w, ChartPanel)]
        self.assertTrue(charts)
        with patch.object(ChartPanel, 'dispose', autospec=True, side_effect=ChartPanel.dispose) as dispose, \
                patch.object(wmod.gc, 'collect', wraps=wmod.gc.collect) as collect:
            self.win.model.select('ports', 'load')
        self.assertEqual(sorted(id(c.args[0]) for c in dispose.call_args_list), sorted(id(c) for c in charts))
        self.assertTrue(collect.called)
        self.assertTrue(all(not c.fig.axes for c in charts))

    def test_drag_zoom_sets_range(self):
        from gui.plots.statistic.panels import ChartPanel
        self.win.model.select('ports', 'load')
        self.assertTrue(self.pump(lambda: self.win._pending == 0))
        chart = next(w for w in self.win._widgets.values() if isinstance(w, ChartPanel))
        buckets = chart._buckets
        chart._zoomed(2.2, 5.8)
        self.assertEqual((self.win.model.start, self.win.model.end), (buckets[2], buckets[7]))
        self.assertEqual(self.win.model.period_name, '')



class TestRawCell(unittest.TestCase):
    def test_number_keeps_decimals_count_does_not(self):
        from gui.plots.statistic.panels import raw_cell
        self.assertEqual(raw_cell(1.37, 'number'), '1.4')
        self.assertEqual(raw_cell(1.37, 'count'), '1')
        self.assertEqual(raw_cell(None, 'number'), '–')

    def test_text_in_number_column_does_not_raise(self):
        from gui.plots.statistic.panels import raw_cell
        for unit in ('s', 'ms', 'percent', 'humidity', 'count', 'bytes', 'number'):
            self.assertEqual(raw_cell('', unit), '')                  # e.g. total row of a table
            self.assertEqual(raw_cell('Total', unit), 'Total')
        self.assertEqual(raw_cell(float('inf'), 'count'), 'inf')
        self.assertEqual(raw_cell(2.25, 's'), '2.2')


if __name__ == '__main__':
    unittest.main()
