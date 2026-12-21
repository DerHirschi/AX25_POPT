"""Building missing indexes in the background (sql_db/db_index_build.py, SOLL S2). Invented data only."""
import os
import shutil
import sqlite3
import tempfile
import threading
import unittest
from unittest import mock

import time

from db_fixtures import _bare_database, lock_is_free, make_memory_db, make_mysql_db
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
        self.checked = threading.Event()        # set when check_tables_exists has noted every missing index
        self.db.check_tables_exists(group)
        self.checked.set()
        self.assertTrue(self.db.wait_index_build(60))

    def test_check_does_not_wait(self):
        gate, entered = threading.Event(), threading.Event()

        def hold(p):                                                        # holds the builder at its first report
            entered.set()
            gate.wait(10)
        self.db.index_progress = hold
        self.db.check_tables_exists('aprs')
        self.assertTrue(entered.wait(10))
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
        self.db._write_wait_max = 60                                        # no giving way in this test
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
            # stop only after both indexes are noted: under load the builder could otherwise stop the first one
            # before the second is noted, and a new builder would start for it (testwache r27, two runs)
            self.build(lambda p: (self.checked.wait(10), self.db._index_build_stop.set()))
        self.assertEqual([p.state for p in self.events if p.state != 'running'], ['start', 'stopped', 'finished'])
        self.assertEqual(len(self.db.pending_indexes()), 1)                 # the second waits; the stopped one is noted again at the next start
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


class TestGiveWay(unittest.TestCase):
    """ DB-S1: a write waits at most _write_wait_max, then the build gives way; later only at night. """

    def setUp(self):
        TestOwnConnection.setUp(self)
        self.db._write_wait_max = 0.2
        for name, value in (('PROGRESS_OPS', 500), ('PROGRESS_EVERY', 0), ('RETRY_AFTER', 0), ('NIGHT_POLL', 0.02)):
            patch = mock.patch.object(db_index_build, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        self.writers = []

    build = TestOwnConnection.build

    def write(self):
        def run():
            start = time.monotonic()
            self.db.aprsWX_delete_call('MD7WX')
            self.writers.append(time.monotonic() - start)
        thread = threading.Thread(target=run)
        thread.start()
        return thread

    def states(self, name):
        return [p.state for p in self.events if p.name == name and p.state != 'running']

    def test_build_gives_way_and_tries_again(self):
        started = []

        def during_build(p):
            if not started:
                started.append(self.write())
                self.db._index_yield.wait(10)                               # the build is still running then
        self.build(during_build)
        started[0].join(10)
        self.assertEqual(len(self.writers), 1)
        self.assertLess(self.writers[0], 5)
        self.assertEqual(self.states('idx_aprswx_call_time'), ['start', 'yielded', 'start', 'done'])
        self.assertEqual(index_names(self.db.db.conn), ['idx_aprswx_call_time', 'idx_aprswx_time_call'])
        self.assertTrue(self.db._writes_open.is_set())

    def test_after_max_tries_only_at_night(self):
        clock = [db_index_build.datetime(2026, 12, 20, 12, 0)]
        self.db._index_clock = lambda: clock[0]
        waiting, night_writer = threading.Event(), []

        def day_tries():
            return self.states('idx_aprswx_call_time').count('start')

        def progress(p):
            self.events.append(p)
            if p.state == 'waiting':
                waiting.set()
            elif p.state == 'running' and clock[0].hour == 12 and len(self.events_writers) < day_tries():
                self.events_writers.append(self.write())                    # one writer per try (GUI>DB-2)
                self.db._index_yield.wait(10)                               # the build is still running then
            elif p.state == 'running' and clock[0].hour == 4 and not night_writer:
                night_writer.append(self.write())
        self.events_writers = []
        with mock.patch.object(db_index_build, 'MAX_DAY_TRIES', 2):
            self.db.index_progress = progress
            self.db.check_tables_exists('aprs')
            self.assertTrue(waiting.wait(30))
            self.assertTrue(self.db.index_build_running())
            self.assertEqual(index_names(self.db.db.conn), [])
            self.assertEqual(self.states('idx_aprswx_call_time'), ['start', 'yielded', 'start', 'yielded', 'waiting'])
            clock[0] = db_index_build.datetime(2026, 12, 21, 4, 0)
            self.assertTrue(self.db.wait_index_build(60))
        for thread in self.events_writers + night_writer:
            thread.join(10)
        self.assertEqual(self.states('idx_aprswx_call_time')[-2:], ['start', 'done'])  # at night: no giving way
        self.assertEqual(index_names(self.db.db.conn), ['idx_aprswx_call_time', 'idx_aprswx_time_call'])

    def test_night_wait_is_logged_once(self):
        """ R20b NIT: at night a write waits for the build without limit; one WARNING per build says so. """
        self.db._index_yield = threading.Event()
        self.db._index_no_yield = True
        self.db._night_wait_logged = False
        with self.assertLogs('PoPT', 'WARNING') as logs:
            self.db._write_blocked()
            self.db._write_blocked()
        self.assertEqual(len([l for l in logs.output if 'night window' in l]), 1)
        self.assertFalse(self.db._index_yield.is_set())                    # at night: no giving way
        self.db._index_no_yield = False
        self.db._write_blocked()
        self.assertTrue(self.db._index_yield.is_set())                     # by day: the build gives way

    def test_writer_asks_again(self):
        """ A give-way request that gets lost (made just before the next try clears it) is repeated. """
        asked = []
        orig = self.db._write_blocked

        def first_call_lost():
            asked.append(1)
            if len(asked) > 1:
                orig()
        self.db._write_blocked = first_call_lost
        started = []

        def during_build(p):
            if not started:
                started.append(self.write())
                self.db._index_yield.wait(10)
        self.build(during_build)
        started[0].join(10)
        self.assertGreaterEqual(len(asked), 2)
        self.assertEqual(len(self.writers), 1)
        self.assertLess(self.writers[0], 5)
        self.assertIn('yielded', self.states('idx_aprswx_call_time'))

    def test_stop_while_waiting_for_the_night(self):
        self.db._index_clock = lambda: db_index_build.datetime(2026, 12, 20, 12, 0)
        with mock.patch.object(db_index_build, 'MAX_DAY_TRIES', 0):
            self.db.index_progress = self.events.append
            self.db.check_tables_exists('aprs')
            time.sleep(0.2)
            self.assertTrue(self.db.stop_index_build(5))
        self.assertEqual(self.db.pending_indexes(), ['idx_aprswx_call_time', 'idx_aprswx_time_call'])
        self.assertEqual(index_names(self.db.db.conn), [])


class TestThreadReference(unittest.TestCase):
    """ DB-S2: a builder that ends does not clear the reference to a builder started right after it. """

    def test_second_builder_stays_visible(self):
        TestOwnConnection.setUp(self)
        hold, second = threading.Event(), []
        orig = self.db._next_index

        def next_index(me, stop):
            job = orig(me, stop)
            if job is None and not second:            # the first builder is about to end: a new index comes
                self.db._pending_indexes.append(('APRSwx', 'idx_late', "CREATE INDEX idx_late ON APRSwx(port_id);"))
                second.append(self.db.start_index_build(lambda p: hold.wait(10)))
                second.append(self.db._index_build_thread)
            return job
        with mock.patch.object(self.db, '_next_index', next_index):
            self.db._pending_indexes = [('APRSwx', 'idx_first', "CREATE INDEX idx_first ON APRSwx(to_call);")]
            self.assertTrue(self.db.start_index_build())
            first = self.db._index_build_thread
            first.join(10)
            self.assertFalse(first.is_alive())
            self.assertTrue(second[0])
            self.assertIs(self.db._index_build_thread, second[1])
            self.assertTrue(self.db.index_build_running())
            hold.set()
            self.assertTrue(self.db.wait_index_build(30))
        self.assertIn('idx_late', index_names(self.db.db.conn))


class TestAtOnce(unittest.TestCase):
    """ Small tables, in-memory SQLite and MySQL (DB-S3) get the index at once, no thread. """

    def setUp(self):
        small = mock.patch.object(db_index_build, 'SMALL_TABLE_ROWS', 100)
        small.start()
        self.addCleanup(small.stop)

    def test_small_table_at_once(self):
        db = make_memory_db(with_data=False)
        fill_wx(db.db.conn, 100)
        db.background_indexes = True
        db._db_file = 'popt_db'                                             # as if it were a file
        db.check_tables_exists('aprs')
        self.assertIsNone(db._index_build_thread)
        self.assertEqual(index_names(db.db.conn), ['idx_aprswx_call_time', 'idx_aprswx_time_call'])

    def test_memory_db_at_once(self):
        db = make_memory_db(with_data=False)
        fill_wx(db.db.conn, 2000)
        db.background_indexes = True
        db.check_tables_exists('aprs')
        self.assertIsNone(db._index_build_thread)
        self.assertEqual(index_names(db.db.conn), ['idx_aprswx_call_time', 'idx_aprswx_time_call'])

    def test_mysql_at_once(self):
        db, fake = make_mysql_db(self, result=[(1,)])
        db.background_indexes = True
        with mock.patch.object(db, '_ensure_index') as ensure:
            db._want_index('APRSwx', 'idx_x', 'CREATE INDEX idx_x ON APRSwx(port_id);')
        ensure.assert_called_once_with('APRSwx', 'idx_x', 'CREATE INDEX idx_x ON APRSwx(port_id);')
        self.assertIsNone(db._index_build_thread)

    def test_default_is_synchronous(self):
        db = make_memory_db(with_data=False)
        db.check_tables_exists('aprs')
        self.assertEqual(index_names(db.db.conn), ['idx_aprswx_call_time', 'idx_aprswx_time_call'])
        self.assertFalse(db.start_index_build())


class TestDisplay(unittest.TestCase):

    def test_broken_progress_display(self):
        TestOwnConnection.setUp(self)
        self.db.index_progress = lambda p: 1 / 0
        self.db.check_tables_exists('aprs')
        self.assertTrue(self.db.wait_index_build(30))
        self.assertEqual(len(index_names(self.db.db.conn)), 2)


if __name__ == '__main__':
    unittest.main()
