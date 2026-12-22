"""
L1 (gap audit R42 part 2, CORE>DB-15): a database that cannot be opened ends as SQLConnectionError with its cause.
A damaged SQLite file ('file is not a database') or a file locked by another program failed in the first PRAGMA
of sql_db/sqlite.SQL_DB with a raw sqlite3.DatabaseError, past the try in SQL_Database; the core then stopped
without a visible message. MySQL gave "Failed to connect" without the reason. SQL_Database keeps the reason in
init_error for the start message of the core. The damaged file is left as it is (no silent new database).
All values are invented.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import os
import sqlite3
import sys
import types
import unittest
from unittest import mock

from cfg_tmpdir import TmpDataDirMixin
from sql_db.db_main import SQL_Database, SQLITE_DB_FILE
from sql_db.sql_Error import SQLConnectionError, SQLSyntaxError
from sql_db.sqlite import SQL_DB

JUNK = bytes(range(256)) * 64


class TestSQLiteOpen(TmpDataDirMixin, unittest.TestCase):

    def damage(self):
        with open(os.path.join('data', SQLITE_DB_FILE), 'wb') as f:
            f.write(JUNK)

    def test_damaged_file(self):
        self.damage()
        with self.assertRaises(SQLConnectionError) as ctx:
            SQL_DB({'database': SQLITE_DB_FILE})
        self.assertIn('not a database', str(ctx.exception))
        self.assertIn(SQLITE_DB_FILE, str(ctx.exception))
        self.assertIsInstance(ctx.exception.__cause__, sqlite3.DatabaseError)
        with open(os.path.join('data', SQLITE_DB_FILE), 'rb') as f:
            self.assertEqual(f.read(), JUNK)                    # left as it was

    def test_locked_file(self):
        real_connect = sqlite3.connect

        def connect(*a, **kw):
            conn = real_connect(':memory:')
            fake = mock.Mock(wraps=conn)
            fake.execute.side_effect = sqlite3.OperationalError('database is locked')
            return fake
        with mock.patch('sql_db.sqlite.sqlite3.connect', side_effect=connect):
            with self.assertRaises(SQLConnectionError) as ctx:
                SQL_DB({'database': SQLITE_DB_FILE})
        self.assertIn('database is locked', str(ctx.exception))

    def test_sql_database_keeps_the_reason(self):
        self.damage()
        with mock.patch('cfg.popt_config.POPT_CFG', types.SimpleNamespace()), \
                mock.patch('sql_db.db_main.MYSQL', False), self.assertLogs('PoPT', 'ERROR') as logs:
            db = SQL_Database(port_handler=None)
        self.assertTrue(db.error)
        self.assertIsNone(db.db)
        self.assertIn('not a database', db.init_error)
        self.assertTrue(any('Init Error' in line for line in logs.output))

    def test_good_file_has_no_reason(self):
        with mock.patch('cfg.popt_config.POPT_CFG', types.SimpleNamespace()), \
                mock.patch('sql_db.db_main.MYSQL', False):
            db = SQL_Database(port_handler=None)
        self.assertFalse(db.error)
        with self.assertLogs('PoPT', 'INFO'):
            db.check_tables_exists('bbs')                       # close_db cleans the forward queue
            db.close_db()
        self.assertEqual(db.init_error, '')


class TestMySQLDriverMissing(TmpDataDirMixin, unittest.TestCase):
    """ L13: MySQL is set but mysql.connector is missing -> SQLite runs; now visible in db_state() """

    def open(self, backend):
        settings = {'backend': backend, 'host': '192.0.2.10', 'port': 10093, 'name': 'popt_test', 'user': 'md1abc',
                    'password': 'pw-4711'}
        with mock.patch.dict(sys.modules, {'sql_db.my_sql': None}), self.assertLogs('PoPT', 'INFO') as logs:
            db = SQL_Database(port_handler=None, db_cfg=settings)
        with self.assertLogs('PoPT', 'INFO'):
            db.check_tables_exists('bbs')
        self.addCleanup(lambda: db.db and db.close_db())
        return db, '\n'.join(logs.output)

    def test_fallback_is_in_the_state(self):
        db, log = self.open('mysql')
        self.assertFalse(db.MYSQL)
        self.assertIsNotNone(db.db)
        self.assertEqual(db.db_state()['fallback'], 'mysql_connector_missing')
        self.assertEqual(db.db_state()['backend'], 'sqlite')
        self.assertIn('mysql_connector not installed', log)
        self.assertNotIn('pw-4711', log)

    def test_sqlite_set_is_no_fallback(self):
        db, _log = self.open('sqlite')
        self.assertEqual(db.db_state()['fallback'], '')

    def test_text_in_all_languages(self):
        from cfg.string_tab_db import STR_TABLE_DB
        row = STR_TABLE_DB['db_fallback_msg']
        self.assertEqual(len(row), 11)
        self.assertTrue(all('mysql-connector-python' in text for text in row))


class TestReadOnly(TmpDataDirMixin, unittest.TestCase):
    """ Bug hunt DB 22.12.: a read-only SQLite file of an already migrated DB opened without an error (no table
    to create), db_state said ok and every write later failed with only a log line; close_db raised. Now the open
    fails (init_error, the core shows its start message) and close_db always closes. """

    def open_db(self):
        with mock.patch('cfg.popt_config.POPT_CFG', types.SimpleNamespace()), \
                mock.patch('sql_db.db_main.MYSQL', False):
            return SQL_Database(port_handler=None)

    def migrated(self):
        db = self.open_db()
        with self.assertLogs('PoPT', 'INFO'):
            db.check_tables_exists('bbs')
            db.close_db()
        return os.path.join('data', SQLITE_DB_FILE)

    def test_read_only_open_fails_at_once(self):
        """ mode=ro stands for a read-only file or mount (works as root too, where chmod does not count) """
        path = self.migrated()
        real_connect = sqlite3.connect

        def connect_ro(database, **kw):
            uri = 'file:' + os.path.abspath(database) + '?mode=ro'
            return real_connect(uri, uri=True, **kw)
        with mock.patch('sql_db.sqlite.sqlite3.connect', side_effect=connect_ro), \
                mock.patch('cfg.popt_config.POPT_CFG', types.SimpleNamespace()), \
                mock.patch('sql_db.db_main.MYSQL', False), self.assertLogs('PoPT', 'ERROR'):
            db = SQL_Database(port_handler=None)
        self.assertTrue(db.error)
        self.assertIsNone(db.db)
        self.assertIn('readonly', db.init_error)
        self.assertIn(SQLITE_DB_FILE, db.init_error)
        self.assertFalse(db.db_state()['ok'])
        self.assertTrue(os.path.exists(path))

    @unittest.skipIf(hasattr(os, 'geteuid') and os.geteuid() == 0, 'root writes a 0444 file all the same')
    def test_read_only_file(self):
        path = self.migrated()
        os.chmod(path, 0o444)
        try:
            with self.assertRaises(SQLConnectionError) as ctx:
                SQL_DB({'database': SQLITE_DB_FILE})
        finally:
            os.chmod(path, 0o644)                               # the temp folder is removed in tearDown
        self.assertIn('readonly', str(ctx.exception))

    def test_writable_file_has_no_open_transaction(self):
        self.migrated()
        sql = SQL_DB({'database': SQLITE_DB_FILE})
        self.addCleanup(sql.close)
        self.assertFalse(sql.conn.in_transaction)

    def test_close_db_closes_after_a_failed_cleanup(self):
        db = self.open_db()
        with self.assertLogs('PoPT', 'INFO'):
            db.check_tables_exists('bbs')
        conn = db.db
        with mock.patch.object(db, '_db_cleanup',
                               side_effect=SQLSyntaxError('attempt to write a readonly database')), \
                self.assertLogs('PoPT', 'ERROR') as logs:
            db.close_db()
        self.assertIsNone(db.db)
        self.assertIsNone(conn.conn)
        self.assertTrue(any('readonly' in line for line in logs.output))


class _ConnectorError(Exception):
    pass


class TestMySQLOpen(unittest.TestCase):
    """ my_sql with a stand-in for mysql.connector (no driver, no server needed) """

    def setUp(self):
        connector = types.ModuleType('mysql.connector')
        connector.Error = _ConnectorError
        connector.errors = types.SimpleNamespace(IntegrityError=type('IE', (Exception,), {}),
                                                 DataError=type('DE', (Exception,), {}))
        connector.connect = mock.Mock(side_effect=_ConnectorError("1045 (28000): Access denied for user 'md1abc'"))
        mysql = types.ModuleType('mysql')
        mysql.connector = connector
        self.connector = connector
        patcher = mock.patch.dict(sys.modules, {'mysql': mysql, 'mysql.connector': connector})
        patcher.start()
        self.addCleanup(patcher.stop)
        sys.modules.pop('sql_db.my_sql', None)
        import sql_db.my_sql as my_sql
        self.my_sql = my_sql

    def test_reason_with_the_error_never_the_password(self):
        with mock.patch.object(self.my_sql.time, 'sleep'), self.assertLogs('PoPT', 'WARNING'):
            with self.assertRaises(SQLConnectionError) as ctx:
                self.my_sql.SQL_DB({'host': '192.0.2.10', 'user': 'md1abc', 'password': 'pw-4711'})
        self.assertIn('Access denied', str(ctx.exception))
        self.assertNotIn('pw-4711', str(ctx.exception))
        self.assertIsInstance(ctx.exception.__cause__, _ConnectorError)
        self.assertEqual(self.connector.connect.call_count, self.my_sql.MYSQL_CONN_ATTEMPTS)


if __name__ == '__main__':
    unittest.main()
