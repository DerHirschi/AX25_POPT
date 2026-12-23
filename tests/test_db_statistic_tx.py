"""
S2c TX sums (KOORDINATION>DB-20 decision B, STATISTIK>DB-4/-5): PortStatTx for the minutes (PortStatistic of
2.127.11 keeps its columns), tx columns in PortStatHour/PortStatDay (added to tables of older states), written with
PortStat_insert_data, rolled up minute -> hour -> day, deleted with the minutes, summed per port and range.
All values are invented.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import unittest
from datetime import datetime

from sql_db.db_statistic import STAT_LEVEL_COLS, STAT_TX_COLS, stat_tables
from db_fixtures import lock_is_free, make_memory_db
from test_db_statistic import count, minute

OLD_HOUR_DDL = stat_tables(False)['PortStatHour'].replace(",\n\t`tx_bytes` BIGINT NOT NULL DEFAULT 0", '') \
    .replace(",\n\t`tx_frames` BIGINT NOT NULL DEFAULT 0", '')


def cols(db, table):
    return [r[1] for r in db._run(f"PRAGMA table_info({table});")]


class TxCase(unittest.TestCase):

    def setUp(self):
        self.db = make_memory_db(with_data=False)
        self.db.check_tables_exists('port_stat')


class TestSchema(TxCase):

    def test_new_table_and_columns(self):
        self.assertEqual(cols(self.db, 'PortStatTx'), ['time', 'port_id'] + list(STAT_TX_COLS))
        self.assertEqual(tuple(cols(self.db, 'PortStatDay')), STAT_LEVEL_COLS)
        self.assertEqual(STAT_LEVEL_COLS[-2:], STAT_TX_COLS)

    def test_portstatistic_keeps_its_columns(self):
        for col in STAT_TX_COLS:
            self.assertNotIn(col, cols(self.db, 'PortStatistic'))

    def test_older_level_tables_get_the_columns(self):
        db = make_memory_db(with_data=False)
        for table in ('PortStatHour', 'PortStatDay'):
            db._run(OLD_HOUR_DDL.replace('PortStatHour', table), commit=True)
            db._run(f"INSERT INTO {table} (time, port_id, minutes, N_pack) VALUES ('2026-11-01 10:00:00', 1, 3, 7);",
                    commit=True)
        self.assertNotIn('tx_bytes', cols(db, 'PortStatHour'))
        with self.assertLogs('PoPT', 'INFO'):
            db.check_tables_exists('port_stat')
        for table in ('PortStatHour', 'PortStatDay'):
            self.assertEqual(tuple(cols(db, table)), STAT_LEVEL_COLS)
            self.assertEqual(db._run(f"SELECT N_pack, tx_bytes, tx_frames FROM {table};"), [(7, 0, 0)])
        self.assertEqual(db.stat_migrate_columns(), [])                 # second start: nothing to add

    def test_migrate_reports_what_it_added(self):
        db = make_memory_db(with_data=False)
        db._run(OLD_HOUR_DDL, commit=True)
        self.assertEqual(db.stat_migrate_columns(), ['PortStatHour.tx_bytes', 'PortStatHour.tx_frames'])

    def test_mysql_ddl(self):
        ddl = stat_tables(mysql=True)
        self.assertIn('PRIMARY KEY (port_id, time)', ddl['PortStatTx'])
        self.assertIn('`tx_frames` BIGINT NOT NULL DEFAULT 0', ddl['PortStatDay'])


class TestWrite(TxCase):

    def test_insert_data_writes_tx(self):
        self.db.PortStat_insert_data({'time': '2026-12-01 10:00:00', 'port_id': 1, 'N_pack': 3, 'tx_bytes': 500,
                                      'tx_frames': 4})
        self.assertEqual(count(self.db, 'PortStatistic'), 1)
        self.assertEqual(self.db._run("SELECT time, port_id, tx_bytes, tx_frames FROM PortStatTx;"),
                         [('2026-12-01 10:00:00', 1, 500, 4)])
        self.assertTrue(lock_is_free(self.db))

    def test_insert_data_without_tx_keys_as_before(self):
        self.db.PortStat_insert_data({'time': '2026-12-01 10:00:00', 'port_id': 1, 'N_pack': 3})
        self.assertEqual(count(self.db, 'PortStatistic'), 1)
        self.assertEqual(count(self.db, 'PortStatTx'), 0)

    def test_partial_minutes_add_up(self):
        self.db.stat_tx_add('2026-12-01 10:00:00', 1, 100, 1)
        self.db.stat_tx_add(datetime(2026, 12, 1, 10, 0), 1, 50, 2)
        self.db.stat_tx_add('2026-12-01 10:00:00', 1, 0, 0)            # nothing written
        self.assertEqual(self.db._run("SELECT tx_bytes, tx_frames FROM PortStatTx;"), [(150, 3)])

    def test_db_off(self):
        self.db.db = None
        self.assertFalse(self.db.stat_tx_add('2026-12-01 10:00:00', 1, 1, 1))
        self.assertEqual(self.db.stat_tx_sums('2026-12-01', '2027-01-01'), {})


class TestRollUpAndSums(TxCase):

    def fill(self):
        for t in ('2026-12-01 10:00:00', '2026-12-01 10:30:00', '2026-12-01 11:00:00'):
            minute(self.db, t)
            self.db.stat_tx_add(t, 1, 1000, 10)
        self.db.stat_tx_add('2026-12-01 10:05:00', 2, 7, 1)              # TX without a PortStatistic row
        self.db.stat_tx_add('2026-12-02 00:00:00', 1, 5, 1)              # outside the portion

    def test_sums_survive_minute_hour_day(self):
        self.fill()
        want = {1: {'tx_bytes': 3005, 'tx_frames': 31}, 2: {'tx_bytes': 7, 'tx_frames': 1}}
        self.assertEqual(self.db.stat_tx_sums('2026-12-01', '2027-01-01'), want)
        self.assertEqual(self.db.stat_roll_up('hour', '2026-12-01 00:00:00', '2026-12-02 00:00:00'), (2, 3))
        self.assertEqual(count(self.db, 'PortStatTx'), 1)
        hours = {(r['port_id'], r['time']): (r['minutes'], r['tx_bytes'], r['tx_frames'])
                 for r in self.db.stat_rows('hour')}
        self.assertEqual(hours, {(1, '2026-12-01 10:00:00'): (2, 2000, 20), (1, '2026-12-01 11:00:00'): (1, 1000, 10),
                                 (2, '2026-12-01 10:00:00'): (0, 7, 1)})
        self.assertEqual(self.db.stat_tx_sums('2026-12-01', '2027-01-01'), want)
        self.db.stat_roll_up('day', '2026-12-01 00:00:00', '2026-12-02 00:00:00')
        day = {r['port_id']: (r['tx_bytes'], r['tx_frames']) for r in self.db.stat_rows('day')}
        self.assertEqual(day, {1: (3000, 30), 2: (7, 1)})
        self.assertEqual(self.db.stat_tx_sums('2026-12-01', '2027-01-01'), want)
        self.assertEqual(self.db.stat_tx_sums('2026-12-02', '2027-01-01'), {1: {'tx_bytes': 5, 'tx_frames': 1}})

    def test_roll_up_adds_to_existing_hours(self):
        self.fill()
        self.db.stat_roll_up('hour', '2026-12-01 00:00:00', '2026-12-02 00:00:00')
        self.db.stat_tx_add('2026-12-01 10:45:00', 1, 1, 1)               # late minute of an hour already rolled
        self.db.stat_roll_up('hour', '2026-12-01 00:00:00', '2026-12-02 00:00:00')
        row = [r for r in self.db.stat_rows('hour', port_id=1) if r['time'] == '2026-12-01 10:00:00'][0]
        self.assertEqual((row['minutes'], row['tx_bytes'], row['tx_frames']), (2, 2001, 21))

    def test_tx_rolled_up_alone(self):
        self.db.stat_tx_add('2026-12-01 10:05:00', 1, 9, 1)
        self.assertEqual(self.db.stat_oldest('minute'), '2026-12-01 10:05:00')
        self.assertEqual(self.db.stat_roll_up('hour', '2026-12-01 00:00:00', '2026-12-02 00:00:00'), (0, 0))
        self.assertEqual(count(self.db, 'PortStatTx'), 0)
        self.assertEqual(self.db.stat_tx_sums('2026-12-01', '2026-12-02'), {1: {'tx_bytes': 9, 'tx_frames': 1}})

    def test_delete_older_minutes_takes_tx(self):
        self.fill()
        self.assertEqual(self.db.stat_delete_older('minute', '2026-12-01 11:00:00'), 2)
        self.assertEqual(count(self.db, 'PortStatTx'), 2)
        self.db.stat_delete_older('hour', '2027-01-01')                   # other levels leave PortStatTx alone
        self.assertEqual(count(self.db, 'PortStatTx'), 2)


if __name__ == '__main__':
    unittest.main()
