"""Statistics window with the REAL aprs_traffic provider (core/statistics/aprs_provider.py) under xvfb: one
window test per provider. The monitor counters are a stand-in with an hourly ring and invented calls."""
import time
import tkinter as tk
import unittest
from types import SimpleNamespace

from core.statistics.aprs_provider import APRSTrafficProvider
from core.statistics.hourly import HourlyCounters
from core.statistics.hub import StatisticsHub
from stats_facade_fake import stats_facade

NOW = time.time()


class _Stats:
    def __init__(self):
        self.started = NOW - 7200
        self.t = NOW - 5400
        self.hourly = HourlyCounters(clock=lambda: self.t)
        for name in ('rx_rf', 'type:pos', 'st:MD1AAA', 'dg:MD9DIG', 'dec:digi_ok', 'rx_is', 'type:msg',
                     'dec:ig_is_ok', 'dec:ig_rate'):
            self.hourly.add(name)
        self.t = NOW - 60
        for name in ('rx_rf', 'type:pos', 'st:MD2BBB', 'rx_rf', 'type:msg', 'st:MD1AAA', 'dec:ig_rf_ok'):
            self.hourly.add(name)

    def snapshot(self, window='10m'):
        return {}


class TestAprsTrafficInWindow(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.root.withdraw()
        self.stats = _Stats()
        self.hub = StatisticsHub(None, factories=())
        self.hub.register(APRSTrafficProvider(get_mon_stats=lambda: self.stats))
        core = SimpleNamespace(get_statistics=lambda: self.hub)
        self.root_win = SimpleNamespace(main_win=self.root, toplevel_manager=SimpleNamespace(),
                                        get_PH_mainGUI=lambda: core,
                                        get_ui_client=lambda: stats_facade(core))
        from gui.plots.statistic.window import StatWindow
        self.win = StatWindow(self.root_win)

    def tearDown(self):
        if hasattr(self, 'win'):
            self.win.destroy_win()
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

    def open(self, view_id):
        self.assertTrue(self.win.model.select('aprs_traffic', view_id))
        self.assertTrue(self.pump(lambda: self.win._pending == 0), view_id)
        return self.win._widgets

    @staticmethod
    def rows(panel):
        tree = panel.tree.tree
        return [tuple(str(v) for v in tree.item(iid, 'values')) for iid in tree.get_children()]

    def test_area_is_shown(self):
        self.assertTrue(self.win._nav.exists('aprs_traffic'))
        area = next(a for a in self.win.model.nav() if a['id'] == 'aprs_traffic')
        self.assertEqual([v['id'] for v in area['views']], ['packets', 'gateway', 'messages', 'stations'])

    def test_every_view_draws(self):
        for view in ('packets', 'gateway', 'messages', 'stations'):
            widgets = self.open(view)
            self.assertTrue(widgets, view)
            self.assertNotIn('Traceback', self.win._status.cget('text'), view)

    def test_packets_tiles(self):
        from gui.plots.statistic.panels import KpiTiles
        tiles = self.open('packets')[0]
        self.assertIsInstance(tiles, KpiTiles)
        self.assertEqual(tiles.tiles[('aprs_traffic', 'rx')], '4')
        self.assertEqual(tiles.tiles[('aprs_traffic', 'stations')], '2')
        self.assertEqual(tiles.tiles[('aprs_traffic', 'msg')], '2')

    def test_decision_table_is_translated(self):
        from gui.plots.statistic.panels import TablePanel
        table = self.open('gateway')[3]
        self.assertIsInstance(table, TablePanel)
        rows = self.rows(table)
        self.assertEqual(len(rows), 4)                  # four decisions (WEB-76: no total row)
        for row in rows[:4]:
            self.assertFalse(row[0].startswith('stat_aprs_part'), row)
            self.assertFalse(row[1].startswith('aprs_dec_'), row)

    def test_stations_table(self):
        tables = self.open('stations')
        self.assertEqual([r[0] for r in self.rows(tables[0])], ['MD1AAA', 'MD2BBB'])
        self.assertEqual([r[0] for r in self.rows(tables[1])], ['MD9DIG'])


if __name__ == '__main__':
    unittest.main()
