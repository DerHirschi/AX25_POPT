"""
bbs_db_size (CLI>DB-3/-4, release Koordination R40): size of the mail part and of the whole database, number of
mails, cached; SQLite with and without dbstat, MySQL via information_schema. SizeCases also run live on MySQL
(test_db_mysql_live). Invented calls MD<n>xxx.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import os
import sqlite3
import tempfile
import unittest
from unittest import mock

from sql_db import db_size
from db_fixtures import _bare_database, lock_is_free, make_memory_db, make_mysql_db
from sql_db.sqlite import SQL_DB


def add_mails(db, n, size=2000):
    body = b'x' * size
    for i in range(n):
        db._commit_query_bin("INSERT INTO pms_out_msg (BID, from_call, to_call, type, msg) VALUES (%s, %s, %s, %s, %s);",
                             (f'{i:06d}MD1BBS', 'MD1ABC', 'MD2XYZ', 'P', body))
        db._commit_query_bin("INSERT INTO pms_in_msg (BID, from_call, to_call, typ, msg) VALUES (%s, %s, %s, %s, %s);",
                             (f'{i:06d}MD3BBS', 'MD3ABC', 'MD1ABC', 'P', body))


class SizeCases:
    """ self.db: SQL_Database with the bbs tables, no mails. """

    def check_shape(self, res):
        self.assertEqual(set(res), {'mail', 'total', 'mails', 'exact'})
        self.assertIsInstance(res['total'], int)
        self.assertIsInstance(res['exact'], bool)
        if res['mail'] is not None:
            self.assertLessEqual(res['mail'], res['total'])

    def test_size_and_count(self):
        empty = self.db.bbs_db_size(max_age=0)
        self.check_shape(empty)
        self.assertEqual(empty['mails'], 0)
        add_mails(self.db, 40)
        full = self.db.bbs_db_size(max_age=0)
        self.check_shape(full)
        self.assertEqual(full['mails'], 80)                     # in + out
        self.assertTrue(lock_is_free(self.db))

    def test_cache(self):
        first = self.db.bbs_db_size()
        add_mails(self.db, 5)
        self.assertEqual(self.db.bbs_db_size(), first)          # within max_age: no new query
        self.assertEqual(self.db.bbs_db_size(max_age=0)['mails'], 10)
        got = self.db.bbs_db_size()
        got['mails'] = -1                                       # the caller gets a copy
        self.assertEqual(self.db.bbs_db_size()['mails'], 10)


class TestSizeSQLite(SizeCases, unittest.TestCase):

    def setUp(self):
        self.db = make_memory_db(with_data=False)

    def test_sqlite_exact(self):
        empty = self.db.bbs_db_size(max_age=0)
        add_mails(self.db, 40)
        self.db.bbs_bid_backfill()                              # creates bbs_bid, counts as mail
        full = self.db.bbs_db_size(max_age=0)
        if full['mail'] is None:
            self.skipTest('this SQLite build has no dbstat')
        self.assertTrue(full['exact'])
        self.assertGreater(full['mail'], empty['mail'] + 80 * 2000)
        self.assertGreater(full['total'], full['mail'])         # APRS, statistics ... are not mail

    def test_without_dbstat(self):
        with mock.patch.object(db_size, '_dbstat_pages', return_value=None):
            res = self.db.bbs_db_size(max_age=0)
        self.assertEqual((res['mail'], res['exact']), (None, False))
        self.assertGreater(res['total'], 0)

    def test_dbstat_probe_is_quiet(self):
        class NoDbstat:
            def execute(self, *_args):
                raise sqlite3.OperationalError('no such table: dbstat')
        self.assertIsNone(db_size._dbstat_pages(NoDbstat(), ['pms_in_msg']))

    def test_file_with_wal(self):
        folder = tempfile.mkdtemp(prefix='popt_size_')
        path = os.path.join(folder, 'popt_db')
        backend = SQL_DB.__new__(SQL_DB)
        backend.database_name = path
        backend.conn = sqlite3.connect(path, check_same_thread=False)
        backend.conn.execute("PRAGMA journal_mode=WAL;")
        try:
            db = _bare_database(backend, mysql=False)
            db.check_tables_exists('bbs')
            add_mails(db, 20)
            res = db.bbs_db_size(max_age=0)
            self.assertGreaterEqual(res['total'], os.path.getsize(path))   # WAL pages counted, file not yet
            self.assertLessEqual(res['total'], os.path.getsize(path) + os.path.getsize(path + '-wal'))  # not twice
            self.assertEqual(res['mails'], 40)
        finally:
            backend.conn.close()
            for name in os.listdir(folder):
                os.remove(os.path.join(folder, name))
            os.rmdir(folder)


class TestSizeDbOff(unittest.TestCase):

    def test_db_off(self):
        db = make_memory_db(with_data=False)
        db.db = None
        self.assertIsNone(db.bbs_db_size())


class TestSizeMySQL(unittest.TestCase):

    def test_information_schema(self):
        db, fake = make_mysql_db(case=self, result=[('pms_in_msg', 3000), ('pms_out_msg', 2000), ('APRSwx', 9000),
                                                    ('bbs_bid', 500)])
        with mock.patch.object(db, '_size_mails', return_value=7):       # the stand-in answers every query alike
            res = db.bbs_db_size()
        self.assertEqual(res, {'mail': 5500, 'total': 14500, 'mails': 7, 'exact': False})
        self.assertTrue(any('information_schema.TABLES' in q and 'DATABASE()' in q for q, _d in fake.queries))
        self.assertFalse(any('dbstat' in q for q, _d in fake.queries))


if __name__ == '__main__':
    unittest.main()
