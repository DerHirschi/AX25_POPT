"""
R44 (KOORDINATION>DB-33): a write that met 'database is locked' after the busy timeout is tried again by
DBBase._call_backend, the lock released in between (night job on pi1: one WX value was lost this way).
Only a single write outside a transaction() block, only SQLite. Invented data only.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import os
import shutil
import sqlite3
import tempfile
import threading
import unittest

from db_fixtures import _bare_database, lock_is_free, make_sqlite_backend
from sql_db.sql_Error import SQLSyntaxError
from sql_db.sqlite import SQL_DB

INSERT = "INSERT INTO t (v) VALUES (%s);"


class Flaky:
    """ backend wrapper: the first `fails` calls of execute_insert raise `error` """

    def __init__(self, backend, fails, error='database is locked'):
        self.backend, self.fails, self.error, self.calls = backend, fails, error, 0
        self.busy = []                                                  # busy timeout seen by each try

    def __getattr__(self, name):
        return getattr(self.backend, name)

    def execute_insert(self, query, data):
        self.calls += 1
        self.busy.append(self.backend.conn.execute("PRAGMA busy_timeout;").fetchone()[0])
        if self.calls <= self.fails:
            raise SQLSyntaxError(self.error)
        return self.backend.execute_insert(query, data)


class TestRetry(unittest.TestCase):

    def setUp(self):
        backend = make_sqlite_backend(with_tables=False)
        backend.conn.execute("CREATE TABLE t (id INTEGER PRIMARY KEY, v TEXT);")
        self.db = _bare_database(backend)

    def flaky(self, fails, error='database is locked'):
        self.db.db = Flaky(self.db.db, fails, error)
        return self.db.db

    def rows(self):
        return self.db._send_query("SELECT COUNT(*) FROM t;")[0][0]

    def test_locked_then_written(self):
        flaky = self.flaky(2)
        with self.assertLogs('PoPT', 'WARNING') as logs:
            self.assertEqual(self.db._insert(INSERT, ('wx',)), 1)
        self.assertEqual(flaky.calls, 3)
        self.assertEqual(self.rows(), 1)
        # CORE>DB-19: the retries wait only briefly, then the old busy timeout is back
        self.assertEqual(flaky.busy[1:], [self.db._retry_busy_ms] * 2)
        self.assertEqual(self.db.db.conn.execute("PRAGMA busy_timeout;").fetchone()[0], self.db._busy_ms)
        self.assertEqual([r.levelname for r in logs.records], ['WARNING', 'WARNING'])
        self.assertTrue(lock_is_free(self.db))

    def test_gives_up(self):
        flaky = self.flaky(10)
        with self.assertLogs('PoPT', 'WARNING') as logs, self.assertRaises(SQLSyntaxError):
            self.db._insert(INSERT, ('wx',))
        self.assertEqual(flaky.calls, 3)                                # 1 + _locked_retries
        self.assertEqual([r.levelname for r in logs.records], ['WARNING', 'WARNING', 'ERROR'])
        self.assertEqual(self.rows(), 0)
        self.assertTrue(lock_is_free(self.db))

    def test_no_retry(self):
        cases = {'other error': dict(error='no such table: x'), 'read': dict(commit=False),
                 'transaction': dict(tx=True), 'mysql': dict(mysql=True)}
        for name, case in cases.items():
            with self.subTest(name):
                self.setUp()
                flaky = self.flaky(10, case.get('error', 'database is locked'))
                self.db.MYSQL = case.get('mysql', False)
                func = lambda db: db.execute_insert(INSERT.replace('%s', '?'), ('wx',))     # noqa: E731
                with self.assertLogs('PoPT', 'ERROR'), self.assertRaises(SQLSyntaxError):
                    if case.get('tx'):
                        with self.db.transaction():
                            self.db._call_backend(func, commit=True)
                    else:
                        self.db._call_backend(func, commit=case.get('commit', True))
                self.assertEqual(flaky.calls, 1)
                self.assertTrue(lock_is_free(self.db))


class TestRealLock(unittest.TestCase):
    """ a second connection holds the write lock a little longer than the busy timeout """

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix='popt_locked_')
        self.addCleanup(shutil.rmtree, self.dir, True)
        path = os.path.join(self.dir, 'popt_db')
        backend = SQL_DB.__new__(SQL_DB)
        backend.database_name = backend.path = path
        backend.conn = sqlite3.connect(path, check_same_thread=False, timeout=0.1)
        backend.conn.execute("PRAGMA journal_mode=WAL;")
        backend.conn.execute("PRAGMA busy_timeout=100;")
        backend.conn.execute("CREATE TABLE t (id INTEGER PRIMARY KEY, v TEXT);")
        backend.conn.commit()
        self.addCleanup(backend.close)
        self.db = _bare_database(backend)
        self.other = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self.addCleanup(self.other.close)

    def hold(self, seconds):
        self.other.execute("BEGIN IMMEDIATE;")
        timer = threading.Timer(seconds, self.other.execute, ("COMMIT;",))
        timer.start()
        self.addCleanup(timer.join)

    def test_write_survives_the_wait(self):
        self.hold(0.15)
        with self.assertLogs('PoPT', 'WARNING'):
            self.assertEqual(self.db._insert(INSERT, ('wx',)), 1)
        self.assertEqual(self.db._send_query("SELECT v FROM t;"), [('wx',)])

    def test_without_retry_lost(self):
        """ counter-probe: the behaviour before R44 """
        self.db._locked_retries = 0
        self.hold(0.15)
        with self.assertLogs('PoPT', 'ERROR'), self.assertRaises(SQLSyntaxError):
            self.db._insert(INSERT, ('wx',))


if __name__ == '__main__':
    unittest.main()
