import cli  # noqa: F401
import sqlite3
import unittest

from sql_db.db_main import SQL_Database
from db_fixtures import lock_is_free
from sql_db.sqlite import SQL_DB

INJECT = "X' OR '1'='1"


def make_db():
    """ SQL_Database on an in-memory SQLite DB (no files, no port handler). """
    sql = SQL_DB.__new__(SQL_DB)
    sql.conn = sqlite3.connect(':memory:')
    sql.conn.execute("CREATE TABLE pms_in_msg (MSGID INTEGER PRIMARY KEY, size INTEGER, to_call TEXT, "
                     "to_bbs TEXT, from_call TEXT, time TEXT, subject TEXT, new INTEGER, BID TEXT, "
                     "typ TEXT, flag TEXT)")
    rows = [
        (1, 10, 'ALL', 'WW', 'MD1ABC', '2026-12-19 05:00:00', 'b1', 0, 'B1', 'B', 'E'),
        (2, 10, 'TEST', 'EU', 'MD1XYZ', '2026-12-19 05:01:00', 'b2', 0, 'B2', 'B', 'E'),
        (3, 10, 'MD1ABC', 'MD1NOD', 'MD1XYZ', '2026-12-19 05:02:00', 'p1', 1, 'P1', 'P', 'E'),
    ]
    sql.conn.executemany("INSERT INTO pms_in_msg VALUES (?,?,?,?,?,?,?,?,?,?,?)", rows)
    db = SQL_Database.__new__(SQL_Database)
    db.db = sql
    db.error = False
    return db


class TestBoxListQueries(unittest.TestCase):
    """ L< / L> / L@ (BOX CLI): the argument of the remote station is a value, never SQL. """
    def setUp(self):
        self.db = make_db()

    def test_normal_values(self):
        self.assertEqual([r[0] for r in self.db.bbs_get_l_from('MD1ABC')], [1])
        self.assertEqual([r[0] for r in self.db.bbs_get_l_to('TEST', 'MD1ABC')], [2])
        self.assertEqual([r[0] for r in self.db.bbs_get_l_at('WW', 'MD1ABC')], [1])

    def test_quote_in_argument_is_a_value(self):
        self.assertEqual(list(self.db.bbs_get_l_from(INJECT) or []), [])
        self.assertEqual(list(self.db.bbs_get_l_to(INJECT, 'MD1ABC') or []), [])
        self.assertEqual(list(self.db.bbs_get_l_at(INJECT, 'MD1ABC') or []), [])
        self.assertTrue(lock_is_free(self.db))


if __name__ == '__main__':
    unittest.main()
