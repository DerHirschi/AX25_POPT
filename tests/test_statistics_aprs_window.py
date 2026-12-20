"""Statistics window with the REAL aprs provider (ax25aprs/aprs_stat_provider.py) under xvfb:
one window test per provider (STATISTIK>APRS-1). The SQL DB is a fake with invented calls (MD<n>xxx);
weather stations as entities, one line per station, gaps stay gaps (PRIO 23 G1)."""
import cli  # noqa: F401  (import order: avoids circular imports)
import time
import tkinter as tk
import unittest
from datetime import datetime, timedelta
from types import SimpleNamespace

from ax25aprs.aprs_stat_provider import APRSStatProvider
from core.statistics.hub import StatisticsHub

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
                                   get_PH_mainGUI=lambda: core)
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

    def open(self):
        self.assertTrue(self.win.model.select('aprs', 'wx'))
        self.win.model.set_range(START, END)
        self.assertTrue(self.pump(lambda: self.win._pending == 0 and self.win._entity_list))
        self.assertTrue(self.pump(lambda: self.win._pending == 0))
        return self.win.model.describe('aprs')['views'][0], self.win._widgets

    def test_stations_in_selection_bar_newest_first(self):
        self.open()
        self.assertEqual([e.id for e in self.win._entity_list], ['MD1WXB', 'MD3WXA'])

    def test_temperature_one_line_per_station_gap_kept(self):
        view, widgets = self.open()
        idx = next(i for i, p in enumerate(view['panels']) if p['refs'] == ['wx_temp'])
        self.assertTrue(view['panels'][idx]['options'].get('by_entity'))
        ax = widgets[idx].fig.axes[0]
        lines = {ln.get_label(): ln for ln in ax.get_lines() if not ln.get_label().startswith('_')}
        label = next(lb for lb in lines if 'MD3WXA' in lb)
        self.assertTrue(any('MD1WXB' in lb for lb in lines), list(lines))
        ys = [None if y != y else float(y) for y in lines[label].get_ydata()]    # NaN -> None
        self.assertEqual(ys[:4], [4.0, 6.0, None, 8.0])                      # hour 2: gap, not 0
        texts = [t.get_text() for t in ax.texts]
        self.assertNotIn(self.win._getTabStr('stat_win_no_data'), texts)

    def test_station_table(self):
        view, widgets = self.open()
        idx = next(i for i, p in enumerate(view['panels']) if p['type'] == 'table')
        tree = widgets[idx].tree.tree
        rows = [tree.item(iid, 'values') for iid in tree.get_children()]
        self.assertEqual(sorted(str(r[0]) for r in rows), ['MD1WXB', 'MD3WXA'])


if __name__ == '__main__':
    unittest.main()
