"""Statistics window frame (DEV-Statistik S4b) under xvfb: navigation, period bar, hub round trip, close."""
import time
import tkinter as tk
import unittest
from types import SimpleNamespace

from core.statistics.hub import StatisticsHub
from core.statistics.provider import StatProvider
from core.statistics.types import PanelDef, Series, SeriesSet, Table, TableDef, ColumnDef, ViewDef, Kpi
from gui.plots.statistic.model import OVERVIEW


class _Prov(StatProvider):
    id = 'ports'
    title_key = 'stat_area_ports'
    order = 10

    def tables(self):
        return [TableDef('types', 'stat_t_types', [ColumnDef('type', 'stat_c_type', 'text')])]

    def views(self):
        return [ViewDef('traffic', 'stat_v_port_traffic', [PanelDef('timeseries', ['frames']),
                                                           PanelDef('table', ['types'])])]

    def series(self, query):
        return SeriesSet(resolution='hour', buckets=[query.start], series=[Series('frames', [3.0], '0')])

    def table(self, table_id, start, end, entity_ids=None, limit=200):
        return Table('types', [['I', 3]])

    def kpis(self, start, end):
        return [Kpi('frames', 'stat_k_frames', 3.0)]


class _Off(StatProvider):
    id = 'routing'
    title_key = 'stat_area_ports'
    order = 40

    def available(self):
        return False, 'stat_no_db'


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
        core = SimpleNamespace(get_statistics=lambda: self.hub)
        self.manager = SimpleNamespace(stat_test=None)
        self.root_win = SimpleNamespace(main_win=self.root, toplevel_manager=self.manager,
                                        get_PH_mainGUI=lambda: core)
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

    def labels(self):
        return [w.cget('text') for w in self.win.body.winfo_children()]

    def test_overview_loads_through_hub(self):
        self.assertIs(self.manager.stat_test, self.win)
        self.assertTrue(self.pump(lambda: self.win._pending == 0))
        self.assertTrue(any('1 entries' in t for t in self.labels()), self.labels())

    def test_reload_from_buffer_finishes(self):
        self.assertTrue(self.pump(lambda: self.win._pending == 0))
        self.win._reload()                                          # fresh buffer: no hub job, no callback
        self.assertTrue(self.pump(lambda: self.win._pending == 0, timeout=1.0))
        self.assertNotIn('…', self.win._status.cget('text'))

    def test_navigation_and_unavailable_area(self):
        nav = self.win._nav
        self.assertEqual(nav.get_children(''), (OVERVIEW, 'ports', 'routing'))
        self.assertIn('off', nav.item('routing', 'tags'))
        nav.selection_set('routing')
        self.root.update()
        self.assertEqual(self.win.model.area, OVERVIEW)
        status = self.win._status.cget('text')
        self.assertTrue('Datenbank' in status or 'database' in status, status)
        nav.selection_set('ports')
        self.root.update()
        self.assertEqual((self.win.model.area, self.win.model.view_id), ('ports', 'traffic'))
        self.assertTrue(self.pump(lambda: self.win._pending == 0))
        texts = self.labels()
        self.assertTrue(any('1 series' in t for t in texts) and any('1 rows' in t for t in texts), texts)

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


if __name__ == '__main__':
    unittest.main()
