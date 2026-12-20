"""APRS monitor common table (PRIO 23 G3) under xvfb: keyed replace through the index, sort by number and
time with arrow kept for new rows, filter on rows already shown, limit, clear."""
import cli  # noqa: F401  (import order: avoids circular imports)
import gc
import time
import tkinter as tk
import unittest
from datetime import datetime, timedelta

from ax25aprs.aprs_mon_filter import APRSMonFilter
from gui.aprs.guiAPRS_Monitor.mon_table import Col, MonTable, fmt_km, fmt_rx_time, sort_value

T0 = datetime(2026, 6, 1, 12, 0, 0)
COLS = [Col('node_id', 'ID', 80), Col('port', 'Port', 50), Col('dist', 'km', 50, kind='num'),
        Col('rx_time', 'Zeit', 120, kind='time')]


def pk(call, port='1'):
    return {'from': call, 'port_id': port, 'format': 'uncompressed', 'path': []}


class TestHelpers(unittest.TestCase):
    def test_formats_and_sort_values(self):
        self.assertEqual(fmt_rx_time(T0, T0 + timedelta(hours=1)), '12:00:00')
        self.assertEqual(fmt_rx_time(T0, T0 + timedelta(days=1)), '2026-06-01 12:00:00')
        self.assertEqual(fmt_rx_time('x'), 'x')
        self.assertEqual((fmt_km(4.25), fmt_km(18.4), fmt_km(-1), fmt_km(None)), ('4.2', '18', '', ''))
        self.assertLess(sort_value('num', 9), sort_value('num', 10))           # not '10' < '9'
        self.assertEqual(sort_value('num', -1)[0], 1)                          # unknown distance last
        self.assertEqual(sort_value('time', None)[0], 1)


class TestMonTable(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.root.withdraw()
        self.table = MonTable(self.root, COLS, keyed=True, max_rows=5)
        self.table.pack()

    def tearDown(self):
        if hasattr(self, 'root'):
            self.root.destroy()
            del self.table, self.root
            gc.collect()    # free the Tk variables here, not later in another test's thread (Tcl_AsyncDelete)

    def add(self, call, dist, minutes, port='1'):
        return self.table.add([call, port, dist, T0 + timedelta(minutes=minutes)], pk(call, port), key=call)

    def test_keyed_replace_newest_on_top(self):
        self.add('MD1AAA', 4.2, 0)
        self.add('MD2BBB', 18.0, 1)
        iid = self.add('MD1AAA', 5.0, 2)
        self.assertEqual(self.table.count(), 2)
        self.assertEqual(self.table.column_values('node_id'), ['MD1AAA', 'MD2BBB'])
        self.assertEqual(self.table.tree.set(iid, 'dist'), '5.0')

    def test_sort_number_and_time_with_arrow_kept(self):
        for call, dist, m in (('MD1AAA', 9.0, 0), ('MD2BBB', 10.0, 1), ('MD3CCC', -1, 2)):
            self.add(call, dist, m)
        self.table.sort_by('dist')
        self.assertEqual(self.table.column_values('node_id'), ['MD1AAA', 'MD2BBB', 'MD3CCC'])  # 9 < 10, none last
        self.assertTrue(self.table.tree.heading('dist', 'text').endswith('▲'))
        self.table.sort_by('dist')
        self.assertEqual(self.table.column_values('node_id'), ['MD2BBB', 'MD1AAA', 'MD3CCC'])
        self.assertTrue(self.table.tree.heading('dist', 'text').endswith('▼'))
        self.add('MD4DDD', 12.0, 3)                                            # sorted in after RESORT_MS
        end = time.monotonic() + 3
        while time.monotonic() < end and self.table.column_values('node_id')[0] != 'MD4DDD':
            self.root.update()
            time.sleep(0.02)
        self.assertEqual(self.table.column_values('node_id'), ['MD4DDD', 'MD2BBB', 'MD1AAA', 'MD3CCC'])
        self.table.sort_by('rx_time')                                          # time: newest first
        self.assertEqual(self.table.column_values('node_id')[0], 'MD4DDD')
        self.table.clear_sort()
        self.assertFalse(self.table.tree.heading('rx_time', 'text').endswith(('▲', '▼')))

    def test_filter_on_existing_rows_and_back(self):
        self.add('MD1AAA', 1, 0)
        self.add('MD2BBB', 2, 1, port='I-NET')
        self.add('MD1CCC', 3, 2)
        self.table.set_filter(APRSMonFilter({'calls': 'MD1*'}))
        self.assertEqual(self.table.column_values('node_id'), ['MD1CCC', 'MD1AAA'])
        self.assertEqual(self.table.shown_count(), 2)
        self.add('MD2BBB', 2, 3, port='I-NET')                                 # update of a hidden row
        self.assertEqual(self.table.shown_count(), 2)
        self.table.set_filter(APRSMonFilter({'source': 'is'}))
        self.assertEqual(self.table.column_values('node_id'), ['MD2BBB'])
        self.table.set_filter(APRSMonFilter({'calls': 'MD1*', 'tables': False}))   # monitor only
        self.assertEqual(self.table.column_values('node_id'), ['MD2BBB', 'MD1CCC', 'MD1AAA'])
        self.table.set_filter(None)
        self.assertEqual(self.table.shown_count(), 3)

    def test_limit_and_clear(self):
        for i in range(8):
            self.add(f'MD{i}AAA', i, i)
        self.assertEqual(self.table.count(), 5)
        self.assertEqual(self.table.column_values('node_id')[0], 'MD7AAA')
        self.assertNotIn('MD0AAA', self.table.column_values('node_id'))
        self.add('MD0AAA', 1, 9)                                               # old key gone: new row
        self.assertEqual(self.table.count(), 5)
        self.table.set_filter(APRSMonFilter({'calls': 'MD9*'}))               # all detached
        self.table.clear()
        self.assertEqual(self.table.count(), 0)
        self.table.set_filter(None)
        self.assertEqual(self.table.shown_iids(), [])

    def test_unkeyed_packets_and_many_rows_fast(self):
        table = MonTable(self.root, COLS, keyed=False, max_rows=10000)
        start = time.monotonic()
        for i in range(3000):
            table.add([f'MD{i % 9}AAA', '1', i % 50, T0], pk(f'MD{i % 9}AAA'))
        flt = APRSMonFilter({'calls': 'MD1*'})
        table.set_filter(flt)
        table.set_filter(None)
        self.assertEqual(table.count(), 3000)
        self.assertLess(time.monotonic() - start, 10.0)


if __name__ == '__main__':
    unittest.main()
