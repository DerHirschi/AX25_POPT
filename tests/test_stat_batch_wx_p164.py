import cli  # noqa: F401  (import order: avoids circular imports)
""" PRIO 164 S3b (KOORDINATION>CORE-235): APRS-WX rows through the StatBatch. While it holds,
SQL_Database.aprsWX_insert_data keeps the row (rx_time taken at once) and the batch writes them inside its one
transaction (aprsWX_flush_pending); every WX read and delete writes the kept rows first, so the WX window, the CLI
and the statistics see them at once. Not holding: written at once as before.
Counter-check: aprsWX_get_data_f_call without the flush first - test_a_reader_sees_kept_rows is red. """
import unittest
from datetime import datetime, timedelta
from unittest import mock

from core.stat_batch import StatBatch
from sql_db import db_main
from tests.db_fixtures import make_memory_db


def wx(call='MD1WX', temp=1.5):
    return {'from': call, 'to': 'APRS', 'via': '', 'path': [], 'port_id': 0, 'symbol': '_', 'symbol_table': '/',
            'locator': 'JO00aa', 'distance': 12.3, 'latitude': 50.0, 'longitude': 8.0, 'raw_timestamp': '',
            'comment': 'test', 'weather': {'temperature': temp, 'humidity': 50, 'pressure': 1013.2},
            'luminosity': {}}


class Wx(unittest.TestCase):
    def setUp(self):
        self.db = make_memory_db(with_data=False)
        self.commits = 0
        real = self.db.db.commit_query

        def counting():
            self.commits += 1
            return real()
        self.db.db.commit_query = counting

    def hold(self, on=True):
        p = mock.patch.object(db_main, '_stat_batch_holding', return_value=on)
        p.start()
        self.addCleanup(p.stop)

    def rows(self) -> int:
        return self.db.db.conn.execute('SELECT COUNT(*) FROM APRSwx').fetchone()[0]

    def test_kept_while_holding_then_one_commit(self):
        self.hold()
        for i in range(5):
            self.assertTrue(self.db.aprsWX_insert_data(wx(temp=float(i))))
        self.assertEqual((self.rows(), self.commits), (0, 0))
        self.assertEqual(self.db.aprsWX_flush_pending(), 5)
        self.assertEqual((self.rows(), self.commits), (5, 1))
        self.assertEqual(self.db.aprsWX_flush_pending(), 0)
        self.assertEqual(self.commits, 1)               # nothing kept: the database is not touched

    def test_not_holding_written_at_once(self):
        self.hold(False)
        self.db.aprsWX_insert_data(wx())
        self.db.aprsWX_insert_data(wx())
        self.assertEqual((self.rows(), self.commits), (2, 2))

    def test_a_reader_sees_kept_rows(self):
        self.hold()
        self.db.aprsWX_insert_data(wx('MD2WX'))
        self.assertEqual(len(self.db.aprsWX_get_data_f_call('MD2WX')), 1)

    def test_every_read_and_delete_flushes_first(self):
        since = datetime.now() - timedelta(days=1)
        calls = (lambda: self.db.aprsWX_get_series('MD3WX', since),
                 lambda: self.db.aprsWX_get_stations(since),
                 lambda: self.db.aprsWX_get_data_f_wxTree(1),
                 lambda: self.db.aprsWX_get_data_f_CLItree(1),
                 lambda: self.db.aprsWX_delete_call('MD9NIX'),
                 lambda: self.db.aprsWX_delete_older(since - timedelta(days=30)))
        self.hold()
        for i, call in enumerate(calls):
            with self.subTest(i=i):
                self.db.aprsWX_insert_data(wx('MD3WX'))
                call()
                self.assertFalse(self.db._wx_pending)
        self.assertEqual(self.rows(), len(calls))

    def test_inside_the_batch_block(self):
        self.hold()
        for _ in range(3):
            self.db.aprsWX_insert_data(wx())
        b = StatBatch(lambda: self.db, interval=600)
        b.register('aprs_wx', self.db.aprsWX_flush_pending)
        b.register('other', lambda: self.db._insert('INSERT INTO StatUptime (start, last_seen) VALUES (%s, %s);',
                                                    ('2026-12-29 10:00:00', '2026-12-29 10:00:00')) and 1)
        from sql_db.db_statistic import stat_tables
        self.db.db.conn.execute(stat_tables(False)['StatUptime'])
        b.flush()
        self.assertEqual((self.rows(), self.commits), (3, 1))

    def test_bounded(self):
        self.hold()
        with mock.patch.object(db_main, 'WX_PENDING_MAX', 4):
            self.db._wx_pending = None
            for _ in range(6):
                self.db.aprsWX_insert_data(wx())
        self.assertEqual(len(self.db._wx_pending), 4)

    def test_core_source_and_end(self):
        from core.popt_core import PoPTCore
        core = PoPTCore.__new__(PoPTCore)
        core.get_database = lambda: self.db
        self.hold()
        self.db.aprsWX_insert_data(wx())
        self.assertEqual(core._stat_batch_wx(), 1)
        self.db.aprsWX_insert_data(wx())
        core._db = self.db
        with mock.patch.object(self.db, 'close_db'):
            core._close_DB()
        self.assertEqual(self.rows(), 2)


if __name__ == '__main__':
    unittest.main()
