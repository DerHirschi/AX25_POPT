"""
WAL checkpoints outside the commits (sql_db/db_checkpoint.py, DB>CORE-9): checkpoint(), the thread WalCheckpointer
and its use in SQL_Database (start, wal_checkpoint for the night job, stop in close_db). Invented data only.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import os
import shutil
import sqlite3
import tempfile
import threading
import time
import unittest
from unittest import mock

from db_fixtures import _bare_database
from sql_db import db_checkpoint
from sql_db.db_checkpoint import DEFAULT_AUTOCHECKPOINT, WalCheckpointer, checkpoint, wal_bytes
from sql_db.sqlite import SQL_DB


def connect(path):
    conn = sqlite3.connect(path, check_same_thread=False, timeout=10)
    conn.execute("PRAGMA journal_mode=WAL;")
    return conn


def write(conn, n=200, size=4000):
    for _ in range(n):
        conn.execute("INSERT INTO t (v) VALUES (?);", (os.urandom(size),))
        conn.commit()


def wal_frames(conn):
    """ frames in the WAL right now (PASSIVE checkpoint that copies nothing new is cheap, but we only read) """
    return conn.execute("PRAGMA wal_checkpoint(PASSIVE);").fetchone()[1]


class Base(unittest.TestCase):

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix='popt_ckpt_')
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.path = os.path.join(self.dir, 'popt_db')
        self.conn = connect(self.path)
        self.addCleanup(self.conn.close)
        self.conn.execute("CREATE TABLE t (id INTEGER PRIMARY KEY, v BLOB);")
        self.conn.commit()


class TestCheckpoint(Base):

    def test_passive_and_truncate(self):
        self.conn.execute("PRAGMA wal_autocheckpoint=0;")
        write(self.conn)
        self.assertGreater(wal_bytes(self.path), 500_000)
        res = checkpoint(self.path, 'PASSIVE')
        self.assertTrue(res.ok, res)
        self.assertEqual(res.details['busy'], 0)
        self.assertEqual(res.details['done_pages'], res.details['wal_pages'])
        self.assertGreater(res.details['wal_pages'], 200)
        res = checkpoint(self.path, 'TRUNCATE')
        self.assertTrue(res.ok, res)
        self.assertEqual(wal_bytes(self.path), 0)

    def test_reader_in_the_way(self):
        self.conn.execute("PRAGMA wal_autocheckpoint=0;")
        write(self.conn, 20)
        reader = connect(self.path)
        self.addCleanup(reader.close)
        reader.execute("BEGIN;")
        reader.execute("SELECT COUNT(*) FROM t;").fetchone()      # snapshot: these frames stay needed
        write(self.conn, 20)
        res = checkpoint(self.path, 'PASSIVE')
        self.assertTrue(res.ok, res)                                # PASSIVE: partial is fine
        self.assertLess(res.details['done_pages'], res.details['wal_pages'])
        res = checkpoint(self.path, 'TRUNCATE', busy_timeout_ms=50)
        self.assertEqual((res.ok, res.reason, res.level), (False, 'busy', 'info'))   # a night job event, no fault
        reader.execute("COMMIT;")
        self.assertTrue(checkpoint(self.path, 'TRUNCATE').ok)

    def test_refusals(self):
        with self.assertRaises(ValueError):
            checkpoint(self.path, 'NOW')
        self.assertEqual(checkpoint(os.path.join(self.dir, 'missing'), 'PASSIVE').reason, 'not_found')
        with open(os.path.join(self.dir, 'junk'), 'wb') as f:
            f.write(b'not a database' * 100)
        self.assertEqual(checkpoint(os.path.join(self.dir, 'junk'), 'PASSIVE').reason, 'error')


class TestThread(Base):

    def make(self, **kw):
        calls = []
        lock = threading.Lock()

        def set_auto(pages):
            with lock:
                self.conn.execute(f"PRAGMA wal_autocheckpoint={int(pages)};")
            calls.append(pages)

        kw.setdefault('pages', 50)
        kw.setdefault('min_gap', 0.0)
        kw.setdefault('poll', 0.01)
        cp = WalCheckpointer(self.path, set_autocheckpoint=set_auto, on_error=self.errors.append, **kw)
        self.addCleanup(cp.stop)
        return cp, calls

    def setUp(self):
        super().setUp()
        self.errors = []

    def wait(self, cond, timeout=10.0):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            if cond():
                return True
            time.sleep(0.02)
        return False

    def test_commits_no_longer_checkpoint(self):
        """ without the thread the WAL of an autocheckpoint=0 connection only grows: the commit does nothing """
        self.conn.execute("PRAGMA wal_autocheckpoint=0;")
        write(self.conn, 400)
        self.assertGreater(wal_frames(self.conn), 400)

    def test_thread_keeps_the_wal_small(self):
        cp, calls = self.make()
        self.assertTrue(cp.start())
        self.assertEqual(calls, [0])
        self.assertEqual(self.conn.execute("PRAGMA wal_autocheckpoint;").fetchone()[0], 0)
        write(self.conn, 400)                       # about 500 pages
        self.assertTrue(self.wait(lambda: cp.rounds >= 2), cp.stats())
        self.assertTrue(self.wait(lambda: checkpoint(self.path, 'PASSIVE').details['wal_pages']
                                  - checkpoint(self.path, 'PASSIVE').details['done_pages'] == 0))
        self.assertTrue(cp.stop())
        self.assertEqual(calls, [0, DEFAULT_AUTOCHECKPOINT])
        self.assertEqual(self.conn.execute("PRAGMA wal_autocheckpoint;").fetchone()[0], DEFAULT_AUTOCHECKPOINT)
        self.assertFalse(cp.running)
        self.assertEqual(self.errors, [])

    def test_restart_bounds_the_wal_under_steady_writes(self):
        """ PASSIVE alone never catches up with a busy writer; RESTART lets SQLite reuse the WAL from the start """
        cp, _calls = self.make(pages=10, restart_bytes=300_000)
        cp.start()
        stop = threading.Event()
        peak = [0]

        def writer():
            conn = connect(self.path)
            try:
                while not stop.is_set():
                    conn.execute("INSERT INTO t (v) VALUES (?);", (os.urandom(3000),))
                    conn.commit()
                    peak[0] = max(peak[0], wal_bytes(self.path))
            finally:
                conn.close()

        t = threading.Thread(target=writer)
        t.start()
        try:
            self.assertTrue(self.wait(lambda: cp.restarts >= 3, 20.0), cp.stats())
            time.sleep(0.5)
        finally:
            stop.set()
            t.join(10)
        self.assertLess(peak[0], 8_000_000, cp.stats())
        self.assertEqual(self.errors, [])

    def test_throttled_below_the_threshold(self):
        cp, _calls = self.make(pages=100_000, idle=3600.0)
        cp.start()
        write(self.conn, 20)
        time.sleep(0.3)
        self.assertEqual(cp.rounds, 0)              # small WAL, not idle long enough: no round

    def test_idle_round(self):
        cp, _calls = self.make(pages=100_000, idle=0.05)
        cp.start()
        write(self.conn, 5)
        self.assertTrue(self.wait(lambda: cp.rounds >= 1))

    def test_crash_gives_checkpoints_back(self):
        cp, calls = self.make()
        with mock.patch.object(db_checkpoint, 'wal_bytes', side_effect=RuntimeError('boom')):
            cp.start()
            self.assertTrue(self.wait(lambda: not cp.running))
        self.assertEqual(calls, [0, DEFAULT_AUTOCHECKPOINT])
        self.assertTrue(any('ended unexpectedly' in e for e in self.errors))

    def test_start_fails(self):
        cp, calls = self.make()
        cp.path = os.path.join(self.dir, 'no', 'such', 'dir', 'db')
        self.assertFalse(cp.start())
        self.assertEqual(calls, [])                 # the commits keep their checkpoints
        self.assertTrue(self.errors)


class TestDatabase(Base):

    def database(self):
        backend = SQL_DB.__new__(SQL_DB)
        backend.database_name = self.path
        backend.path = self.path
        backend.conn = connect(self.path)
        db = _bare_database(backend, mysql=False)
        db.check_tables_exists('bbs')               # close_db cleans up the forward queue
        self.addCleanup(db.close_db)
        return db

    def test_start_night_job_close(self):
        db = self.database()
        self.assertTrue(db.start_checkpointer())
        self.assertFalse(db.start_checkpointer())   # only one
        self.assertEqual(db._send_query("PRAGMA wal_autocheckpoint;")[0][0], 0)
        self.assertTrue(db.wal_checkpoint_stats()['running'])
        for _ in range(300):
            db._commit_query_bin("INSERT INTO t (v) VALUES (%s);", (os.urandom(4000),))
        res = db.wal_checkpoint('TRUNCATE')
        self.assertTrue(res.ok, res)
        self.assertEqual(wal_bytes(self.path), 0)
        db.close_db()
        self.assertIsNone(db.wal_checkpoint_stats())
        self.assertIsNone(db.wal_checkpoint())      # closed

    def test_switch_and_mysql(self):
        db = self.database()
        db.checkpoint_thread = False
        self.assertFalse(db.start_checkpointer())
        self.assertEqual(db._send_query("PRAGMA wal_autocheckpoint;")[0][0], DEFAULT_AUTOCHECKPOINT)
        db.checkpoint_thread = True
        db.MYSQL = True
        self.assertFalse(db.start_checkpointer())
        self.assertIsNone(db.wal_checkpoint())

    def test_backend_without_path(self):
        db = self.database()
        del db.db.path
        self.assertFalse(db.start_checkpointer())   # e.g. ':memory:' fixtures: nothing to checkpoint


if __name__ == '__main__':
    unittest.main()
