"""
Route audit R2 (PRIO 73, planung/ROUTEN_AUDIT/PLAN.md): route counter E1 in MyHeard (path_stats, at most 8 paths
per station, saved with the MH pickle, old pickles without it), provider ax25_routes with E1 (heard time per path,
detail, events 'path_new'/'path_direct') and a measurement of one year of connect history (100 000 rows; the
plan's 2 s need the GROUP BY query E5 of DEV-DB, until then the time is only printed).
All calls are invented.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import pickle
import time
import unittest
from datetime import datetime, timedelta

from ax25.ax25_util import ax25MHList
from ax25.ax25_util.ax25MHList import MH_PATHS_PER_CALL, MyHeard, count_path
from core.statistics.ax25_routes_provider import Ax25RoutesProvider, route_id
from test_mh_statistics import _MHTestCase, _frame

T0 = datetime(2026, 12, 20, 10, 0, 0)


class TestCountPath(unittest.TestCase):
    def test_counts_first_last_frames(self):
        ent = MyHeard()
        count_path(ent, 'MD9DIG', T0)
        count_path(ent, 'MD9DIG', T0 + timedelta(minutes=5))
        count_path(ent, '', T0 + timedelta(minutes=6))
        self.assertEqual(ent.path_stats, {'MD9DIG': [T0, T0 + timedelta(minutes=5), 2],
                                          '': [T0 + timedelta(minutes=6)] * 2 + [1]})

    def test_at_most_eight_paths_heard_longest_ago_goes(self):
        ent = MyHeard()
        for n in range(MH_PATHS_PER_CALL):
            count_path(ent, f'MD{n}DIG', T0 + timedelta(minutes=n))
        count_path(ent, 'MD0DIG', T0 + timedelta(hours=1))        # heard again: MD1DIG is now the oldest
        count_path(ent, 'MD9DIG', T0 + timedelta(hours=2))
        self.assertEqual(len(ent.path_stats), MH_PATHS_PER_CALL)
        self.assertNotIn('MD1DIG', ent.path_stats)
        self.assertIn('MD0DIG', ent.path_stats)

    def test_own_container_and_broken_value_repaired(self):
        a, b = MyHeard(), MyHeard()
        self.assertIsNot(a.path_stats, b.path_stats)
        self.assertIsNot(a.path_stats, MyHeard.path_stats)
        a.path_stats = None
        count_path(a, '', T0)
        self.assertEqual(a.path_stats, {'': [T0, T0, 1]})


class TestMHPathStats(_MHTestCase):
    def test_frames_counted_per_path(self):
        self._feed(_frame('MD1AAA', rx_time=T0))
        self._feed(_frame('MD1AAA', vias=[('MD9DIG', True)], rx_time=T0 + timedelta(minutes=1)))
        self._feed(_frame('MD1AAA', vias=[('MD9DIG', True)], rx_time=T0 + timedelta(minutes=2)))
        self._feed(_frame('MD1AAA', vias=[('MD9DIG', True), ('MD8DIG', False)], rx_time=T0 + timedelta(minutes=3)))
        stats = self.mh.path_stats()
        self.assertEqual(stats[(0, 'MD1AAA')], {'': (T0, T0, 1),
                                                'MD9DIG': (T0 + timedelta(minutes=1), T0 + timedelta(minutes=3), 3)})
        self.assertEqual(stats[(0, 'MD9DIG')][''][2], 3)     # the digi itself: heard direct

    def test_copy_for_other_threads(self):
        self._feed(_frame('MD1AAA', rx_time=T0))
        stats = self.mh.path_stats()
        stats[(0, 'MD1AAA')][''] = None
        self.assertEqual(self.mh.path_stats()[(0, 'MD1AAA')][''], (T0, T0, 1))

    def test_saved_and_loaded(self):
        self._feed(_frame('MD1AAA', vias=[('MD9DIG', True)], rx_time=T0))
        self.mh.save_mh_data()
        again = type(self.mh)(self.mh._port_handler)
        self.assertEqual(again.path_stats()[(0, 'MD1AAA')], {'MD9DIG': (T0, T0, 1)})

    def test_old_pickle_without_path_stats(self):
        for call in ('MD1AAA', 'MD2BBB'):
            self._feed(_frame(call, rx_time=T0))
        self.mh.save_mh_data()
        with open(self.mh_file, 'rb') as inp:
            data = pickle.load(inp)
        for port_db in data.values():
            for ent in port_db.values():
                ent.pop('path_stats', None)
        with open(self.mh_file, 'wb') as out:
            pickle.dump(data, out)
        old = type(self.mh)(self.mh._port_handler)
        self.assertEqual(old.path_stats(), {})
        a, b = (old.MH_db[0][c] for c in ('MD1AAA', 'MD2BBB'))
        self.assertIsNot(a.path_stats, b.path_stats)
        with old._lock:
            old.process_frame(dict(port_id=0, primary_port_id=-1, ax_frame=_frame('MD1AAA', rx_time=T0)))
        self.assertEqual(old.path_stats(), {(0, 'MD1AAA'): {'': (T0, T0, 1)}})


def _ts(dt):
    return dt.timestamp()


class FakeMH:
    """ MH with E1: MD1AAA heard direct first, later via MD9DIG and MD8DIG (heard order MD8DIG,MD9DIG) """
    def __init__(self, stats=None, conns=()):
        self.MH_db = {}
        self._stats = stats if stats is not None else {
            (1, 'MD1AAA'): {'': (T0, T0 + timedelta(hours=1), 40),
                            'MD8DIG,MD9DIG': (T0 + timedelta(hours=2), T0 + timedelta(hours=3), 7)},
            (1, 'MD2BBB'): {'MD9DIG': (T0, T0 + timedelta(hours=1), 3),
                            '': (T0 + timedelta(hours=4), T0 + timedelta(hours=5), 2)}}
        self._conns = list(conns)

    def path_stats(self):
        return self._stats

    def get_conn_hist_range(self, since, until):
        return [c for c in self._conns if since <= c['time'] < until]


class TestProviderWithE1(unittest.TestCase):
    def setUp(self):
        self.prov = Ax25RoutesProvider(get_mh=FakeMH)
        self.start, self.end = _ts(T0 - timedelta(days=1)), _ts(T0 + timedelta(days=1))

    def test_routes_from_counter(self):
        rows = {r[0]: r for r in self.prov.routes(self.start, self.end).rows}
        rid = route_id(1, 'MD1AAA', ['MD9DIG', 'MD8DIG'])        # turned round: from us to the station
        self.assertIn(rid, rows)
        self.assertEqual(rows[rid][5], _ts(T0 + timedelta(hours=3)))
        self.assertEqual(rows[route_id(1, 'MD1AAA', [])][5], _ts(T0 + timedelta(hours=1)))
        self.assertEqual(len(rows), 4)

    def test_detail_first_heard_and_frames(self):
        detail = self.prov.route_detail(route_id(1, 'MD1AAA', ['MD9DIG', 'MD8DIG']), self.start, self.end)
        self.assertEqual(detail['facts']['frames'], 7)
        self.assertEqual(detail['facts']['first_heard'], _ts(T0 + timedelta(hours=2)))
        self.assertEqual([r[1] for r in detail['rows']], ['ra_d_path_first', 'ra_d_heard_n'])
        self.assertEqual(detail['rows'][1][2], {'n': 7})

    def test_events_new_and_direct(self):
        evs = self.prov.events(self.start, self.end)
        self.assertEqual([(e.kind, e.entity_id, e.args['path']) for e in evs],
                         [('path_new', 'MD1AAA', 'MD9DIG>MD8DIG'), ('path_direct', 'MD2BBB', '')])
        self.assertEqual(evs[0].ts, _ts(T0 + timedelta(hours=2)))
        self.assertEqual(evs[0].title_key, 'ra_e_path_new')

    def test_events_range_and_kinds(self):
        self.assertEqual(self.prov.events(_ts(T0 + timedelta(hours=3)), self.end)[0].kind, 'path_direct')
        self.assertEqual(len(self.prov.events(_ts(T0 + timedelta(hours=5)), self.end)), 0)
        self.assertEqual([e.kind for e in self.prov.events(self.start, self.end, kinds=['path_direct'])],
                         ['path_direct'])
        self.assertEqual(self.prov.events(self.start, self.end, kinds=['other']), [])

    def test_event_texts(self):
        from cfg.string_tab_stat import STR_TABLE_STAT
        for key in ('ra_e_path_new', 'ra_e_path_direct', 'ra_d_heard_n', 'ra_d_path_first'):
            texts = STR_TABLE_STAT[key]
            self.assertEqual(len(texts), 11, key)
            for text in texts:
                text.format(target='MD1AAA', path='MD9DIG', n=3)

    def test_without_counter_and_broken_counter(self):
        class Old(FakeMH):
            path_stats = None
        prov = Ax25RoutesProvider(get_mh=Old)
        self.assertEqual(prov.events(self.start, self.end), [])
        self.assertEqual(prov.routes(self.start, self.end).rows, [])

        class Broken(FakeMH):
            def path_stats(self):
                raise RuntimeError('gone')
        with self.assertLogs('PoPT', 'WARNING'):
            self.assertEqual(Ax25RoutesProvider(get_mh=Broken).events(self.start, self.end), [])


def _conn(when, call='MD1AAA', via=('MD9DIG',), disco=False, dur=0, data=0, port_id=1, inter=False):
    return dict(time=when, from_call=call, via=list(via), disco=disco, duration=timedelta(seconds=dur),
                rx_bytes_n=data, tx_bytes_n=0, port_id=port_id, ch_id=1, inter_connect=inter, conn_incoming=False)


class FakeDB:
    def __init__(self, rows=(), fail=False):
        self.rows, self.fail, self.calls = list(rows), fail, []

    def conn_hist_route_stats(self, since, until, limit=10000):
        self.calls.append((since, until, limit))
        if self.fail:
            raise RuntimeError('db gone')
        return self.rows[:limit]


class TestMHRouteStats(_MHTestCase):
    def test_none_without_db_or_without_e5(self):
        self.assertIsNone(self.mh.get_conn_hist_route_stats(T0, T0 + timedelta(days=1)))
        self.mh._conn_hist_db = object()
        self.assertIsNone(self.mh.get_conn_hist_route_stats(T0, T0 + timedelta(days=1)))

    def test_grouped_rows_plus_entries_not_stored(self):
        self.mh._conn_hist_db = FakeDB([dict(from_call='MD1AAA', own_call='MD9OWN', port_id=1, via='MD9DIG',
                                             connects=4, discos=4, ok=3, last='2026-12-20 11:00:00.000000')])
        self.mh._conn_hist_pending = [_conn(T0 + timedelta(hours=2)),
                                      _conn(T0 + timedelta(hours=2, minutes=5), disco=True, dur=300, data=10),
                                      _conn(T0 + timedelta(hours=3), inter=True),
                                      _conn(T0 - timedelta(days=9))]
        rows = self.mh.get_conn_hist_route_stats(T0, T0 + timedelta(days=1))
        self.assertEqual(rows, [dict(port_id=1, from_call='MD1AAA', via='MD9DIG', connects=5, ok=4,
                                     last=T0 + timedelta(hours=2, minutes=5))])

    def test_failing_query_and_cut(self):
        self.mh._conn_hist_db = FakeDB(fail=True)
        with self.assertLogs('PoPT', 'ERROR'):
            self.assertIsNone(self.mh.get_conn_hist_route_stats(T0, T0 + timedelta(days=1)))
        self.mh._conn_hist_db = FakeDB([dict(from_call=f'MD{n}AAA', port_id=1, via='', connects=1, ok=0,
                                             last=T0) for n in range(3)])
        with self.assertLogs('PoPT', 'INFO'):
            self.assertEqual(len(self.mh.get_conn_hist_route_stats(T0, T0 + timedelta(days=1), limit=2)), 2)


class TestProviderWithE5(unittest.TestCase):
    def setUp(self):
        self.start, self.end = _ts(T0 - timedelta(days=1)), _ts(T0 + timedelta(days=1))

    def make(self, grouped, conns=()):
        mh = FakeMH(stats={}, conns=conns)
        mh.get_conn_hist_route_stats = lambda since, until: grouped() if callable(grouped) else grouped
        mh.get_conn_hist_by_call = lambda call: [c for c in conns if c['from_call'].split('-')[0] == call.split('-')[0]]
        return Ax25RoutesProvider(get_mh=lambda: mh)

    def test_routes_from_grouped_rows(self):
        prov = self.make([dict(port_id=1, from_call='MD1AAA', via='MD9DIG,MD8DIG', connects=5, ok=7,
                               last=T0 + timedelta(hours=1))])
        row = prov.routes(self.start, self.end).rows[0]
        self.assertEqual((row[0], row[6], row[7], row[8]), (route_id(1, 'MD1AAA', ['MD9DIG', 'MD8DIG']), 5, 5, 100.0))
        self.assertEqual(row[4], _ts(T0 + timedelta(hours=1)))

    def test_fallback_without_e5_or_on_error(self):
        conns = [_conn(T0 + timedelta(hours=1)), _conn(T0 + timedelta(hours=1, minutes=1), disco=True, dur=31,
                                                        data=5)]
        for grouped in (None, self._boom):
            with self.subTest(grouped=grouped):
                prov = self.make(grouped, conns)
                if grouped is None:
                    rows = prov.routes(self.start, self.end).rows
                else:
                    with self.assertLogs('PoPT', 'WARNING'):
                        rows = prov.routes(self.start, self.end).rows
                self.assertEqual((rows[0][6], rows[0][7]), (1, 1))

    @staticmethod
    def _boom():
        raise RuntimeError('db gone')

    def test_detail_reads_one_call_only(self):
        conns = [_conn(T0 + timedelta(hours=1)), _conn(T0 + timedelta(hours=1, minutes=1), disco=True, dur=30,
                                                        data=5),
                 _conn(T0 + timedelta(hours=2), call='MD1AAA-2')]
        prov = self.make([], conns)
        detail = prov.route_detail(route_id(1, 'MD1AAA', ['MD9DIG']), self.start, self.end)
        self.assertEqual(detail['facts']['connects'], 1)
        self.assertEqual(detail['facts']['ok'], 0)                  # exactly 30 s is not more than 30 s
        self.assertEqual([r[1] for r in detail['rows']], ['ra_d_connect_out'])


class TestConnHistYear(unittest.TestCase):
    """ plan R2: one year of connect history with 100 000 rows (SQLite) read and grouped; result checked, the
    time printed (ws about 1.7-2.3 s, most of it turning rows into dicts - target < 2 s with E5) """
    ROWS = 100000

    def test_one_year_measured(self):
        from cfg.default_config import getNew_ConnHistory_struc
        from db_fixtures import make_memory_db
        db = make_memory_db(with_data=False)
        start = datetime(2026, 1, 1)
        step = timedelta(days=365) / self.ROWS
        entries = []
        for n in range(self.ROWS):
            disco = bool(n % 2)
            entries.append(getNew_ConnHistory_struc(
                ch_id=1 + n % 9, port_id=n % 3, from_call=f'MD{n % 400:03d}X', own_call='MD9OWN',
                via=[f'MD{n % 7}DIG'] if n % 4 else [], locator='', distance=0, typ='USER',
                conn_incoming=bool(n % 3), time=start + step * n, disco=disco, inter_connect=False,
                duration=timedelta(seconds=90) if disco else 0, tx_bytes_n=10, rx_bytes_n=20, tx_pack_n=1,
                rx_pack_n=1, image_typ=''))
        self.assertEqual(db.conn_hist_import(entries), self.ROWS)

        class SqlMH:
            MH_db = {}

            @staticmethod
            def get_conn_hist_range(since, until):
                return [e for _id, e in reversed(db.conn_hist_page(since=since, until=until, limit=10 ** 9))]
        prov = Ax25RoutesProvider(get_mh=lambda: SqlMH)
        begin = time.perf_counter()
        rows = prov.routes(start.timestamp(), (start + timedelta(days=366)).timestamp()).rows
        took = time.perf_counter() - begin
        self.assertEqual(sum(r[6] or 0 for r in rows), self.ROWS // 2)
        print(f'\n[R2] connect history 1 year, {self.ROWS} rows: {took:.2f} s, {len(rows)} routes')
        if callable(getattr(db, 'conn_hist_route_stats', None)):       # E5 (DEV-DB) there: the grouped way too
            SqlMH.get_conn_hist_route_stats = staticmethod(
                lambda since, until: [dict(r, last=None) for r in db.conn_hist_route_stats(since, until)])
            begin = time.perf_counter()
            grouped = prov.routes(start.timestamp(), (start + timedelta(days=366)).timestamp()).rows
            print(f'[R2] same with E5 (GROUP BY): {time.perf_counter() - begin:.2f} s, {len(grouped)} routes')
            self.assertEqual(sum(r[6] or 0 for r in grouped), self.ROWS // 2)
        routes = {(n % 3, n % 400, None if n % 4 == 0 else n % 7) for n in range(self.ROWS)}
        self.assertEqual(len(rows), len(routes))


if __name__ == '__main__':
    unittest.main()
