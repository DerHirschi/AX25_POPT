"""Autosave V2 S3b: connect history of ax25Statistics.MH in the SQL database.

The table itself (sql_db/db_conn_hist.py, S3a) is tested by DEV-DB in test_db_conn_hist.py. Here: MH on a
real SQLite database in a temporary data/ directory - migration, tasker writes, queries, fallback.
Invented calls (MD<n>xxx).
"""
import threading
import unittest
from datetime import datetime, timedelta
from unittest.mock import MagicMock, patch

from ax25.ax25_util import ax25Statistics
from ax25.ax25_util.ax25Statistics import MH, _conn_key
from cfg.default_config import getNew_ConnHistory_struc
from sql_db import db_main
from sql_db.db_main import SQL_Database

from cfg_tmpdir import TmpDataDirMixin

T0 = datetime(2026, 12, 1, 10, 0, 0, 123456)


def ent(minutes=0, call='MD1AAA', disco=True, own='MD9OWN-1', port=0, ch=3):
    return getNew_ConnHistory_struc(
        ch_id=ch, port_id=port, from_call=call, own_call=own, via=['MD2DIG'], locator='JO00AA', distance=42,
        typ='USER', conn_incoming=True, time=T0 + timedelta(minutes=minutes), disco=disco, inter_connect=False,
        duration=timedelta(seconds=75) if disco else 0, tx_bytes_n=1000, rx_bytes_n=2000, tx_pack_n=10,
        rx_pack_n=20, image_typ='USER-DISCO-IN')


class _MHCase(TmpDataDirMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        for target in (db_main, ax25Statistics):
            quiet = patch.object(target, 'logger')
            quiet.start()
            self.addCleanup(quiet.stop)
        with patch.object(db_main, 'MYSQL', False):
            self.sql = SQL_Database(port_handler=None)
        self.assertIsNotNone(self.sql.db)
        self.popt_cfg = MagicMock()
        p = patch.object(ax25Statistics, 'POPT_CFG', self.popt_cfg)
        p.start()
        self.addCleanup(p.stop)

    def tearDown(self):
        if self.sql.db:
            self.sql.db.close()
            self.sql.db = None
        super().tearDown()

    def make_mh(self, pickled, sql=True):
        mh = MH.__new__(MH)
        mh._init_conn_hist_state(pickled)
        if sql:
            mh._init_conn_hist_db(self.sql)
        return mh

    def rows(self):
        return self.sql.conn_hist_count()

    def saved(self):
        return self.popt_cfg.set_conn_hist.call_args[0][0]


class TestMigration(_MHCase):
    def test_first_start_moves_pickle_and_loads_newest(self):
        pickled = [ent(minutes=m) for m in range(2600)]
        mh = self.make_mh(pickled)
        self.assertEqual(self.rows(), 2600)
        hist = mh.get_conn_hist()
        self.assertEqual(len(hist), ax25Statistics.CONN_HIST_LOAD)
        self.assertEqual(hist[0], pickled[600])
        self.assertEqual(hist[-1], pickled[-1])
        mh.save_conn_hist()
        self.assertEqual(self.saved(), pickled[-ax25Statistics.CONN_HIST_PICKLE_KEEP:])

    def test_next_start_adds_nothing_twice(self):
        pickled = [ent(minutes=m) for m in range(600)]
        self.make_mh(pickled)
        mh = self.make_mh(pickled[-500:] + [ent(minutes=1000)])    # old version added one in between
        self.assertEqual(self.rows(), 601)
        self.assertEqual(len(mh.get_conn_hist()), 601)

    def test_without_database_everything_as_before(self):
        pickled = [ent(minutes=m) for m in range(700)]
        mh = self.make_mh(pickled, sql=False)
        mh._init_conn_hist_db(MagicMock(error=True))
        mh.add_conn_hist(ent(minutes=999))
        mh.conn_hist_task()
        mh.save_conn_hist()
        self.assertEqual(len(self.saved()), 701)                   # nothing cut
        self.assertEqual(mh.get_conn_hist_since(T0 + timedelta(minutes=690))[-1]['time'],
                         T0 + timedelta(minutes=999))
        self.assertEqual(mh.load_conn_hist(), ([], None))

    def test_broken_database_keeps_pickle_behaviour(self):
        with patch.object(self.sql, 'conn_hist_import', side_effect=RuntimeError('broken')):
            mh = self.make_mh([ent(minutes=m) for m in range(700)])
        ax25Statistics.logger.error.assert_called()
        mh.save_conn_hist()
        self.assertEqual(len(self.saved()), 700)


class TestRuntime(_MHCase):
    def setUp(self):
        super().setUp()
        self.mh = self.make_mh([ent(minutes=m) for m in range(10)])

    def test_add_does_not_touch_database_task_writes(self):
        with patch.object(self.sql, '_call_backend', side_effect=AssertionError('DB in connection thread')):
            self.mh.add_conn_hist(ent(minutes=100))
        self.assertEqual(self.rows(), 10)
        self.mh.conn_hist_task()
        self.assertEqual(self.rows(), 11)
        self.assertEqual(self.mh.get_conn_hist()[-1]['time'], T0 + timedelta(minutes=100))

    def test_list_grows_during_session(self):
        # GUI tables (ConnHistFeed, BBS window) find new entries by the growing list
        n = len(self.mh.get_conn_hist())
        for m in range(100, 105):
            self.mh.add_conn_hist(ent(minutes=m))
            self.mh.conn_hist_task()
        self.assertEqual(len(self.mh.get_conn_hist()), n + 5)

    def test_queries_include_entries_not_yet_written(self):
        self.mh.add_conn_hist(ent(minutes=200, call='MD5NEW-2'))
        self.assertEqual([e['from_call'] for e in self.mh.get_conn_hist_by_call('MD5NEW')], ['MD5NEW-2'])
        self.assertEqual(len(self.mh.get_conn_hist_since(T0 + timedelta(minutes=5))), 6)
        self.mh.conn_hist_task()
        self.assertEqual(len(self.mh.get_conn_hist_since(T0 + timedelta(minutes=5))), 6)    # no doubles

    def test_connect_and_disco_at_same_time_are_two_entries(self):
        self.mh.add_conn_hist(ent(minutes=600, disco=False))
        self.mh.add_conn_hist(ent(minutes=600, disco=True))
        got = self.mh.get_conn_hist_since(T0 + timedelta(minutes=600))
        self.assertEqual([e['disco'] for e in got], [False, True])

    def test_since_pages_through_older_than_memory(self):
        # older entries with higher IDs than the ones in memory (IDs not quite in time order)
        self.sql.conn_hist_import([ent(minutes=-m) for m in range(1, 1200)])
        got = self.mh.get_conn_hist_since(T0 - timedelta(minutes=1100))
        self.assertEqual(len(got), 1100 + 10)
        self.assertEqual(got[0]['time'], T0 - timedelta(minutes=1100))
        self.assertTrue(all(a['time'] <= b['time'] for a, b in zip(got, got[1:])))

    def test_by_call_every_ssid_only_this_call(self):
        self.sql.conn_hist_import([ent(minutes=-1, call='MD1ABC'), ent(minutes=-2, call='MD1ABC-15'),
                                   ent(minutes=-3, call='MD1ABCD'), ent(minutes=-4, call='MD1AB')])
        self.assertEqual([e['from_call'] for e in self.mh.get_conn_hist_by_call('MD1ABC-7')],
                         ['MD1ABC-15', 'MD1ABC'])

    def test_load_older_pages(self):
        self.assertEqual(self.mh.load_conn_hist(), ([], None))                   # all 10 in memory
        self.sql.conn_hist_delete_all()
        self.sql.conn_hist_import([ent(minutes=m) for m in range(2100)])
        mh = self.make_mh([])
        older, next_id = mh.load_conn_hist(limit=60)
        self.assertEqual([e['time'] for e in older], [T0 + timedelta(minutes=m) for m in range(40, 100)])
        older, next_id = mh.load_conn_hist(next_id, limit=60)
        self.assertEqual(len(older), 40)
        self.assertEqual(mh.load_conn_hist(next_id), ([], None))

    def test_reset_clears_table_in_task(self):
        self.mh.reset_conn_hist()
        self.assertEqual(self.mh.get_conn_hist(), [])
        self.assertEqual(self.rows(), 10)                            # GUI thread: no database work
        self.mh.add_conn_hist(ent(minutes=300))
        self.mh.conn_hist_task()
        self.assertEqual(self.rows(), 1)
        self.assertEqual(self.mh.load_conn_hist(), ([], None))
        self.mh.save_conn_hist()
        self.assertEqual(len(self.saved()), 1)

    def test_failed_write_is_retried_next_round(self):
        self.mh.add_conn_hist(ent(minutes=400))
        with patch.object(self.sql, 'conn_hist_insert', side_effect=RuntimeError('locked')), \
                patch.object(ax25Statistics, 'log_throttled') as log:
            self.mh.conn_hist_task()
            log.assert_called_once()
        self.assertEqual(self.rows(), 10)
        self.mh.conn_hist_task()
        self.assertEqual(self.rows(), 11)

    def test_reset_during_failed_write_drops_old_entries(self):
        self.mh.add_conn_hist(ent(minutes=400))

        def failing(entry):
            self.mh.reset_conn_hist()                                # user resets meanwhile
            raise RuntimeError('locked')

        with patch.object(self.sql, 'conn_hist_insert', side_effect=failing), \
                patch.object(ax25Statistics, 'log_throttled'):
            self.mh.conn_hist_task()
        self.mh.conn_hist_task()
        self.assertEqual(self.rows(), 0)

    def test_database_gone_falls_back_to_pickle(self):
        self.mh.add_conn_hist(ent(minutes=500))
        self.sql.db.close()
        self.sql.db = None
        with patch.object(ax25Statistics, 'log_throttled'):
            self.mh.conn_hist_task()
        self.mh.save_conn_hist()
        self.assertEqual(len(self.saved()), 11)                      # whole memory, nothing cut
        self.mh.add_conn_hist(ent(minutes=501))
        self.mh.conn_hist_task()                                     # no database work any more
        self.mh.save_conn_hist()
        self.assertEqual(len(self.saved()), 12)

    def test_add_from_threads(self):
        def worker(k):
            for m in range(200):
                self.mh.add_conn_hist(ent(minutes=1000 + k * 1000 + m, call=f'MD{k}THR'))

        threads = [threading.Thread(target=worker, args=(k,)) for k in range(4)]
        for t in threads:
            t.start()
        for _ in range(20):
            self.mh.conn_hist_task()
        for t in threads:
            t.join(30)
        self.mh.conn_hist_task()
        self.assertEqual(self.rows(), 10 + 800)
        self.assertEqual(len({_conn_key(e) for e in self.mh.get_conn_hist()}), 10 + 800)


if __name__ == '__main__':
    unittest.main()
