"""Port load: a gap (None) where PoPT was off, 0 % only where it ran without traffic (KOORDINATION 22.12.).
The run time comes from StatUptime (DEV-DB), written by the PortStat-Writer: one row per run, last_seen every
minute and at save(). Invented ports and values only."""
import time
import unittest
from datetime import datetime, timedelta
from unittest.mock import MagicMock

import cli  # noqa: F401  (import order: avoids circular imports)
from ax25.ax25_util import ax25PortStatistic
from ax25.ax25_util.ax25PortStatistic import PortStatistic
from core.statistics.port_provider import PortStatProvider
from core.statistics.types import Query

from stat_fake import row

H0 = datetime(2026, 12, 19, 0, 0, 0)
FMT = '%Y-%m-%d %H:%M:%S'


def _h(hours, minutes=0):
    return H0 + timedelta(hours=hours, minutes=minutes)


class UptimeDB:
    def __init__(self, runs):
        self.runs = [(a.strftime(FMT), b.strftime(FMT)) for a, b in runs]

    def stat_uptime_list(self, since=None, until=None):
        out = []
        for a, b in self.runs:
            if since is not None and b < since.strftime(FMT):
                continue
            if until is not None and a >= until.strftime(FMT):
                continue
            out.append((a, b))
        return out


class FakeMH:
    def __init__(self, db, rows):
        self.port_statistic = MagicMock()
        self.port_statistic._db = db
        self.rows = rows

    def PortStat_get_data_by_port_range(self, port_id, since, to=None):
        return [r for r in self.rows if since <= datetime.strptime(r[1], FMT) < to]


class TestBusyGaps(unittest.TestCase):

    def busy(self, runs):
        rows = [row(_h(0, 10).strftime(FMT), 0, N_pack=5, DATA_W_HEADER=5400),
                row(_h(3, 20).strftime(FMT), 0, N_pack=5, DATA_W_HEADER=5400)]
        mh = FakeMH(UptimeDB(runs) if runs is not None else object(), rows)
        prov = PortStatProvider(lambda: mh, lambda: {0: MagicMock(portname='DW')},
                                get_port_cfgs=lambda: {0: {'parm_baud': 1200}}, clock=lambda: _h(6).timestamp())
        res = prov.series(Query(['busy_pct'], _h(0).timestamp(), _h(5).timestamp(), 'hour'))
        return res.series[0].values

    def test_off_hours_are_gaps(self):
        # PoPT ran 23:00-01:30 and 03:00-03:40; earlier run known -> recording covers the whole range
        values = self.busy([(H0 - timedelta(hours=1), _h(1, 30)), (_h(3), _h(3, 40))])
        self.assertGreater(values[0], 0.0)
        self.assertEqual(values[1], 0.0)                # ran, nothing on the channel
        self.assertIsNone(values[2])                    # off
        self.assertGreater(values[3], 0.0)
        self.assertIsNone(values[4])                    # off after 03:40

    def test_before_the_first_recorded_run_stays_idle(self):
        # recording started 02:00 (update): before it nothing is known -> old behaviour (0 %)
        values = self.busy([(_h(2), _h(3, 40))])
        self.assertEqual(values[1], 0.0)
        self.assertEqual(values[2], 0.0)
        self.assertIsNone(values[4])

    def test_without_run_time_support_unchanged(self):
        values = self.busy(None)
        self.assertEqual([v == 0.0 for v in values], [False, True, True, False, True])


class RunDB:
    def __init__(self):
        self.starts, self.seen, self.rows = 0, [], []

    def stat_uptime_start(self, now=None):
        self.starts += 1
        return 7

    def stat_uptime_seen(self, row_id, now=None):
        self.seen.append(row_id)
        return True

    def PortStat_insert_data(self, data):
        self.rows.append(data)


class TestRunTimeWritten(unittest.TestCase):

    def test_start_beat_and_save(self):
        db = RunDB()
        stat = PortStatistic()
        stat.set_DB(db)                                 # starts the writer: the run row comes without traffic
        end = time.monotonic() + 3.0
        while db.starts == 0 and time.monotonic() < end:
            time.sleep(0.02)
        self.assertEqual(db.starts, 1)
        stat.uptime_beat()                              # within UPTIME_BEAT_S: nothing
        self.assertEqual(db.seen, [])
        stat._uptime_next = 0.0
        stat.uptime_beat()
        self.assertEqual(db.seen, [7])
        stat.save()                                     # program end: last_seen now
        self.assertEqual((db.starts, db.seen), (1, [7, 7]))
        self.assertEqual(ax25PortStatistic.UPTIME_BEAT_S, 60.0)
        self.assertTrue(stat.stop_writer())

    def test_db_without_uptime_support(self):
        stat = PortStatistic()
        db = MagicMock(spec=['PortStat_insert_data'])
        stat.set_DB(db)
        stat.save()
        self.assertIsNone(stat._uptime_id)


if __name__ == '__main__':
    unittest.main()
