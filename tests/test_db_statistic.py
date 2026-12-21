"""
Statistics tables for the compaction S2b (sql_db/db_statistic.py): tables created with 'port_stat', roll-up
minute -> hour -> day in one transaction (sums kept, rows added to existing ones, partial minutes counted once),
duplicates, deletes, markers, run time, stations per day, MySQL statements. All values are invented.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import unittest
from datetime import datetime
from unittest import mock

from sql_db.db_statistic import STAT_LEVEL_COLS, STAT_SUM_COLS, stat_tables
from db_fixtures import lock_is_free, make_memory_db, make_mysql_db


def minute(db, time, port_id=1, n_pack=2, i_bytes=100, data=80, dwh=120):
    db._run("INSERT INTO PortStatistic (time, port_id, N_pack, I, n_I, DATA, DATA_W_HEADER) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s);", (time, port_id, n_pack, i_bytes, n_pack, data, dwh), commit=True)


def count(db, table):
    return db._run(f"SELECT COUNT(*) FROM {table};")[0][0]


class StatDBCase(unittest.TestCase):

    def setUp(self):
        self.db = make_memory_db(with_data=False)
        self.db.check_tables_exists('port_stat')


class TestTables(StatDBCase):

    def test_created_with_port_stat(self):
        tables = self.db._run("SELECT name FROM sqlite_master WHERE type = 'table';")
        names = {r[0] for r in tables}
        for t in ('PortStatHour', 'PortStatDay', 'StatUptime', 'StatStationDay', 'popt_schema'):
            self.assertIn(t, names)
        cols = [r[1] for r in self.db._run("PRAGMA table_info(PortStatHour);")]
        self.assertEqual(tuple(cols), STAT_LEVEL_COLS)

    def test_other_group_creates_only_schema_table(self):
        db = make_memory_db(with_data=False)
        db.check_tables_exists('aprs')
        names = {r[0] for r in db._run("SELECT name FROM sqlite_master WHERE type = 'table';")}
        self.assertIn('popt_schema', names)
        self.assertNotIn('PortStatHour', names)

    def test_second_check_changes_nothing(self):
        self.db.schema_marker_set('x', '1')
        self.db.check_tables_exists('port_stat')
        self.assertEqual(self.db.schema_marker_get('x'), '1')

    def test_mysql_ddl(self):
        ddl = stat_tables(mysql=True)
        self.assertIn('AUTO_INCREMENT', ddl['StatUptime'])
        self.assertIn('PRIMARY KEY (ID)', ddl['StatUptime'])
        self.assertIn('PRIMARY KEY (port_id, time)', ddl['PortStatHour'])
        self.assertIn('`call`', ddl['StatStationDay'])          # CALL is reserved in MySQL
        for text in ddl.values():
            self.assertNotIn('AUTOINCREMENT', text)


class TestMarkers(StatDBCase):

    def test_set_get_update(self):
        self.assertIsNone(self.db.schema_marker_get('stat_migration'))
        self.assertEqual(self.db.schema_marker_get('stat_migration', '0'), '0')
        self.assertTrue(self.db.schema_marker_set('stat_migration', 1, now=datetime(2026, 12, 20, 23, 0)))
        self.assertTrue(self.db.schema_marker_set('stat_migration', 2))
        self.assertEqual(self.db.schema_marker_get('stat_migration'), '2')
        self.assertEqual(count(self.db, 'popt_schema'), 1)

    def test_db_off(self):
        self.db.db = None
        self.assertFalse(self.db.schema_marker_set('a', 1))
        self.assertEqual(self.db.schema_marker_get('a', 'd'), 'd')


class TestRollUp(StatDBCase):

    def test_minutes_to_hours_keeps_sums(self):
        minute(self.db, '2026-12-01 10:00:00')
        minute(self.db, '2026-12-01 10:59:00', n_pack=5, dwh=300)
        minute(self.db, '2026-12-01 11:00:00')
        minute(self.db, '2026-12-01 10:30:00', port_id=2)
        minute(self.db, '2026-12-02 00:00:00')                              # outside the portion
        self.assertEqual(self.db.stat_roll_up('hour', '2026-12-01 00:00:00', datetime(2026, 12, 2)), (3, 4))
        self.assertEqual(count(self.db, 'PortStatistic'), 1)
        rows = self.db.stat_rows('hour', port_id=1)
        self.assertEqual([r['time'] for r in rows], ['2026-12-01 10:00:00', '2026-12-01 11:00:00'])
        first = rows[0]
        self.assertEqual((first['minutes'], first['N_pack'], first['I'], first['n_I'], first['DATA']),
                         (2, 7, 200, 7, 160))
        self.assertEqual((first['max_N_pack'], first['max_DATA_W_HEADER']), (5, 300))
        self.assertEqual(self.db.stat_rows('hour', port_id=2)[0]['minutes'], 1)

    def test_partial_rows_of_one_minute_count_once(self):
        minute(self.db, '2026-12-01 10:00:00', n_pack=1)
        minute(self.db, '2026-12-01 10:00:00', n_pack=2)
        self.db.stat_roll_up('hour', '2026-12-01 00:00:00', '2026-12-02 00:00:00')
        row = self.db.stat_rows('hour')[0]
        self.assertEqual((row['minutes'], row['N_pack']), (1, 3))

    def test_adds_to_existing_hour(self):
        minute(self.db, '2026-12-01 10:00:00', n_pack=2)
        self.db.stat_roll_up('hour', '2026-12-01 10:00:00', '2026-12-01 11:00:00')
        minute(self.db, '2026-12-01 10:05:00', n_pack=4)                    # written late (e.g. older PoPT)
        self.db.stat_roll_up('hour', '2026-12-01 10:00:00', '2026-12-01 11:00:00')
        row = self.db.stat_rows('hour')[0]
        self.assertEqual((row['minutes'], row['N_pack'], row['max_N_pack']), (2, 6, 4))
        self.assertEqual(count(self.db, 'PortStatHour'), 1)

    def test_hours_to_days(self):
        for h, n in ((0, 3), (5, 9), (23, 1)):
            minute(self.db, f'2026-12-01 {h:02d}:10:00', n_pack=n)
            minute(self.db, f'2026-12-01 {h:02d}:20:00', n_pack=1)
        self.db.stat_roll_up('hour', '2026-12-01', '2026-12-02')
        self.assertEqual(self.db.stat_roll_up('day', '2026-12-01 00:00:00', '2026-12-02 00:00:00'), (1, 3))
        self.assertEqual(count(self.db, 'PortStatHour'), 0)
        day = self.db.stat_rows('day')[0]
        self.assertEqual((day['time'], day['minutes'], day['N_pack'], day['max_N_pack']),
                         ('2026-12-01 00:00:00', 6, 16, 9))

    def test_range_uses_port_time_key(self):
        from sql_db.db_statistic import _ports_and_range
        cond, data = _ports_and_range('2026-12-01', '2026-12-02')
        plan = self.db._run(f"EXPLAIN QUERY PLAN SELECT COUNT(*) FROM PortStatistic WHERE {cond};", data)
        text = ' '.join(str(r[-1]) for r in plan)
        self.assertIn('idx_portstat_port_time', text)
        self.assertNotIn('SCAN PortStatistic', text.replace('USING COVERING INDEX', ''))

    def test_port_outside_range_stays(self):
        from cfg.constant import MAX_PORTS
        minute(self.db, '2026-12-01 10:00:00', port_id=MAX_PORTS)
        self.assertEqual(self.db.stat_roll_up('hour', '2026-12-01', '2026-12-02'), (0, 0))
        self.assertEqual(self.db.stat_delete_older('minute', '2026-12-02'), 1)

    def test_empty_portion(self):
        self.assertEqual(self.db.stat_roll_up('hour', '2026-12-01', '2026-12-02'), (0, 0))

    def test_all_or_nothing(self):
        minute(self.db, '2026-12-01 10:00:00')
        real_run = self.db._run

        def failing_delete(query, data=None, commit=False):
            if query.startswith('DELETE'):
                raise RuntimeError('disk gone')
            return real_run(query, data, commit)

        with mock.patch.object(self.db, '_run', side_effect=failing_delete):
            with self.assertRaises(RuntimeError):
                self.db.stat_roll_up('hour', '2026-12-01', '2026-12-02')
        self.assertEqual(count(self.db, 'PortStatHour'), 0)
        self.assertEqual(count(self.db, 'PortStatistic'), 1)
        self.assertTrue(lock_is_free(self.db))

    def test_db_off(self):
        self.db.db = None
        self.assertEqual(self.db.stat_roll_up('hour', '2026-12-01', '2026-12-02'), (0, 0))
        self.assertEqual(self.db.stat_rows('hour'), [])

    def test_unknown_level(self):
        with self.assertRaises(KeyError):
            self.db.stat_roll_up('week', '2026-12-01', '2026-12-02')
        with self.assertRaises(ValueError):
            self.db.stat_rows('minute')


class TestMaintenance(StatDBCase):

    def test_duplicates_keep_most_complete(self):
        minute(self.db, '2026-12-01 10:00:00', n_pack=1)                    # ID 1, part of the minute
        minute(self.db, '2026-12-01 10:00:00', n_pack=3)                    # ID 2, complete
        minute(self.db, '2026-12-01 10:01:00', n_pack=2)                    # ID 3 \ equal twins:
        minute(self.db, '2026-12-01 10:01:00', n_pack=2)                    # ID 4 / keep the higher ID
        minute(self.db, '2026-12-01 10:01:00', n_pack=2, port_id=2)         # other port: no twin
        minute(self.db, '2026-12-03 10:00:00')                              # outside
        minute(self.db, '2026-12-03 10:00:00')
        self.assertEqual(self.db.stat_duplicate_minutes('2026-12-01', '2026-12-02'), [1, 3])
        self.assertEqual(self.db.stat_drop_duplicate_minutes('2026-12-01', '2026-12-02'), 2)
        self.assertEqual(count(self.db, 'PortStatistic'), 5)
        self.assertEqual(self.db.stat_drop_duplicate_minutes('2026-12-01', '2026-12-02'), 0)

    def test_many_duplicates_in_batches(self):
        for m in range(60):
            minute(self.db, f'2026-12-01 10:{m:02d}:00')
            minute(self.db, f'2026-12-01 10:{m:02d}:00')
        with mock.patch('sql_db.db_statistic.STAT_DELETE_BATCH', 7):
            self.assertEqual(self.db.stat_drop_duplicate_minutes('2026-12-01', '2026-12-02'), 60)
        self.assertEqual(count(self.db, 'PortStatistic'), 60)

    def test_delete_older_and_oldest(self):
        self.assertIsNone(self.db.stat_oldest('minute'))
        minute(self.db, '2026-11-01 10:00:00', port_id=3)
        minute(self.db, '2026-12-01 10:00:00', port_id=0)
        self.assertEqual(self.db.stat_oldest('minute'), '2026-11-01 10:00:00')
        self.db.stat_roll_up('hour', '2026-11-01', '2026-11-02')
        self.assertEqual(self.db.stat_oldest('hour'), '2026-11-01 10:00:00')
        self.assertEqual(self.db.stat_delete_older('minute', '2026-12-31'), 1)
        self.assertEqual(self.db.stat_delete_older('hour', '2026-11-01 10:00:00'), 0)
        self.assertEqual(self.db.stat_delete_older('hour', '2026-11-02'), 1)
        self.assertIsNone(self.db.stat_oldest('hour'))

    def test_rows_range_and_limit(self):
        for d in range(1, 6):
            minute(self.db, f'2026-12-0{d} 10:00:00')
        self.db.stat_roll_up('hour', '2026-12-01', '2026-12-06')
        self.assertEqual(len(self.db.stat_rows('hour', since='2026-12-02', until='2026-12-04')), 2)
        self.assertEqual(len(self.db.stat_rows('hour', limit=3)), 3)
        self.assertEqual(self.db.stat_rows('hour', port_id=9), [])


class TestUptime(StatDBCase):

    def test_runs(self):
        a = self.db.stat_uptime_start(now=datetime(2026, 12, 1, 8, 0))
        self.assertTrue(self.db.stat_uptime_seen(a, now=datetime(2026, 12, 1, 9, 30)))
        b = self.db.stat_uptime_start(now='2026-12-02 07:00:00')
        self.assertNotEqual(a, b)
        self.assertEqual(self.db.stat_uptime_list(), [('2026-12-01 08:00:00', '2026-12-01 09:30:00'),
                                                       ('2026-12-02 07:00:00', '2026-12-02 07:00:00')])
        self.assertEqual(self.db.stat_uptime_list(since='2026-12-01 09:00:00', until='2026-12-02 00:00:00'),
                         [('2026-12-01 08:00:00', '2026-12-01 09:30:00')])
        self.assertTrue(self.db.stat_uptime_delete_older('2026-12-02'))
        self.assertEqual(len(self.db.stat_uptime_list()), 1)

    def test_db_off(self):
        self.db.db = None
        self.assertIsNone(self.db.stat_uptime_start())
        self.assertFalse(self.db.stat_uptime_seen(1))
        self.assertEqual(self.db.stat_uptime_list(), [])


class TestStations(StatDBCase):

    def test_add_and_list(self):
        self.db.stat_station_day_add([('2026-12-01', 1, 'MD1ABC', 3, 300, '2026-12-01 10:00:00',
                                       '2026-12-01 11:00:00'),
                                      ('2026-12-01', 1, 'MD2XYZ', 9, 50, '2026-12-01 09:00:00',
                                       '2026-12-01 09:05:00')])
        self.assertEqual(self.db.stat_station_day_add([('2026-12-01', 1, 'MD1ABC', 2, 20, '2026-12-01 08:00:00',
                                                        '2026-12-01 10:30:00')]), 1)
        rows = self.db.stat_station_day_list('2026-12-01', '2026-12-01')
        self.assertEqual(rows, [('2026-12-01', 1, 'MD2XYZ', 9, 50, '2026-12-01 09:00:00', '2026-12-01 09:05:00'),
                                ('2026-12-01', 1, 'MD1ABC', 5, 320, '2026-12-01 08:00:00', '2026-12-01 11:00:00')])
        self.assertEqual(self.db.stat_station_day_list('2026-12-01', '2026-12-01', port_id=2), [])
        self.assertTrue(self.db.stat_station_day_delete_older('2026-12-02'))
        self.assertEqual(self.db.stat_station_day_list('2026-01-01', '2026-12-31'), [])
        self.assertEqual(self.db.stat_station_day_add([]), 0)

    def test_injection_is_data(self):
        call = "X' OR '1'='1"
        self.db.stat_station_day_add([('2026-12-01', 1, call, 1, 1, '2026-12-01 10:00:00', '2026-12-01 10:00:00')])
        self.assertEqual(self.db.stat_station_day_list('2026-12-01', '2026-12-01')[0][2], call)


class TestMySql(unittest.TestCase):

    def setUp(self):
        self.db, self.fake = make_mysql_db(self, result=[(2,)])

    def test_roll_up_statement(self):
        self.assertEqual(self.db.stat_roll_up('hour', '2026-12-01', '2026-12-02'), (2, 2))
        insert = [q for q, _ in self.fake.queries if q.startswith('INSERT')][0]
        self.assertIn("CONCAT(LEFT(time, 13), ':00:00')", insert)
        self.assertIn('ON DUPLICATE KEY UPDATE', insert)
        self.assertIn('`N_pack` = `N_pack` + VALUES(`N_pack`)', insert)
        self.assertIn('GREATEST(`max_N_pack`, VALUES(`max_N_pack`))', insert)
        self.assertNotIn('excluded', insert)
        self.assertEqual(self.fake.commits, 1)                              # one transaction

    def test_upserts(self):
        self.db.schema_marker_set('a', 1)
        self.db.stat_station_day_add([('2026-12-01', 1, 'MD1ABC', 1, 1, '2026-12-01 10:00:00',
                                       '2026-12-01 10:00:00')])
        texts = ' '.join(q for q, _ in self.fake.queries)
        self.assertEqual(texts.count('ON DUPLICATE KEY UPDATE'), 2)
        self.assertIn('LEAST(first, VALUES(first))', texts)
        self.assertNotIn('ON CONFLICT', texts)

    def test_all_sums_in_statement(self):
        self.db.stat_roll_up('day', '2026-12-01', '2026-12-02')
        insert = [q for q, _ in self.fake.queries if q.startswith('INSERT')][0]
        for col in STAT_SUM_COLS:
            self.assertIn(f'SUM(`{col}`)', insert)
        self.assertIn('SUM(minutes)', insert)


if __name__ == '__main__':
    unittest.main()
