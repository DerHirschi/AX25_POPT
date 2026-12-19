"""Characterisation tests (DEV-Statistik S1): PortStatistic in sql_db (SQLite, temporary data/ directory).

Pins table layout (readers use row positions), insert/select/delete and the missing index (F3 in
berichte/BERICHT_STATISTIK_ANALYSE.md, wanted behaviour as expectedFailure).
"""
import unittest
from datetime import datetime
from unittest.mock import patch

from sql_db import db_main
from sql_db.db_main import SQL_Database

from cfg_tmpdir import TmpDataDirMixin
from stat_fake import COL, PORTSTAT_COLUMNS


def _struct(time_str, port_id=0, **values):
    data = {'time': time_str, 'port_id': port_id}
    data.update(values)
    return data


class _DbCase(TmpDataDirMixin, unittest.TestCase):

    def setUp(self):
        super().setUp()
        quiet = patch.object(db_main, 'logger')         # "Table … not exists" is expected here
        quiet.start()
        self.addCleanup(quiet.stop)
        with patch.object(db_main, 'MYSQL', False):
            self.sql = SQL_Database(port_handler=None)
        self.assertIsNotNone(self.sql.db)
        self.sql.check_tables_exists('port_stat')

    def tearDown(self):
        if self.sql.db:
            self.sql.db.close()
            self.sql.db = None
        super().tearDown()

    def query(self, sql):
        return self.sql.db.execute_query(sql)


class TestTable(_DbCase):

    def test_table_created_with_column_layout(self):
        cols = tuple(r[1] for r in self.query("PRAGMA table_info(PortStatistic)"))
        self.assertEqual(cols, PORTSTAT_COLUMNS)

    def test_check_twice_keeps_data(self):
        self.sql.PortStat_insert_data(_struct('2026-12-19 10:05:00', N_pack=1))
        self.sql.check_tables_exists('port_stat')
        self.assertEqual(self.query("SELECT count(*) FROM PortStatistic")[0][0], 1)

    # --- F3: the index is never created ---------------------------------------------------------
    def _indices(self):
        return [r[0] for r in self.query(
            "SELECT name FROM sqlite_master WHERE type='index' AND tbl_name='PortStatistic'")]

    def test_F3_index_is_not_created(self):
        self.assertEqual(self._indices(), [])

    @unittest.expectedFailure
    def test_F3_wanted_index_port_time(self):
        self.assertIn('idx_portstat_port_time', self._indices())


class TestInsertSelect(_DbCase):

    def test_insert_maps_every_field_to_its_column(self):
        fields = [c for c in PORTSTAT_COLUMNS if c not in ('ID', 'time', 'port_id')]
        values = {name: 100 + i for i, name in enumerate(fields)}
        self.sql.PortStat_insert_data(_struct('2026-12-19 10:05:00', port_id=2, **values))
        (row,) = self.sql.PortStat_get_data_f_port(2)
        self.assertEqual(row[COL['time']], '2026-12-19 10:05:00')
        self.assertEqual(row[COL['port_id']], 2)
        for name, val in values.items():
            self.assertEqual(row[COL[name]], val, name)

    def test_missing_fields_default_to_zero(self):
        self.sql.PortStat_insert_data(_struct('2026-12-19 10:05:00', N_pack=3))
        (row,) = self.sql.PortStat_get_data_f_port(0)
        self.assertEqual(row[COL['N_pack']], 3)
        self.assertEqual(row[COL['DATA']], 0)

    def test_insert_without_time_is_ignored(self):
        self.assertIsNone(self.sql.PortStat_insert_data({'port_id': 0, 'N_pack': 1}))
        self.assertIsNone(self.sql.PortStat_insert_data({}))
        self.assertEqual(self.query("SELECT count(*) FROM PortStatistic")[0][0], 0)

    def test_duplicate_minutes_are_accepted(self):
        for _ in range(2):
            self.sql.PortStat_insert_data(_struct('2026-12-19 10:05:00', N_pack=1))
        self.assertEqual(len(self.sql.PortStat_get_data_f_port(0)), 2)

    def test_get_by_port_filters_port(self):
        self.sql.PortStat_insert_data(_struct('2026-12-19 10:05:00', port_id=0))
        self.sql.PortStat_insert_data(_struct('2026-12-19 10:05:00', port_id=1))
        self.assertEqual(len(self.sql.PortStat_get_data_f_port(1)), 1)
        self.assertEqual(self.sql.PortStat_get_data_f_port(7), [])
        self.assertEqual(self.sql.PortStat_get_data_f_port(None), [])

    def test_range_since_inclusive_to_exclusive_sorted(self):
        for t in ('2026-12-19 10:07:00', '2026-12-19 10:05:00', '2026-12-19 10:06:00', '2026-12-19 10:04:00'):
            self.sql.PortStat_insert_data(_struct(t))
        rows = self.sql.PortStat_get_data_f_port_range(
            0, datetime(2026, 12, 19, 10, 5), datetime(2026, 12, 19, 10, 7))
        self.assertEqual([r[COL['time']] for r in rows], ['2026-12-19 10:05:00', '2026-12-19 10:06:00'])

    def test_range_open_end_and_limit(self):
        for minute in range(5):
            self.sql.PortStat_insert_data(_struct(f'2026-12-19 10:0{minute}:00'))
        rows = self.sql.PortStat_get_data_f_port_range(0, datetime(2026, 12, 19, 10, 1))
        self.assertEqual(len(rows), 4)
        rows = self.sql.PortStat_get_data_f_port_range(0, datetime(2026, 12, 19, 10, 1), limit=2)
        self.assertEqual([r[COL['time']] for r in rows], ['2026-12-19 10:01:00', '2026-12-19 10:02:00'])

    def test_range_needs_port_and_since(self):
        self.assertEqual(self.sql.PortStat_get_data_f_port_range(None, datetime(2026, 12, 19)), [])
        self.assertEqual(self.sql.PortStat_get_data_f_port_range(0, None), [])

    def test_delete_removes_all_ports(self):
        self.sql.PortStat_insert_data(_struct('2026-12-19 10:05:00', port_id=0))
        self.sql.PortStat_insert_data(_struct('2026-12-19 10:05:00', port_id=1))
        self.sql.PortStat_delete_data()
        self.assertEqual(self.query("SELECT count(*) FROM PortStatistic")[0][0], 0)


if __name__ == '__main__':
    unittest.main()
