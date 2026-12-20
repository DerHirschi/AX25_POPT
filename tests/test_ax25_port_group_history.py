"""
Port group statistics for the D3 window (STATISTIK>AX25-2): station_rows().last_s per member (W1) and
history() with member counters per wall clock hour (F1). Virtual clocks; calls are free inventions.
"""
import unittest

from ax25.ax25_ports import port_group as pg
from ax25.ax25_ports.port_group import PortGroup


class Clock:
    def __init__(self, t):
        self.now = t

    def __call__(self):
        return self.now


class Case(unittest.TestCase):
    def setUp(self):
        self.mono = Clock(1000.0)
        self.wall = Clock(3600.0 * 500000 + 10)
        self.g = PortGroup(dict(primary=1, members=[1, 2, 3]), clock=self.mono, wall_clock=self.wall)

    def later(self, s):
        self.mono.now += s
        self.wall.now += s

    def rx(self, raw, *ports, call='MD2BBB'):
        return [self.g.rx_in(raw, p, call=call) for p in ports]


class TestLastS(Case):
    def test_seconds_since_last_reception_per_member(self):
        self.rx(b'a', 1, 2)
        self.later(5)
        self.rx(b'b', 1)
        self.later(2)
        row = self.g.station_rows()[0]
        self.assertEqual(row['last_s'], {1: 2.0, 2: 7.0})
        self.assertEqual(row['age_s'], 2.0)


class TestHistory(Case):
    def test_counts_per_hour_and_member(self):
        self.rx(b'a', 1, 2, 3)
        self.rx(b'b', 2)
        self.later(3600)
        self.rx(b'c', 3)
        self.later(10)                                             # > dedup window
        self.rx(b'd', 1)                                           # c left the window: only heard on 3
        h = self.g.history()
        self.assertEqual(len(h), 2)
        self.assertEqual(h[0]['hour_ts'], 3600 * 500000)
        self.assertEqual(h[0]['ports'][1], dict(rx=1, first=1, dup=0, only_here=0))
        self.assertEqual(h[0]['ports'][2], dict(rx=2, first=1, dup=1, only_here=0))
        self.assertEqual(h[1]['ports'][3], dict(rx=1, first=1, dup=0, only_here=1))
        self.assertEqual(h[1]['hour_ts'] - h[0]['hour_ts'], 3600)

    def test_kept_over_reset_counters_and_bounded(self):
        for i in range(pg.HISTORY_H + 5):
            self.rx(bytes([i]), 1)
            self.later(3600)
        self.g.reset_counters()
        h = self.g.history()
        self.assertEqual(len(h), pg.HISTORY_H)
        self.assertEqual(h[-1]['hour_ts'] - h[0]['hour_ts'], (pg.HISTORY_H - 1) * 3600)

    def test_history_is_a_copy(self):
        self.rx(b'a', 1)
        self.g.history()[0]['ports'][1]['rx'] = 99
        self.assertEqual(self.g.history()[0]['ports'][1]['rx'], 1)


if __name__ == '__main__':
    unittest.main()
