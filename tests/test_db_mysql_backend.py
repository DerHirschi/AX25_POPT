"""
sql_db/my_sql.py without a MySQL server and without mysql-connector: the driver is replaced by a small stand-in
module, so the error mapping and the result handling (D2) can be checked. All values are invented.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import importlib
import sys
import types
import unittest
from unittest import mock

from sql_db.sql_Error import SQLConnectionError, SQLDataError, SQLIntegrityError, SQLSyntaxError


class _Error(Exception):
    pass


class _DatabaseError(_Error):
    pass


class _IntegrityError(_DatabaseError):
    pass


class _DataError(_DatabaseError):
    pass


class _ProgrammingError(_DatabaseError):
    pass


class _OperationalError(_DatabaseError):
    pass


def load_my_sql():
    """ Imports sql_db.my_sql against a stand-in mysql.connector; sys.modules is restored afterwards. """
    errors = types.ModuleType('mysql.connector.errors')
    for cls in (_Error, _DatabaseError, _IntegrityError, _DataError, _ProgrammingError, _OperationalError):
        setattr(errors, cls.__name__[1:], cls)
    connector = types.ModuleType('mysql.connector')
    connector.Error = _Error
    connector.errors = errors
    connector.connect = lambda **cfg: FakeConn()
    mysql = types.ModuleType('mysql')
    mysql.connector = connector
    stubs = {'mysql': mysql, 'mysql.connector': connector, 'mysql.connector.errors': errors}
    with mock.patch.dict(sys.modules, stubs):
        sys.modules.pop('sql_db.my_sql', None)
        return importlib.import_module('sql_db.my_sql')


class FakeCursor:
    def __init__(self, conn):
        self.conn = conn
        self.with_rows = False
        self.closed = False

    def execute(self, query, data=None):
        self.conn.executed.append((query, data))
        action = self.conn.script.pop(0) if self.conn.script else None
        if callable(action):
            action = action()
        if isinstance(action, BaseException):
            raise action
        self.with_rows = query.lstrip().upper().startswith(('SELECT', 'SHOW'))
        self.rows = action or []
        # INSERT IGNORE of a duplicate: the script gives 'dup'; otherwise one row with the next id
        self.rowcount = 0 if action == 'dup' else 1
        self.conn.last_id += self.rowcount
        self.lastrowid = self.conn.last_id if self.rowcount else 0

    def fetchall(self):
        if not self.with_rows:
            raise _Error('No result set to fetch from')
        return self.rows

    def close(self):
        self.closed = True


class FakeConn:
    def __init__(self):
        self.alive = True
        self.script = []
        self.executed = []
        self.cursors = []
        self.commits = self.rollbacks = 0
        self.last_id = 0

    def is_connected(self):
        return self.alive

    def cursor(self):
        cur = FakeCursor(self)
        self.cursors.append(cur)
        return cur

    def commit(self):
        self.commits += 1

    def rollback(self):
        self.rollbacks += 1

    def close(self):
        self.alive = False


class TestMySqlBackend(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.my_sql = load_my_sql()

    def setUp(self):
        self.backend = self.my_sql.SQL_DB({'database': 'x'})
        self.conn = self.backend.conn

    def test_select_rows_and_write_without_result_set(self):
        self.conn.script = [[(1, 'a')], None]
        self.assertEqual(self.backend.execute_query_bin("SELECT a FROM t WHERE b=%s;", ('MD1ABC',)), [(1, 'a')])
        self.assertEqual(self.backend.execute_query_bin("UPDATE t SET a=%s;", (2,)), [])   # no fetchall error
        self.assertEqual(self.conn.executed[0], ("SELECT a FROM t WHERE b=%s;", ('MD1ABC',)))
        self.assertTrue(all(c.closed for c in self.conn.cursors))

    def test_error_mapping(self):
        cases = [(_IntegrityError('dup'), SQLIntegrityError), (_DataError('too long'), SQLDataError),
                 (_ProgrammingError('syntax'), SQLSyntaxError), (_OperationalError('lock wait'), SQLSyntaxError)]
        for driver_error, expected in cases:
            with self.subTest(expected.__name__):
                self.conn.script = [driver_error]
                with self.assertRaises(expected):
                    self.backend.execute_query("UPDATE t SET a=1;")
                self.assertIs(self.backend.conn, self.conn)       # still connected
        self.assertTrue(all(c.closed for c in self.conn.cursors))

    def test_lost_connection(self):
        self.conn.alive = False
        with self.assertRaises(SQLConnectionError):
            self.backend.execute_query("SELECT 1;")
        self.assertIsNone(self.backend.conn)

    def test_connection_drops_during_query(self):
        def drop():
            self.conn.alive = False
            return _OperationalError('server has gone away')
        self.conn.script = [drop]
        with self.assertRaises(SQLConnectionError):
            self.backend.execute_query("SELECT 1;")
        self.assertIsNone(self.backend.conn)

    def test_reference_error_retried_once(self):
        self.conn.script = [ReferenceError(), [(7,)]]
        with self.assertLogs('PoPT', 'WARNING'):
            self.assertEqual(self.backend.execute_query("SELECT 7;"), [(7,)])
        self.conn.script = [ReferenceError(), ReferenceError()]
        with self.assertLogs('PoPT', 'WARNING'):
            with self.assertRaises(SQLConnectionError):
                self.backend.execute_query("SELECT 7;")

    def test_insert_returns_id(self):
        self.conn.script = [None, 'dup']
        query = "INSERT IGNORE INTO t (a) VALUES (%s);"
        self.assertEqual(self.backend.execute_insert(query, ('MD1ABC',)), 1)
        self.assertEqual(self.backend.execute_insert(query, ('MD1ABC',)), 0)

    def test_commit_and_rollback(self):
        self.backend.commit_query()
        self.backend.rollback()
        self.assertEqual((self.conn.commits, self.conn.rollbacks), (1, 1))


if __name__ == '__main__':
    unittest.main()
