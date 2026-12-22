"""S2b (a): core/statistics/compaction.compact() against the real SQLite statistics tables of DEV-DB (memory DB):
minutes older than minute_keep_days become hour rows, hours older than hour_keep_days day rows, one day per
roll-up call, nothing deleted after an error, stop between days, sums unchanged, port provider totals unchanged.
Invented values only."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import unittest
from datetime import datetime, timedelta
from unittest import mock

from core.statistics import compaction
from core.statistics.compaction import compact, compaction_cfg
from db_fixtures import make_memory_db

NOW = datetime(2026, 12, 22, 3, 0, 0)       # night job time


def minute(db, t, port_id=1, n_pack=2, dwh=120):
    db._run("INSERT INTO PortStatistic (time, port_id, N_pack, I, n_I, DATA, DATA_W_HEADER) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s);",
            (t.strftime('%Y-%m-%d %H:%M:%S'), port_id, n_pack, 100, n_pack, 80, dwh), commit=True)


def count(db, table):
    return db._run(f"SELECT COUNT(*) FROM {table};")[0][0]


def total(db, table, col='N_pack'):
    return db._run(f"SELECT COALESCE(SUM({col}), 0) FROM {table};")[0][0]


class TestCfg(unittest.TestCase):
    def test_values(self):
        self.assertEqual(compaction_cfg(None), {'minute_keep_days': 30, 'hour_keep_days': 400})
        self.assertEqual(compaction_cfg({'minute_keep_days': 0, 'hour_keep_days': 1})['minute_keep_days'], 0)
        self.assertEqual(compaction_cfg({'hour_keep_days': 1})['hour_keep_days'], 2)         # clamped like DEV-Config
        self.assertEqual(compaction_cfg({'hour_keep_days': 99999})['hour_keep_days'], 3650)
        self.assertEqual(compaction_cfg({'minute_keep_days': 'x'})['minute_keep_days'], 30)

    def test_no_db_support(self):
        self.assertFalse(compact(None)['chunks'])
        self.assertFalse(compact(object())['chunks'])


class TestCompact(unittest.TestCase):
    def setUp(self):
        self.db = make_memory_db(with_data=False)
        self.db.check_tables_exists('port_stat')
        # 40 .. 28 days back: 3 minutes per hour at 10:00 and 11:00 on every day, port 1 and 2
        for back in range(28, 41):
            day = datetime(NOW.year, NOW.month, NOW.day) - timedelta(days=back)
            for hour in (10, 11):
                for m in range(3):
                    for port in (1, 2):
                        minute(self.db, day.replace(hour=hour, minute=m), port_id=port)

    def test_minutes_older_than_30_days_become_hours(self):
        before = total(self.db, 'PortStatistic')
        res = compact(self.db, {'minute_keep_days': 30, 'hour_keep_days': 0}, now=NOW)
        cutoff = (datetime(NOW.year, NOW.month, NOW.day) - timedelta(days=30)).strftime('%Y-%m-%d %H:%M:%S')
        old_left = self.db._run("SELECT COUNT(*) FROM PortStatistic WHERE time < %s;", (cutoff,))[0][0]
        self.assertEqual(old_left, 0)
        self.assertEqual(res['chunks'], 10 * 24 - 10)                       # hours from 10:00 of day 40 to cutoff
        self.assertEqual(res['minutes'], 10 * 2 * 3 * 2)
        self.assertEqual(count(self.db, 'PortStatHour'), 10 * 2 * 2)        # hour x port
        self.assertEqual(total(self.db, 'PortStatistic') + total(self.db, 'PortStatHour'), before)
        self.assertEqual(count(self.db, 'PortStatistic'), 3 * 2 * 3 * 2)    # 30, 29 and 28 days back stay

    def test_hours_to_days_and_twice_changes_nothing(self):
        compact(self.db, {'minute_keep_days': 30, 'hour_keep_days': 0}, now=NOW)
        res = compact(self.db, {'minute_keep_days': 30, 'hour_keep_days': 35}, now=NOW)
        self.assertEqual(res['minutes'], 0)
        self.assertEqual(count(self.db, 'PortStatDay'), 5 * 2)              # 40..36 days back, 2 ports
        again = compact(self.db, {'minute_keep_days': 30, 'hour_keep_days': 35}, now=NOW)
        self.assertEqual((again['minutes'], again['hours'], again['chunks']), (0, 0, 0))

    def test_zero_means_never(self):
        res = compact(self.db, {'minute_keep_days': 0, 'hour_keep_days': 0}, now=NOW)
        self.assertEqual(res['chunks'], 0)
        self.assertEqual(count(self.db, 'PortStatHour'), 0)

    def test_stop_between_days(self):
        calls = []

        def stop():
            calls.append(1)
            return len(calls) > 3
        res = compact(self.db, {'minute_keep_days': 30, 'hour_keep_days': 0}, now=NOW, should_stop=stop)
        self.assertTrue(res['stopped'])
        self.assertEqual(res['chunks'], 3)
        self.assertEqual(res['left_deleted'], 0)                            # left overs only after a full run

    def test_error_deletes_nothing_more(self):
        real = self.db.stat_roll_up
        calls = []

        def flaky(level, since, until):
            calls.append(since)
            if len(calls) == 2:
                raise RuntimeError('database locked')
            return real(level, since, until)
        minute(self.db, datetime(2026, 11, 12, 10, 5), port_id=99)          # port id outside: a left over
        with mock.patch.object(self.db, 'stat_roll_up', flaky), mock.patch.object(self.db, 'stat_delete_older') as rm:
            with self.assertRaises(RuntimeError):
                compact(self.db, {'minute_keep_days': 30, 'hour_keep_days': 0}, now=NOW)
        rm.assert_not_called()
        self.assertEqual(count(self.db, 'PortStatHour'), 1 * 2)             # only the first hour moved

    def test_reads_its_cfg_when_none(self):
        cfg = mock.MagicMock()
        cfg.get_CFG_by_key.return_value = {'minute_keep_days': 0, 'hour_keep_days': 0}
        with mock.patch('cfg.popt_config.POPT_CFG', cfg):
            self.assertEqual(compact(self.db, None, now=NOW)['chunks'], 0)
        cfg.get_CFG_by_key.assert_called_with(compaction.CFG_KEY)

    def test_provider_totals_unchanged(self):
        # S2b (b): the port provider adds all levels, so a compaction changes no total
        from core.statistics.port_provider import PortStatProvider
        db = self.db
        mh = mock.MagicMock()
        mh.port_statistic._db = db

        def minutes(port_id, since, to=None):
            return db._run("SELECT * FROM PortStatistic WHERE port_id = %s AND time >= %s AND time < %s;",
                           (port_id, since.strftime('%Y-%m-%d %H:%M:%S'), to.strftime('%Y-%m-%d %H:%M:%S')))
        mh.PortStat_get_data_by_port_range.side_effect = minutes
        prov = PortStatProvider(lambda: mh, lambda: {1: mock.MagicMock(portname='DW')},
                                get_port_cfgs=lambda: {1: {'parm_baud': 1200}}, clock=NOW.timestamp)
        start, end = (NOW - timedelta(days=45)).timestamp(), NOW.timestamp()
        before = prov.table('ports', start, end).rows[0][1]
        compact(db, {'minute_keep_days': 30, 'hour_keep_days': 35}, now=NOW)
        self.assertGreater(count(db, 'PortStatDay'), 0)
        self.assertEqual(prov.table('ports', start, end).rows[0][1], before)


if __name__ == '__main__':
    unittest.main()
