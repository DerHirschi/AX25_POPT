"""S2b (b): the port provider reads the rolled-up levels of DEV-DB (stat_rows 'hour'/'day') besides the minute
rows. stat_roll_up moves rows, so a time lives in exactly one level; hour resolution adds hour rows, day resolution
and the totals add hour and day rows, minute resolution only minutes. Invented ports and values only."""
import unittest
from datetime import datetime, timedelta
from unittest.mock import MagicMock

import cli  # noqa: F401  (import order: avoids circular imports)
from core.statistics.port_provider import PortStatProvider
from core.statistics.types import Query

from stat_fake import row

D0 = datetime(2026, 11, 2, 0, 0, 0)         # local midnight
FMT = '%Y-%m-%d %H:%M:%S'


def _level_row(t, frames, data, minutes):
    return {'time': t.strftime(FMT), 'port_id': 0, 'minutes': minutes, 'N_pack': frames, 'DATA_W_HEADER': data,
            'DATA': data // 2, 'n_I': frames, 'n_REJ': 0, 'max_N_pack': frames, 'max_DATA_W_HEADER': data}


class LevelDB:
    def __init__(self):
        self.levels = {
            # day 1 rolled up into one day row; day 2 hours 00..01 rolled into hour rows
            'day': [_level_row(D0, 100, 10000, 1440)],
            'hour': [_level_row(D0 + timedelta(days=1), 10, 1000, 60),
                     _level_row(D0 + timedelta(days=1, hours=1), 20, 2000, 60)],
        }
        self.calls = []

    def stat_rows(self, level, port_id=None, since=None, until=None, limit=100000):
        self.calls.append(level)
        return [r for r in self.levels[level]
                if since.strftime(FMT) <= r['time'] < until.strftime(FMT) and r['port_id'] == port_id]


class FakeMH:
    def __init__(self, db):
        self.port_statistic = MagicMock()
        self.port_statistic._db = db
        # day 2 from 02:00: still minute rows
        self.rows = [row((D0 + timedelta(days=1, hours=2, minutes=m)).strftime(FMT), 0, N_pack=1,
                         DATA_W_HEADER=50, DATA=25) for m in range(3)]

    def PortStat_get_data_by_port_range(self, port_id, since, to=None):
        return [r for r in self.rows if since <= datetime.strptime(r[1], FMT) < to]


def _prov(db):
    mh = FakeMH(db)
    return PortStatProvider(lambda: mh, lambda: {0: MagicMock(portname='DW')},
                            get_port_cfgs=lambda: {0: {'parm_baud': 1200}},
                            clock=lambda: (D0 + timedelta(days=3)).timestamp())


class TestRolledLevels(unittest.TestCase):

    def setUp(self):
        self.db = LevelDB()
        self.prov = _prov(self.db)

    def values(self, res, start, end, metric='frames'):
        res_set = self.prov.series(Query([metric], start.timestamp(), end.timestamp(), res))
        return res_set.series[0].values, res_set.coverage

    def test_day_resolution_adds_all_levels(self):
        vals, cover = self.values('day', D0, D0 + timedelta(days=2))
        self.assertEqual(vals, [100.0, 33.0])               # day row | 10 + 20 hour rows + 3 minutes
        self.assertEqual(cover[0], 1.0)

    def test_hour_resolution_uses_hour_rows_not_day_rows(self):
        vals, cover = self.values('hour', D0 + timedelta(days=1), D0 + timedelta(days=1, hours=3))
        self.assertEqual(vals, [10.0, 20.0, 3.0])
        self.assertEqual(cover[:2], [1.0, 1.0])
        self.assertNotIn('day', self.db.calls)
        vals, _ = self.values('hour', D0, D0 + timedelta(hours=2))
        self.assertEqual(vals, [None, None])                # a day row is not split into hours

    def test_minute_resolution_reads_no_levels(self):
        self.values('minute', D0 + timedelta(days=1, hours=2), D0 + timedelta(days=1, hours=2, minutes=5))
        self.assertEqual(self.db.calls, [])

    def test_totals_in_tables_and_kpis(self):
        tab = self.prov.table('ports', D0.timestamp(), (D0 + timedelta(days=2)).timestamp())
        self.assertEqual(tab.rows[0][1], 133)                # frames of all three levels, nothing twice

    def test_db_without_levels(self):
        prov = _prov(object())
        res = prov.series(Query(['frames'], (D0 + timedelta(days=1)).timestamp(),
                                (D0 + timedelta(days=2)).timestamp(), 'day'))
        self.assertEqual(res.series[0].values, [3.0])

    def test_level_read_error_keeps_the_rest(self):
        def broken(*_a, **_k):
            raise RuntimeError('db')
        self.db.stat_rows = broken
        vals, _ = self.values('day', D0 + timedelta(days=1), D0 + timedelta(days=2))
        self.assertEqual(vals, [3.0])


if __name__ == '__main__':
    unittest.main()
