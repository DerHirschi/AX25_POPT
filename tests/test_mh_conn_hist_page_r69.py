"""R69 (DEV-GUI V1): query mh.conn_hist_page(before_id, limit) - older connection history from the database,
beyond what memory holds (CONN_HIST_MEM_MAX), for a list going back in time (PagedTree).

- MH.conn_hist_older / load_conn_hist start below the OLDEST ENTRY IN MEMORY. Before R69 the start was the oldest
  entry of the program start (_conn_hist_oldest_id): the entries memory dropped above CONN_HIST_MEM_MAX are newer
  than it and were never reached.
- Connect and disconnect of one QSO may share the time (_conn_key): the boundary time is read too, without the
  entries memory holds.
- The query: operator, local only, slow; limit 1..HIST_PAGE_MAX; at most HIST_PAGE_BYTES in the wire form.
Real SQLite database in a temporary data/ directory; calls made up (MD<n>xxx)."""
import cli  # noqa: F401  (import order)
import threading
import time
import unittest
from datetime import timedelta
from unittest import mock

import ax25.ax25_util.mh_ui_port as mp
from ax25.ax25_util import ax25Statistics
from cfg.default_config import getNew_ConnHistory_struc
from core.ui_port import QUERIES, LocalClient
from core.ui_port.streams import unpack
from test_mh_conn_hist import T0, _MHCase, ent
from test_ui_port_s2_facade import Rec, fake_core


def times(entries):
    return [e['time'] for e in entries]


class _Case(_MHCase):
    def setUp(self):
        super().setUp()
        self.sql.check_tables_exists('conn_hist')


class TestOlderBelowMemory(_Case):
    def test_entries_cut_from_memory_are_reached(self):
        """ start with 2000 in the database, then more than CONN_HIST_MEM_MAX new ones: memory is cut back to the
            newest CONN_HIST_LOAD; paging from None must give the cut ones first (newest first), no gap """
        load, mem_max = ax25Statistics.CONN_HIST_LOAD, ax25Statistics.CONN_HIST_MEM_MAX
        self.sql.conn_hist_import([ent(minutes=m) for m in range(load)])
        mh = self.make_mh([])
        for m in range(load, mem_max + 1):
            mh.add_conn_hist(ent(minutes=m))
        mh.conn_hist_task()
        hist = mh.get_conn_hist()
        self.assertEqual(len(hist), load)
        oldest_in_memory = mem_max + 1 - load
        self.assertEqual(hist[0]['time'], T0 + timedelta(minutes=oldest_in_memory))
        older, _next = mh.load_conn_hist(limit=5)            # the old interface: before R69 [] (the gap)
        self.assertEqual(times(older), [T0 + timedelta(minutes=m) for m in range(oldest_in_memory - 5,
                                                                                   oldest_in_memory)])
        page = mh.conn_hist_older(None, 5)
        self.assertEqual(times(e for _i, e in page),
                         [T0 + timedelta(minutes=m) for m in range(oldest_in_memory - 1, oldest_in_memory - 6, -1)])
        seen, before = [], None
        while True:
            page = mh.conn_hist_older(before, 500)
            if not page:
                break
            seen += [e['time'] for _i, e in page]
            before = page[-1][0]
        self.assertEqual(seen, [T0 + timedelta(minutes=m) for m in range(oldest_in_memory - 1, -1, -1)])

    def test_connect_with_the_same_time_as_the_oldest_in_memory(self):
        """ connect and disconnect of one QSO with one time: the disconnect in memory, the connect only in the
            database - it comes, the disconnect does not come twice """
        conn = ent(minutes=0, disco=False)
        disc = ent(minutes=0, disco=True)
        self.sql.conn_hist_import([ent(minutes=-1), conn, disc])
        mh = self.make_mh([])
        with mh._conn_hist_lock:
            mh._conn_hist = [disc]
        got = [e for _i, e in mh.conn_hist_older(None, 10)]
        self.assertEqual([(e['time'], e['disco']) for e in got], [(T0, False), (T0 - timedelta(minutes=1), True)])

    def test_load_conn_hist_unchanged_form(self):
        self.sql.conn_hist_import([ent(minutes=m) for m in range(2100)])
        mh = self.make_mh([])
        older, next_id = mh.load_conn_hist(limit=60)
        self.assertEqual(times(older), [T0 + timedelta(minutes=m) for m in range(40, 100)])
        self.assertEqual(mh.load_conn_hist(next_id, limit=60)[0][-1]['time'], T0 + timedelta(minutes=39))

    def test_without_database_and_error(self):
        mh = self.make_mh([ent(minutes=1)], sql=False)
        self.assertEqual(mh.conn_hist_older(None, 10), [])
        self.assertEqual(mh.load_conn_hist(), ([], None))
        self.sql.conn_hist_import([ent(minutes=-5)])
        mh = self.make_mh([])
        with mock.patch.object(self.sql, 'conn_hist_page', side_effect=RuntimeError('gone')):
            self.assertEqual(mh.conn_hist_older(None, 10), [])
        ax25Statistics.logger.error.assert_called()

    def test_entry_without_readable_time_in_memory_is_skipped(self):
        self.sql.conn_hist_import([ent(minutes=-3), ent(minutes=0)])
        mh = self.make_mh([])
        bad = dict(ent(minutes=-10))
        bad['time'] = 'kaputt'
        with mh._conn_hist_lock:
            mh._conn_hist = [bad, ent(minutes=0)]
        self.assertEqual(times(e for _i, e in mh.conn_hist_older(None, 10)), [T0 - timedelta(minutes=3)])


class TestQuery(_Case):
    def setUp(self):
        super().setUp()
        self.core = fake_core()
        self.addCleanup(self.core.ui_jobs.stop, 2.0)
        self.core.ui_tasker_thread = threading.current_thread()
        self.sql.conn_hist_import([ent(minutes=m) for m in range(30)])
        self.mh = self.make_mh([])
        with self.mh._conn_hist_lock:
            self.mh._conn_hist = self.mh._conn_hist[-10:]      # memory holds minutes 20..29
        self.core.get_mh = lambda: self.mh
        self.rec = Rec()
        self.op = LocalClient(self.core, role='operator')
        self.op.subscribe(self.rec, kinds={'job_done'})

    def ask(self, client=None, **args):
        client = client or self.op
        job = client.query('mh.conn_hist_page', **args)
        self.core.ui_jobs.run_fast()
        end = time.monotonic() + 5
        while time.monotonic() < end:
            self.core.ui_events.drain_owned()
            done = [f for k, f in self.rec.got if k == 'job_done' and f.get('id') == job]
            if done:
                return done[-1]
            time.sleep(0.01)
        self.fail('no job_done')

    def page(self, **args):
        done = self.ask(**args)
        self.assertTrue(done.get('ok'), done)
        return done['result']

    def test_registered(self):
        q = QUERIES['mh.conn_hist_page']
        self.assertEqual((q.role, q.local_only, q.slow), ('operator', True, True))
        self.assertEqual(mp.HIST_PAGE_MAX, 250)
        self.assertIn('mh.conn_hist_page', mp.__doc__)

    def test_pages_newest_first_to_the_end(self):
        got = self.page(limit=8)
        self.assertTrue(got['more'])
        self.assertEqual([unpack(e)['time'] for e in got['entries']],
                         [T0 + timedelta(minutes=m) for m in range(19, 11, -1)])
        self.assertEqual(got['next'], got['entries'][-1]['id'])
        self.assertEqual(got['entries'][0]['duration'], 75.0)
        rest = self.page(before_id=got['next'], limit=250)
        self.assertEqual(len(rest['entries']), 12)
        self.assertEqual((rest['more'], rest['next']), (False, None))
        self.assertEqual(unpack(rest['entries'][-1])['time'], T0)

    def test_exactly_limit_left_is_no_more(self):
        got = self.page(limit=20)
        self.assertEqual((len(got['entries']), got['more'], got['next']), (20, False, None))

    def test_limits(self):
        for before_id, limit in ((0, 0), (0, mp.HIST_PAGE_MAX + 1), (-1, 10)):
            with self.subTest(before_id=before_id, limit=limit):
                with self.assertRaises(ValueError):
                    mp._conn_hist_page(self.core, before_id, limit)
        done = self.ask(limit=0)
        self.assertFalse(done.get('ok'), done)

    def test_byte_budget(self):
        """ a page cut by HIST_PAGE_BYTES: more stays True, next is the last entry sent, paging goes on """
        one = len(__import__('core.ui_port.wire', fromlist=['dumps']).dumps(
            dict(mp.pack(dict(self.mh.conn_hist_older(None, 1)[0][1])), id=1)).encode('utf-8'))
        with mock.patch.object(mp, 'HIST_PAGE_BYTES', one * 3 + 10):
            got = self.page(limit=10)
            self.assertEqual((len(got['entries']), got['more']), (3, True))
            self.assertEqual(got['next'], got['entries'][-1]['id'])
            nxt = self.page(before_id=got['next'], limit=10)
        self.assertEqual(unpack(nxt['entries'][0])['time'], T0 + timedelta(minutes=16))
        with mock.patch.object(mp, 'HIST_PAGE_BYTES', 1):
            got = self.page(limit=10)
        self.assertEqual(len(got['entries']), 1)      # the first one always: next moves on

    def test_full_page_fits_the_result_cap(self):
        """ HIST_PAGE_MAX entries with every text column full stay below the job result cap """
        from core.ui_port import wire
        from core.ui_port.queries import RESULT_MAX_BYTES
        big = getNew_ConnHistory_struc(
            ch_id=99, port_id=99, from_call='MD1AAA-15', own_call='MD9OWN-15', via=['MD2DIG-15'] * 10,
            locator='JO00AA00AA', distance=99999, typ='X' * 30, conn_incoming=True, time=T0, disco=True,
            inter_connect=True, duration=timedelta(days=9), tx_bytes_n=10 ** 12, rx_bytes_n=10 ** 12,
            tx_pack_n=10 ** 9, rx_pack_n=10 ** 9, image_typ='Y' * 40)
        mh = mock.Mock(conn_hist_older=lambda b, n: [(10 ** 9 - i, dict(big)) for i in range(n)])
        self.core.get_mh = lambda: mh
        got = mp._conn_hist_page(self.core, 0, mp.HIST_PAGE_MAX)
        self.assertLessEqual(len(wire.dumps(got).encode('utf-8')), RESULT_MAX_BYTES)
        self.assertGreater(len(got['entries']), 0)

    def test_viewer_refused_and_no_database(self):
        viewer = LocalClient(self.core, role='viewer')
        with self.assertRaises(Exception):
            viewer.query('mh.conn_hist_page')
        self.core.get_mh = lambda: mock.Mock(spec=[])
        self.assertEqual(self.page(), {'entries': [], 'next': None, 'more': False})


if __name__ == '__main__':
    unittest.main()
