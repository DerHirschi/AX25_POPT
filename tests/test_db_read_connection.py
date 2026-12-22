"""
Long reads on a read-only second connection (U3, KOORDINATION>DB-23).

A statistics window or the monthly report read a month of PortStatistic minute rows (up to 1 s on a 30-day DB)
under the one DB lock; the tasker's minute flush (PortStat_insert_data) waited that long at second :00. On SQLite
DBBase._read now runs such reads on a connection of their own (mode=ro, WAL), without the writers' lock.
All values are invented.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import os
import shutil
import sqlite3
import tempfile
import threading
import time
import unittest
from datetime import datetime, timedelta
from unittest import mock

from sql_db.sql_Error import SQLConnectionError, SQLSyntaxError
from sql_db.sql_str import SQLITE_CONN_HIST_TABLES, SQLITE_PORT_STATISTIK_TAB
from sql_db.sqlite import SQL_DB
from db_fixtures import _bare_database, make_memory_db

T0 = datetime(2026, 11, 3, 10, 0)


def make_file_db(path):
    """ SQL_Database on a WAL file DB with the statistics and history tables (as PoPT opens it) """
    backend = SQL_DB.__new__(SQL_DB)
    backend.database_name = os.path.basename(path)
    backend.path = path
    backend.conn = sqlite3.connect(path, check_same_thread=False, timeout=10.0)
    backend.conn.execute("PRAGMA journal_mode=WAL;")
    for ddl in list(SQLITE_PORT_STATISTIK_TAB.values()) + list(SQLITE_CONN_HIST_TABLES.values()):
        backend.conn.execute(ddl)
    backend.conn.commit()
    db = _bare_database(backend)
    db.check_tables_exists('port_stat')
    db.check_tables_exists('bbs')               # close_db cleans the forward queue
    return db


def stat_row(t, port_id=1, n=5):
    return {'time': t.strftime('%Y-%m-%d %H:%M:%S'), 'port_id': port_id, 'N_pack': n, 'I': n, 'DATA': n}


class FileCase(unittest.TestCase):

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix='popt_rd_')
        self.db = make_file_db(os.path.join(self.dir, 'popt_db'))
        for m in range(3):
            self.db.PortStat_insert_data(stat_row(T0 + timedelta(minutes=m)))

    def tearDown(self):
        self.db._close_reader()
        if self.db.db is not None:
            self.db.db.close()
        shutil.rmtree(self.dir, ignore_errors=True)

    def range_rows(self):
        return self.db.PortStat_get_data_f_port_range(1, T0, T0 + timedelta(hours=1))


class TestReadConnection(FileCase):

    def test_range_read_uses_the_read_connection(self):
        self.assertEqual(len(self.range_rows()), 3)
        self.assertIsNotNone(self.db._reader)
        self.assertIsNot(self.db._reader.conn, self.db.db.conn)

    def test_read_connection_is_read_only(self):
        self.range_rows()
        with self.assertRaises(SQLSyntaxError):
            self.db._reader.execute_query_bin("DELETE FROM PortStatistic;", ())
        self.assertEqual(len(self.range_rows()), 3)

    def test_a_long_read_does_not_hold_the_writers_lock(self):
        """ the reader is stopped inside its statement; the tasker's minute flush must still get through """
        self.range_rows()
        inside, release = threading.Event(), threading.Event()
        orig = self.db._reader.execute_query_bin

        def slow(query, data):
            inside.set()
            release.wait(5)
            return orig(query, data)
        self.db._reader.execute_query_bin = slow
        reader = threading.Thread(target=self.range_rows, daemon=True)
        reader.start()
        self.assertTrue(inside.wait(2))
        writer = threading.Thread(target=self.db.PortStat_insert_data, args=(stat_row(T0 + timedelta(minutes=9)),),
                                  daemon=True)
        t = time.monotonic()
        writer.start()
        writer.join(2)
        waited = time.monotonic() - t
        release.set()
        reader.join(5)
        self.assertFalse(writer.is_alive(), 'the minute flush waited for the statistics read')
        self.assertLess(waited, 1.0)
        self.assertEqual(len(self.range_rows()), 4)

    def test_reads_see_committed_writes(self):
        self.range_rows()
        self.db.PortStat_insert_data(stat_row(T0 + timedelta(minutes=5)))
        self.assertEqual(len(self.range_rows()), 4)

    def test_read_inside_an_own_transaction_sees_its_writes(self):
        with self.db.transaction():
            self.db.PortStat_insert_data(stat_row(T0 + timedelta(minutes=7)))
            self.assertEqual(len(self.range_rows()), 4)

    def test_read_from_another_thread_during_a_transaction_does_not_wait(self):
        self.range_rows()
        got = []
        with self.db.transaction():
            self.db.PortStat_insert_data(stat_row(T0 + timedelta(minutes=7)))
            worker = threading.Thread(target=lambda: got.append(len(self.range_rows())), daemon=True)
            worker.start()
            worker.join(2)
            self.assertEqual(got, [3])          # committed state, without waiting for the transaction
        self.assertEqual(len(self.range_rows()), 4)

    def test_close_db_closes_the_read_connection(self):
        self.range_rows()
        reader = self.db._reader
        with self.assertLogs('PoPT', 'INFO'):
            self.db.close_db()
        self.assertIsNone(self.db._reader)
        self.assertIsNone(reader.conn)
        self.assertIsNone(self.range_rows() or None)

    def test_reader_that_cannot_be_opened_falls_back_once(self):
        with mock.patch.object(SQL_DB, 'reader', side_effect=SQLConnectionError('no')) as opener:
            with self.assertLogs('PoPT', 'WARNING') as logs:
                self.assertEqual(len(self.range_rows()), 3)
            self.assertEqual(len(self.range_rows()), 3)
        self.assertEqual(opener.call_count, 1)
        self.assertIn('no read connection', logs.output[0])

    def test_lost_read_connection_reads_on_the_main_one(self):
        self.range_rows()
        self.db._reader.execute_query_bin = mock.Mock(side_effect=SQLConnectionError('gone'))
        got = []
        with self.assertLogs('PoPT', 'WARNING'):
            worker = threading.Thread(target=lambda: got.append(len(self.range_rows())), daemon=True)
            worker.start()
            worker.join(5)
        self.assertFalse(worker.is_alive(), 'deadlock on the lost read connection')
        self.assertEqual(got, [3])
        self.assertIsNone(self.db._reader)
        self.assertEqual(len(self.range_rows()), 3)          # a new read connection

    def test_switch_off(self):
        self.db.read_connection = False
        self.assertEqual(len(self.range_rows()), 3)
        self.assertIsNone(self.db._reader)

    def test_statistics_and_history_reads_use_it(self):
        calls = []
        orig = self.db._read

        def spy(query, data=()):
            calls.append(query.split()[0:4])
            return orig(query, data)
        self.db._read = spy
        self.db.stat_rows('hour')
        self.db.stat_tx_sums(T0, T0 + timedelta(days=1))
        self.db.conn_hist_page()
        self.db.conn_hist_route_stats(T0, T0 + timedelta(days=1))
        self.db.PortStat_get_data_f_port(1)
        self.assertEqual(len(calls), 1 + 3 + 1 + 1 + 1)


class TestWithoutFile(unittest.TestCase):

    def test_memory_db_reads_on_the_main_connection(self):
        db = make_memory_db(with_data=False)
        db.check_tables_exists('port_stat')
        db.PortStat_insert_data(stat_row(T0))
        self.assertEqual(len(db.PortStat_get_data_f_port_range(1, T0)), 1)
        self.assertIsNone(db._reader)

    def test_mysql_reads_on_the_main_connection(self):
        db = make_memory_db(with_data=False)
        db.MYSQL = True
        self.assertIsNone(db._get_reader())

    def test_db_off(self):
        db = make_memory_db(with_data=False)
        db.db = None
        self.assertIsNone(db._read("SELECT 1;"))


if __name__ == '__main__':
    unittest.main()
