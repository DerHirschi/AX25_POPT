"""Building missing indexes in the background (sql_db/db_index_build.py, SOLL S2). Invented data only."""
import os
import shutil
import sqlite3
import tempfile
import threading
import unittest
from unittest import mock

from db_fixtures import _bare_database, lock_is_free, make_memory_db
from sql_db import db_index_build
from sql_db.sql_str import SQLITE_APRS_TABLES
from sql_db.sqlite import SQL_DB

N_ROWS = 20000


def fill_wx(conn, n=N_ROWS):
    conn.executemany("INSERT INTO APRSwx (from_call, to_call, path, port_id, raw_timestamp, rx_time) "
                     "VALUES (?,?,?,?,?,?)",
                     ((f'MD{i % 300}WX', 'APRS', '', '1', '', f'2026-12-{1 + i % 19:02d} 12:{i % 60:02d}:00')
                      for i in range(n)))
    conn.commit()


def index_names(conn):
    return sorted(r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='index' "
                                             "AND tbl_name='APRSwx' AND sql IS NOT NULL"))


class TestOwnConnection(unittest.TestCase):
    """ SQLite file: built on a second connection; reads go on, writes wait. """

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        path = os.path.join(self.dir, 'popt.db')
        backend = SQL_DB.__new__(SQL_DB)
        backend.database_name = path
        backend.conn = sqlite3.connect(path, check_same_thread=False, timeout=10.0)
        backend.conn.execute("PRAGMA journal_mode=WAL;")
        for create in SQLITE_APRS_TABLES.values():
            backend.conn.execute(create)
        fill_wx(backend.conn)
        self.db = _bare_database(backend)
        self.db.background_indexes = True
        self.small = mock.patch.object(db_index_build, 'SMALL_TABLE_ROWS', 1000)
        self.small.start()
        self.addCleanup(self.small.stop)
        self.events = []
        self.addCleanup(shutil.rmtree, self.dir)
        self.addCleanup(lambda: self.db.db and self.db.db.close())

    def build(self, on_running=None, group='aprs'):
        """ check_tables_exists starts the builder by itself (index_progress set before). """
        def progress(p):
            self.events.append(p)
            if p.state == 'running' and on_running:
                on_running(p)
        self.db.index_progress = progress
        self.db.check_tables_exists(group)
        self.assertTrue(self.db.wait_index_build(60))

    def test_check_does_not_wait(self):
        gate = threading.Event()
        self.db.index_progress = lambda p: gate.wait(10)                     # holds the builder at its first report
        self.db.check_tables_exists('aprs')
        self.assertTrue(self.db.index_build_running())
        self.assertEqual(index_names(self.db.db.conn), [])
        self.assertEqual(self.db.pending_indexes(), ['idx_aprswx_time_call'])
        gate.set()
        self.assertTrue(self.db.wait_index_build(60))
        self.assertEqual(index_names(self.db.db.conn), ['idx_aprswx_call_time', 'idx_aprswx_time_call'])

    def test_noted_then_built(self):
        self.build()
        self.assertEqual(index_names(self.db.db.conn), ['idx_aprswx_call_time', 'idx_aprswx_time_call'])
        self.assertEqual(self.db.pending_indexes(), [])
        states = [(p.step, p.name, p.state) for p in self.events if p.state != 'running']
        self.assertEqual(states, [(1, 'idx_aprswx_call_time', 'start'), (1, 'idx_aprswx_call_time', 'done'),
                                  (2, 'idx_aprswx_time_call', 'start'), (2, 'idx_aprswx_time_call', 'done'),
                                  (2, '', 'finished')])
        self.assertEqual((self.events[-1].total, self.events[-2].total), (2, 2))
        self.assertTrue(self.db._writes_open.is_set())
        self.assertTrue(lock_is_free(self.db))
        self.db.check_tables_exists('aprs')                                 # second start: nothing to do
        self.assertEqual(self.db.pending_indexes(), [])
        self.assertFalse(self.db.start_index_build())

    def test_reads_go_on_writes_wait(self):
        seen = {}

        def during_build(p):
            if seen:
                return
            reader = threading.Thread(target=lambda: seen.setdefault('rows', self.db.aprsWX_get_series('MD7WX', '')))
            reader.start()
            reader.join(10)
            seen['reader_done'] = not reader.is_alive()
            writer = threading.Thread(target=lambda: self.db.aprsWX_delete_call('MD7WX'))
            writer.start()
            writer.join(0.3)
            seen['writer_waits'] = writer.is_alive()
            seen['writer'] = writer
            reader2 = threading.Thread(target=lambda: self.db.aprsWX_get_stations(''))
            reader2.start()
            reader2.join(5)
            seen['read_while_writer_waits'] = not reader2.is_alive()    # the waiting write holds no lock
        with mock.patch.object(db_index_build, 'PROGRESS_OPS', 500), \
                mock.patch.object(db_index_build, 'PROGRESS_EVERY', 0):
            self.build(during_build)
        self.assertTrue(seen.get('reader_done'), seen)
        self.assertGreater(len(seen['rows']), 0)
        self.assertTrue(seen['writer_waits'])
        self.assertTrue(seen['read_while_writer_waits'])
        seen['writer'].join(10)
        self.assertFalse(seen['writer'].is_alive())                         # done after the build, no error
        self.assertEqual(self.db.aprsWX_get_series('MD7WX', ''), [])
        self.assertTrue(lock_is_free(self.db))

    def test_stop(self):
        with mock.patch.object(db_index_build, 'PROGRESS_OPS', 500), \
                mock.patch.object(db_index_build, 'PROGRESS_EVERY', 0):
            self.build(lambda p: self.db._index_build_stop.set())
        self.assertEqual([p.state for p in self.events if p.state != 'running'], ['start', 'stopped', 'finished'])
        self.assertEqual(index_names(self.db.db.conn), [])                  # rolled back, built at the next start
        self.assertTrue(self.db._writes_open.is_set())
        self.assertEqual(self.db.aprsWX_delete_call('MD7WX'), N_ROWS // 300 + 1)

    def test_close_stops_the_build(self):
        closed = []
        with mock.patch.object(db_index_build, 'PROGRESS_OPS', 500), \
                mock.patch.object(db_index_build, 'PROGRESS_EVERY', 0), \
                mock.patch.object(self.db, '_db_cleanup'):
            def close(p):
                if not closed:
                    closed.append(threading.Thread(target=self.db.close_db))
                    closed[0].start()
            self.build(close)
            closed[0].join(10)
        self.assertIn('stopped', [p.state for p in self.events])
        self.assertIsNone(self.db.db)

    def test_failed_index_opens_the_gate(self):
        self.db._pending_indexes = [('APRSwx', 'idx_bad', "CREATE INDEX idx_bad ON APRSwx(no_such_column);")]
        self.assertTrue(self.db.start_index_build(self.events.append))
        self.assertTrue(self.db.wait_index_build(60))
        self.assertEqual([p.state for p in self.events], ['start', 'failed', 'finished'])
        self.assertTrue(self.db._writes_open.is_set())
        self.assertEqual(self.db.aprsWX_delete_call('MD1WX'), N_ROWS // 300 + 1)


class TestSharedConnection(unittest.TestCase):
    """ In-memory SQLite (and MySQL): built on PoPT's connection under the lock. """

    def setUp(self):
        small = mock.patch.object(db_index_build, 'SMALL_TABLE_ROWS', 100)
        small.start()
        self.addCleanup(small.stop)

    def test_small_table_at_once(self):
        db = make_memory_db(with_data=False)
        fill_wx(db.db.conn, 100)
        db.background_indexes = True
        db.check_tables_exists('aprs')
        self.assertIsNone(db._index_build_thread)
        self.assertEqual(index_names(db.db.conn), ['idx_aprswx_call_time', 'idx_aprswx_time_call'])

    def test_memory_db(self):
        db = make_memory_db(with_data=False)
        fill_wx(db.db.conn, 2000)
        db.background_indexes = True
        events = []
        db.index_progress = events.append
        db.check_tables_exists('aprs')
        self.assertTrue(db.wait_index_build(30))
        self.assertEqual(index_names(db.db.conn), ['idx_aprswx_call_time', 'idx_aprswx_time_call'])
        self.assertEqual(events[-1].state, 'finished')
        self.assertTrue(lock_is_free(db))

    def test_default_is_synchronous(self):
        db = make_memory_db(with_data=False)
        db.check_tables_exists('aprs')
        self.assertEqual(index_names(db.db.conn), ['idx_aprswx_call_time', 'idx_aprswx_time_call'])
        self.assertFalse(db.start_index_build())

    def test_broken_progress_display(self):
        db = make_memory_db(with_data=False)
        fill_wx(db.db.conn, 200)
        db.background_indexes = True
        db.index_progress = lambda p: 1 / 0
        db.check_tables_exists('aprs')
        self.assertTrue(db.wait_index_build(30))
        self.assertEqual(len(index_names(db.db.conn)), 2)


if __name__ == '__main__':
    unittest.main()
