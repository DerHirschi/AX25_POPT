"""Statistics window with the REAL aprs provider (ax25aprs/aprs_stat_provider.py) under xvfb:
one window test per provider (STATISTIK>APRS-1). The SQL DB is a fake with invented calls (MD<n>xxx).
User 20.12.: APRS weather is not shown in the statistics window (only in the WX window, tested in
test_aprs_wx_window) - the provider has no view, the window must cope with that."""
import cli  # noqa: F401  (import order: avoids circular imports)
import time
import tkinter as tk
import unittest
from datetime import datetime, timedelta
from types import SimpleNamespace

from ax25aprs.aprs_stat_provider import APRSStatProvider
from core.statistics.hub import StatisticsHub
from stats_facade_fake import stats_facade

T0 = datetime(2026, 6, 1, 12, 0, 0)
START = T0.timestamp()
END = (T0 + timedelta(hours=6)).timestamp()


def _t(minutes):
    return (T0 + timedelta(minutes=minutes)).strftime('%Y-%m-%d %H:%M:%S')


def wx_row(call, minutes, temp, press='1013.0', wind='2.0'):
    return (press, '80', '', '', '', temp, '270', '', wind, '', call, 'c', 'JO31AA', '51.5', '7.5', _t(minutes),
            '4.2', '1')


def tree_row(call, minutes, temp):
    return (_t(minutes), call, '1', 'JO31AA', '4.2', '1013.0', '80', '', '', '0.5', temp, '270', '', '2.0', '',
            'Garten')


class _DB:
    def __init__(self):
        # MD3WXA: hours 0, 1, 3 (hour 2 missing); MD1WXB: hours 0 and 5
        self.rows = [wx_row('MD3WXA', 10, '4.0'), wx_row('MD3WXA', 70, '6.0'), wx_row('MD3WXA', 190, '8.0'),
                     wx_row('MD1WXB', 10, '9.0'), wx_row('MD1WXB', 310, '11.0')]
        self.tree = [tree_row('MD3WXA', 190, '8.0'), tree_row('MD1WXB', 310, '11.0')]

    def aprsWX_get_data_f_call(self, call):
        return [r for r in self.rows if r[10] == call]

    def aprsWX_get_data_f_wxTree(self, last_rx_days=0):
        return list(self.tree)


class TestAprsProviderInWindow(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.root.withdraw()
        db = _DB()
        self.hub = StatisticsHub(None, factories=())
        self.hub.register(APRSStatProvider(get_db=lambda: db, clock=lambda: END))
        core = SimpleNamespace(get_statistics=lambda: self.hub)
        root_win = SimpleNamespace(main_win=self.root, toplevel_manager=SimpleNamespace(),
                                   get_PH_mainGUI=lambda: core,
                                   get_ui_client=lambda: stats_facade(core))
        from gui.plots.statistic.window import StatWindow
        self.win = StatWindow(root_win)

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

    def test_no_weather_view(self):
        area = next(a for a in self.win.model.nav() if a['id'] == 'aprs')
        self.assertTrue(area['available'])
        self.assertEqual(area['views'], [])
        self.assertFalse(self.win.model.select('aprs', 'wx'))
        # areas without a view are hidden in the navigation (statistik c4c9476a)
        self.assertFalse(self.win._nav.exists('aprs'))

    def test_click_on_area_keeps_overview(self):
        # the aprs area is hidden (no view), so nothing can select it
        self.assertFalse(self.win._nav.exists('aprs'))
        self.win._nav_selected()
        self.root.update()
        self.assertEqual(self.win.model.area, 'overview')
        self.assertTrue(self.pump(lambda: self.win._pending == 0))


if __name__ == '__main__':
    unittest.main()
