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
        self.conn.warnings_seen.append(self.conn.raise_on_warnings)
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
        self.raise_on_warnings = True
        self.warnings_seen = []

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

    def test_queries_use_the_configured_database(self):
        """ Live test TEST03 (DB name popt_test): no fixed 'popt_db' in the queries. """
        self.conn.script = [[('ConnHistory',), ('popt_schema',)], [(5,)]]
        self.assertEqual(self.backend.get_all_tables(), ['ConnHistory', 'popt_schema'])
        self.backend.get_bid()
        self.assertEqual(self.conn.executed[0][0], "SHOW TABLES;")
        self.assertIn("TABLE_SCHEMA=DATABASE()", self.conn.executed[1][0])
        self.assertFalse([q for q, _d in self.conn.executed if 'popt_db' in q])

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

    def test_lost_connection_server_down(self):
        self.conn.alive = False
        with mock.patch.object(self.my_sql.mysql.connector, 'connect', side_effect=_Error('refused')) as connect:
            with self.assertRaises(SQLConnectionError):
                self.backend.execute_query("SELECT 1;")
            with self.assertRaises(SQLConnectionError):
                self.backend.execute_query("SELECT 1;")             # within RECONNECT_MIN_S: no second attempt
        self.assertEqual(connect.call_count, 1)
        self.assertIsNone(self.backend.conn)

    def test_lost_connection_reconnects_on_next_call(self):
        """ Live test TEST03 (KILL of the connection): the next call opens a new connection. """
        self.conn.alive = False
        new = FakeConn()
        new.script = [[(1,)]]
        with mock.patch.object(self.my_sql.mysql.connector, 'connect', return_value=new) as connect:
            with self.assertLogs('PoPT', 'INFO'):
                self.assertEqual(self.backend.execute_query("SELECT 1;"), [(1,)])
        self.assertIs(self.backend.conn, new)
        self.assertEqual(connect.call_args.kwargs['connection_timeout'], self.my_sql.RECONNECT_TIMEOUT_S)
        self.assertEqual(connect.call_args.kwargs['database'], 'x')

    def test_reconnect_waits_between_attempts(self):
        self.conn.alive = False
        with mock.patch.object(self.my_sql.mysql.connector, 'connect', side_effect=_Error('refused')):
            with self.assertRaises(SQLConnectionError):
                self.backend.execute_query("SELECT 1;")
        self.backend._reconnect_at = 0                               # RECONNECT_MIN_S later
        with mock.patch.object(self.my_sql.mysql.connector, 'connect', return_value=FakeConn()):
            with self.assertLogs('PoPT', 'INFO'):
                self.assertEqual(self.backend.execute_query("UPDATE t SET a=1;"), [])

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

    def test_insert_ignore_without_raise_on_warnings(self):
        """ Live test TEST03: a skipped duplicate is warning 1062, which raise_on_warnings turns into an error. """
        self.conn.script = ['dup', None, None]
        self.backend.execute_insert("INSERT IGNORE INTO t (a) VALUES (%s);", ('MD1ABC',))
        self.backend.execute_query_bin(" insert ignore INTO t (a) VALUES (%s);", ('MD1ABC',))
        self.backend.execute_query_bin("INSERT INTO t (a) VALUES (%s);", ('MD1ABC',))
        self.assertEqual(self.conn.warnings_seen, [False, False, True])
        self.assertTrue(self.conn.raise_on_warnings)                 # switched back on

    def test_commit_and_rollback(self):
        self.backend.commit_query()
        self.backend.rollback()
        self.assertEqual((self.conn.commits, self.conn.rollbacks), (1, 1))


if __name__ == '__main__':
    unittest.main()
