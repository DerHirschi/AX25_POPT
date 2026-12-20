import cli  # noqa: F401  (import order: avoids circular imports)
"""
WX plot shows wrong values (SKIZZE_APRS_GUI W1-W3): a missing value must be a gap at its own
time, never a 0 and never the next value moved onto an earlier time; rows in any order.
"""
import math
import tkinter as tk
import unittest
from datetime import datetime, timedelta

from ax25aprs.aprs_wx import WX_PLOT_KEYS, wx_newest_row, wx_plot_series

T0 = datetime(2026, 6, 1, 12, 0, 0)


def row(minutes, temp='', rain='', pressure='1013.0', call='MD3WXA', time=None):
    """ one row of db.aprsWX_get_data_f_call(); only the columns the plot reads are filled """
    r = ['' for _ in range(18)]
    r[0], r[4], r[5] = pressure, rain, temp
    r[10], r[11], r[12], r[13], r[14] = call, 'test', 'JO31AA', '51.5', '7.5'
    r[15] = time if time is not None else (T0 + timedelta(minutes=minutes)).strftime('%Y-%m-%d %H:%M:%S')
    return tuple(r)


class TestSeries(unittest.TestCase):

    def test_gap_stays_at_its_time(self):
        rows = [row(0, temp='5.0', rain='1.0'),
                row(10, temp='6.0', rain=''),          # no rain value in this packet
                row(20, temp='7.0', rain='3.0')]
        times, values = wx_plot_series(rows)
        self.assertEqual(len(times), 3)
        self.assertEqual(values['Rain Day'], [1.0, None, 3.0])     # before: [1.0, 3.0, 0]
        self.assertEqual(values['Temperature'], [5.0, 6.0, 7.0])

    def test_every_series_has_one_value_per_time(self):
        rows = [row(m, temp=str(m) if m % 2 else '') for m in range(10)]
        times, values = wx_plot_series(rows)
        for key in WX_PLOT_KEYS:
            self.assertEqual(len(values[key]), len(times), key)

    def test_no_invented_zero(self):
        times, values = wx_plot_series([row(0, temp=''), row(5, temp='')])
        self.assertEqual(values['Temperature'], [None, None])
        self.assertNotIn(0, values['Temperature'])

    def test_zero_measured_stays_zero(self):
        _, values = wx_plot_series([row(0, temp='0'), row(5, temp='-0.5')])
        self.assertEqual(values['Temperature'], [0.0, -0.5])

    def test_rows_in_any_order_are_sorted(self):
        rows = [row(20, temp='7'), row(0, temp='5'), row(10, temp='6')]
        times, values = wx_plot_series(rows)
        self.assertEqual(times, sorted(times))
        self.assertEqual(values['Temperature'], [5.0, 6.0, 7.0])

    def test_unreadable_time_and_values(self):
        rows = [row(0, temp='5'), row(0, temp='9', time='kaputt'), row(5, temp='x'), ('short',), None]
        times, values = wx_plot_series(rows)
        self.assertEqual(len(times), 2)
        self.assertEqual(values['Temperature'], [5.0, None])

    def test_datetime_time_column(self):
        times, _ = wx_plot_series([row(0, temp='1', time=T0)])
        self.assertEqual(times, [T0])

    def test_newest_row(self):
        rows = [row(20, temp='7'), row(0, temp='5'), row(10, temp='6')]
        self.assertEqual(wx_newest_row(rows)[5], '7')
        self.assertIsNone(wx_newest_row([]))


class _Root:
    def __init__(self):
        self.main_win = tk.Tk()
        self.main_win.withdraw()


class TestPlotWindow(unittest.TestCase):
    """ the real window (xvfb): plotted lines carry NaN at the gap, at the right x """

    def setUp(self):
        try:
            self.root = _Root()
        except tk.TclError as ex:      # pragma: no cover - no display
            self.skipTest(f'no display: {ex}')
        self.addCleanup(self.root.main_win.destroy)

    def test_plotted_rain_has_gap(self):
        from gui.plots.guiAPRS_wx_plot import WXPlotWindow
        rows = [row(20, temp='7.0', rain='3.0'), row(0, temp='5.0', rain='1.0'), row(10, temp='6.0', rain='')]
        win = WXPlotWindow(self.root, rows)
        self.addCleanup(win.destroy_plot)
        lines = {ln.get_label(): ln for ln in win.plot1.get_lines()}
        rain = list(lines['Rain Day'].get_ydata())
        self.assertEqual(rain[0], 1.0)
        self.assertTrue(math.isnan(rain[1]))
        self.assertEqual(rain[2], 3.0)
        x = list(lines['Rain Day'].get_xdata())
        self.assertEqual(len(x), 3)
        self.assertGreater(x[0], x[1])          # x = hours ago: oldest first, largest value
        self.assertGreater(x[1], x[2])
        self.assertEqual(win.title(), 'WX Plot MD3WXA')
        self.assertNotIn('Wind Speed', lines)   # no value at all: no line


if __name__ == '__main__':
    unittest.main()
