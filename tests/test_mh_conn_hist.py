"""Autosave V2 S3b: connect history of ax25Statistics.MH in the SQL database.

The table itself (sql_db/db_conn_hist.py, S3a) is tested by DEV-DB in test_db_conn_hist.py. Here: MH on a
real SQLite database in a temporary data/ directory - migration, tasker writes, queries, fallback.
Invented calls (MD<n>xxx).
"""
import threading
import time
import unittest
from datetime import datetime, timedelta
from unittest.mock import MagicMock, patch

from ax25.ax25_util import ax25Statistics
from ax25.ax25_util.ax25Statistics import MH, _conn_key
from cfg.default_config import getNew_ConnHistory_struc
from sql_db import db_main
from sql_db.db_main import SQL_Database

from cfg_tmpdir import TmpDataDirMixin
from db_close_helper import close_sql  # noqa: E402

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
        close_sql(self.sql)     # all connections: Windows keeps data/popt_db locked otherwise (W-T2)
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

    def test_memory_is_cut_sequence_numbers_go_on(self):
        gen, seq, _entries = self.mh.get_conn_hist_seq()
        self.assertEqual(seq, 10)
        for m in range(ax25Statistics.CONN_HIST_MEM_MAX):
            self.mh.add_conn_hist(ent(minutes=100 + m))
        hist = self.mh.get_conn_hist()
        self.assertLessEqual(len(hist), ax25Statistics.CONN_HIST_MEM_MAX)
        self.assertGreaterEqual(len(hist), ax25Statistics.CONN_HIST_LOAD)
        self.mh.add_conn_hist(ent(minutes=99999, call='MD7NEW'))
        gen2, seq2, new = self.mh.get_conn_hist_seq(seq + ax25Statistics.CONN_HIST_MEM_MAX)
        self.assertEqual(gen2, gen)
        self.assertEqual(seq2, 10 + ax25Statistics.CONN_HIST_MEM_MAX + 1)
        self.assertEqual([e['from_call'] for e in new], ['MD7NEW'])
        self.mh.conn_hist_task()
        self.assertEqual(self.rows(), 10 + ax25Statistics.CONN_HIST_MEM_MAX + 1)    # nothing lost

    def test_reset_changes_generation(self):
        gen, _seq, _entries = self.mh.get_conn_hist_seq()
        self.mh.reset_conn_hist()
        self.mh.add_conn_hist(ent(minutes=700))
        gen2, seq2, entries = self.mh.get_conn_hist_seq()
        self.assertNotEqual(gen2, gen)
        self.assertEqual((seq2, len(entries)), (1, 1))

    def test_queries_include_entries_not_yet_written(self):
        self.mh.add_conn_hist(ent(minutes=200, call='MD5NEW-2'))
        self.assertEqual([e['from_call'] for e in self.mh.get_conn_hist_by_call('MD5NEW')], ['MD5NEW-2'])
        self.assertEqual(len(self.mh.get_conn_hist_since(T0 + timedelta(minutes=5))), 6)
        self.mh.conn_hist_task()
        self.assertEqual(len(self.mh.get_conn_hist_since(T0 + timedelta(minutes=5))), 6)    # no doubles

    def test_range_is_half_open(self):                      # statistics KPIs, TESTMATRIX_PORT_KPIS T21
        got = self.mh.get_conn_hist_range(T0 + timedelta(minutes=2), T0 + timedelta(minutes=4))
        self.assertEqual([e['time'] for e in got], [T0 + timedelta(minutes=2), T0 + timedelta(minutes=3)])

    def test_range_merges_database_and_memory_once(self):    # T22
        self.mh.add_conn_hist(ent(minutes=20, disco=False))
        since, until = T0 + timedelta(minutes=5), T0 + timedelta(minutes=30)
        self.assertEqual(len(self.mh.get_conn_hist_range(since, until)), 6)      # 5 stored + 1 not yet written
        self.mh.conn_hist_task()
        self.assertEqual(len(self.mh.get_conn_hist_range(since, until)), 6)      # no doubles after writing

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
        self.mh.conn_hist_task()                                    # waits (backoff)
        self.assertEqual(self.rows(), 10)
        self.mh._conn_hist_retry_at = 0.0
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
        self.mh.conn_hist_task(force=True)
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


class TestWriteErrors(_MHCase):
    """ R17 S2/S3: lasting SQL errors lose nothing, tries wait longer each time. """

    def setUp(self):
        super().setUp()
        self.mh = self.make_mh([ent(minutes=m) for m in range(10)])

    def test_lasting_error_keeps_every_unwritten_entry_in_pickle(self):
        with patch.object(self.sql, 'conn_hist_insert', side_effect=RuntimeError('disk full')), \
                patch.object(ax25Statistics, 'log_throttled'):
            for m in range(800):
                self.mh.add_conn_hist(ent(minutes=100 + m))
            self.mh.conn_hist_task()
            self.mh.save_conn_hist()
        saved = self.saved()                                     # the 10 are in the database already
        self.assertEqual([e['time'] for e in saved], [T0 + timedelta(minutes=100 + m) for m in range(800)])
        self.mh._conn_hist_retry_at = 0.0
        self.mh.conn_hist_task()
        self.assertEqual(self.rows(), 810)
        self.mh.save_conn_hist()
        self.assertEqual(len(self.saved()), ax25Statistics.CONN_HIST_PICKLE_KEEP)

    def test_backoff_grows_to_max(self):
        now = [1000.0]
        with patch.object(self.sql, 'conn_hist_insert', side_effect=RuntimeError('locked')) as ins, \
                patch.object(ax25Statistics, 'log_throttled'), \
                patch.object(ax25Statistics.time, 'monotonic', side_effect=lambda: now[0]):
            self.mh.add_conn_hist(ent(minutes=100))
            waits = []
            for _ in range(10):
                self.mh.conn_hist_task()
                self.mh._conn_hist_run_lock.acquire()               # task not running
                self.mh._conn_hist_run_lock.release()
                waits.append(self.mh._conn_hist_retry_at - now[0])
                calls = ins.call_count
                now[0] += 0.5
                self.mh.conn_hist_task()                            # too early: nothing
                self.assertEqual(ins.call_count, calls)
                now[0] = self.mh._conn_hist_retry_at
        self.assertEqual(waits[:7], [1, 2, 4, 8, 16, 32, 60])
        self.assertEqual(max(waits), ax25Statistics.CONN_HIST_RETRY_MAX)

    def test_one_refused_entry_does_not_block_the_others(self):
        bad_time = T0 + timedelta(minutes=101)
        real = self.sql.conn_hist_insert

        def insert(entry):
            if entry['time'] == bad_time:
                raise RuntimeError('refused')
            return real(entry)

        with patch.object(self.sql, 'conn_hist_insert', side_effect=insert), \
                patch.object(ax25Statistics, 'log_throttled'):
            for m in range(100, 103):
                self.mh.add_conn_hist(ent(minutes=m))
            for _ in range(ax25Statistics.CONN_HIST_SINGLE_AFTER + 1):
                self.mh.conn_hist_task(force=True)
        self.assertEqual(self.rows(), 12)
        self.assertEqual(self.mh._conn_hist_pending, [])
        self.mh.save_conn_hist()
        self.assertIn(bad_time, [e['time'] for e in self.saved()])  # kept in popt_cfg.popt
        self.assertEqual(self.mh._conn_hist_fails, 0)

    def test_single_mode_stops_after_failures_in_a_row(self):
        for m in range(100, 120):
            self.mh.add_conn_hist(ent(minutes=m))
        self.mh._conn_hist_fails = ax25Statistics.CONN_HIST_SINGLE_AFTER       # entry by entry now
        with patch.object(self.sql, 'conn_hist_insert', side_effect=RuntimeError('disk full')) as ins, \
                patch.object(ax25Statistics, 'log_throttled'):
            self.mh.conn_hist_task(force=True)
        self.assertEqual(ins.call_count, ax25Statistics.CONN_HIST_SINGLE_GIVE_UP)  # not 20 ERROR lines
        self.assertEqual(len(self.mh._conn_hist_pending), 20)                      # all kept
        self.assertEqual(self.mh._conn_hist_unstorable, [])
        self.mh.conn_hist_task(force=True)
        self.assertEqual(self.rows(), 30)

    def test_single_mode_failures_after_success_are_tried_again(self):
        for m in range(100, 110):
            self.mh.add_conn_hist(ent(minutes=m))
        self.mh._conn_hist_fails = ax25Statistics.CONN_HIST_SINGLE_AFTER
        real = self.sql.conn_hist_insert
        calls = []

        def insert(entry):                                  # database breaks after two entries
            calls.append(entry)
            if len(calls) > 2:
                raise RuntimeError('disk full')
            return real(entry)

        with patch.object(self.sql, 'conn_hist_insert', side_effect=insert), \
                patch.object(ax25Statistics, 'log_throttled'):
            self.mh.conn_hist_task(force=True)
        self.assertEqual(len(calls), 2 + ax25Statistics.CONN_HIST_SINGLE_GIVE_UP)
        self.assertEqual(len(self.mh._conn_hist_pending), 8)
        self.assertEqual(self.mh._conn_hist_unstorable, [])
        self.mh.conn_hist_task(force=True)
        self.assertEqual(self.rows(), 20)

    def test_backoff_exponent_stays_small(self):
        self.mh._conn_hist_fails = 10 ** 6
        self.mh.add_conn_hist(ent(minutes=100))
        with patch.object(self.sql, 'conn_hist_insert', side_effect=RuntimeError('locked')), \
                patch.object(ax25Statistics, 'log_throttled'):
            self.mh.conn_hist_task(force=True)
        self.assertLessEqual(self.mh._conn_hist_retry_at - time.monotonic(), ax25Statistics.CONN_HIST_RETRY_MAX)

    def test_queue_full_goes_back_to_pickle_without_loss(self):
        with patch.object(ax25Statistics, 'CONN_HIST_PENDING_MAX', 50), \
                patch.object(ax25Statistics, 'CONN_HIST_MEM_MAX', 30), \
                patch.object(ax25Statistics, 'CONN_HIST_LOAD', 20):
            for m in range(51):
                self.mh.add_conn_hist(ent(minutes=100 + m))
        self.assertIsNone(self.mh._conn_hist_db)
        self.mh.save_conn_hist()                                 # the first 10 are in the database
        self.assertEqual([e['time'] for e in self.saved()], [T0 + timedelta(minutes=100 + m) for m in range(51)])
        self.assertTrue(all(a['time'] <= b['time'] for a, b in zip(self.saved(), self.saved()[1:])))

    def test_task_from_two_threads_runs_once_at_a_time(self):
        self.mh.add_conn_hist(ent(minutes=100))
        self.mh._conn_hist_run_lock.acquire()
        try:
            self.mh.conn_hist_task()                                 # tasker: busy, skip
        finally:
            self.mh._conn_hist_run_lock.release()
        self.assertEqual(self.rows(), 10)
        self.mh.conn_hist_task()
        self.assertEqual(self.rows(), 11)


class TestWithoutDatabaseCap(_MHCase):
    """ soak CORE>STATISTIK-4: without database the history no longer grows without limit """
    def setUp(self):
        super().setUp()
        warned = patch.object(ax25Statistics, '_NODB_CAP_WARNED', [])
        warned.start()
        self.addCleanup(warned.stop)

    def test_oldest_dropped_one_warning(self):
        mh = self.make_mh([ent(m) for m in range(8)], sql=False)
        mh.conn_hist_nodb_max = 10
        for m in range(8, 25):
            mh.add_conn_hist(ent(m))
        hist = mh.get_conn_hist()
        self.assertEqual(len(hist), 10)
        self.assertEqual(hist[0]['time'], T0 + timedelta(minutes=15))
        self.assertEqual(hist[-1]['time'], T0 + timedelta(minutes=24))
        _gen, next_seq, rows = mh.get_conn_hist_seq(0)
        self.assertEqual((next_seq, len(rows)), (25, 10))          # GUI sequence numbers go on
        self.assertEqual(ax25Statistics.logger.warning.call_count, 1)
        mh2 = self.make_mh([], sql=False)                           # once per program run, not per object
        mh2.conn_hist_nodb_max = 1
        mh2.add_conn_hist(ent(1))
        mh2.add_conn_hist(ent(2))
        self.assertEqual(ax25Statistics.logger.warning.call_count, 1)

    def test_default_and_with_database_unchanged(self):
        self.assertEqual(ax25Statistics.MH.conn_hist_nodb_max, 50000)
        mh = self.make_mh([ent(m) for m in range(5)], sql=False)
        for m in range(5, 30):
            mh.add_conn_hist(ent(m))
        self.assertEqual(len(mh.get_conn_hist()), 30)               # below the default: all kept
        mh = self.make_mh([ent(m) for m in range(5)])
        mh.conn_hist_nodb_max = 3                                   # only without database
        for m in range(5, 30):
            mh.add_conn_hist(ent(m))
        self.assertEqual(len(mh.get_conn_hist()), 30)
        ax25Statistics.logger.warning.assert_not_called()


class TestOddEntries(_MHCase):
    def test_entry_without_readable_time_stays_in_pickle(self):
        odd = dict(ent(minutes=5), time='not a time')
        mh = self.make_mh([ent(minutes=m) for m in range(3)] + [odd])
        self.assertEqual(self.rows(), 3)
        mh.save_conn_hist()
        self.assertIn(odd, self.saved())
        mh.add_conn_hist(dict(ent(minutes=6, call='MD3ODD'), time=None))
        mh.conn_hist_task()
        mh.save_conn_hist()
        self.assertEqual(len(self.saved()), 5)

    def test_time_as_text_is_the_same_entry(self):
        text = dict(ent(minutes=1), time=(T0 + timedelta(minutes=1)).strftime('%Y-%m-%d %H:%M:%S.%f'))
        self.assertEqual(_conn_key(text), _conn_key(ent(minutes=1)))


class TestFeed(_MHCase):
    """ GUI tables follow MH by sequence number although MH cuts its list. """

    def test_feed_sees_new_entries_after_cut_and_reset(self):
        from gui.gui_classes.conn_hist_model import ConnHistFeed
        mh = self.make_mh([ent(minutes=m) for m in range(10)])
        feed = ConnHistFeed(500)
        rebuild, rows = feed.poll(mh)
        self.assertEqual((rebuild, len(rows)), (True, 10))
        self.assertEqual(feed.poll(mh), (False, []))
        for m in range(ax25Statistics.CONN_HIST_MEM_MAX - 10):
            mh.add_conn_hist(ent(minutes=100 + m))
        feed.poll(mh)
        mh.add_conn_hist(ent(minutes=99999, call='MD7CUT'))          # this one cuts the list
        rebuild, rows = feed.poll(mh)
        self.assertEqual((rebuild, [e['from_call'] for e in rows]), (False, ['MD7CUT']))
        mh.reset_conn_hist()
        mh.add_conn_hist(ent(minutes=100000, call='MD7RST'))
        rebuild, rows = feed.poll(mh)
        self.assertEqual((rebuild, [e['from_call'] for e in rows]), (True, ['MD7RST']))

    def test_feed_without_sequence_numbers_uses_the_list(self):
        from gui.gui_classes.conn_hist_model import ConnHistFeed
        mh = MagicMock(spec=['get_conn_hist'])
        mh.get_conn_hist.return_value = [ent(minutes=m) for m in range(3)]
        rebuild, rows = ConnHistFeed(500).poll(mh)
        self.assertEqual((rebuild, len(rows)), (True, 3))


if __name__ == '__main__':
    unittest.main()
