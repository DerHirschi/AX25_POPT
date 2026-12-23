"""
Statistics provider 'calls' (R41 S5 / D2): the call audit from net_seen_day through net_seen_call.
Fake DB for the rules, then the real SQLite path (make_memory_db). Invented calls MD<n>xxx only.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import calendar
import time
import unittest
from datetime import datetime
from unittest import mock

from cfg.string_tab import STR_TABLE
from core.net_inventory import calls_provider as cp
from core.statistics.hub import DEFAULT_PROVIDERS
from core.statistics.periods import bucket_of
from core.statistics.types import Query

DAY0 = '2026-12-20'
T0 = calendar.timegm(time.strptime(DAY0, '%Y-%m-%d')) + 3600          # 01:00 UTC on DAY0
DAY_S = 86400


def row(call, day, src, port_id=-1, n=1, frames=None, first=None, last=None):
    base = calendar.timegm(time.strptime(day, '%Y-%m-%d'))
    return dict(day=day, callsign=call, src=src, port_id=port_id, n=n, first_ts=first or base + 100,
                last_ts=last or base + 200, frames=frames, bytes=None)


class FakeDB:
    def __init__(self, rows=(), boom=False):
        self.rows = list(rows)
        self.boom = boom
        self.calls = []

    def net_seen_call(self, call, since=None, base=False, now=None):
        self.calls.append((call, since, base))
        if self.boom:
            raise RuntimeError('db gone')
        return [r for r in self.rows
                if (r['callsign'].split('-')[0] == call if base else r['callsign'] == call)]


def provider(db):
    return cp.CallsStatProvider(get_db=lambda: db, clock=lambda: T0 + 5 * DAY_S)


def day_bucket(day):
    return bucket_of(datetime.fromtimestamp(calendar.timegm(time.strptime(day, '%Y-%m-%d')) + DAY_S // 2), 'day')


class DescribeTest(unittest.TestCase):

    def test_registered_and_sysop_only(self):
        self.assertIn('core.net_inventory.calls_provider:make', DEFAULT_PROVIDERS)
        prov = provider(FakeDB())
        self.assertFalse(prov.public)
        self.assertTrue(all(not m.public for m in prov.metrics()))
        self.assertTrue(all(not t.public for t in prov.tables()))
        d = prov.describe()
        self.assertEqual((d['id'], d['area']), ('calls', 'calls'))        # not in the statistics window

    def test_texts(self):
        keys = {cp.CallsStatProvider.title_key, 'stat_calls_no_db'} | {cp.src_key(s) for s in cp.SOURCES}
        prov = provider(FakeDB())
        for t in prov.tables():
            keys |= {t.title_key} | {c.title_key for c in t.columns}
        for v in prov.views():
            keys |= {v.title_key} | {p.title_key for p in v.panels}
        for key in keys:
            with self.subTest(key=key):
                self.assertEqual(len(STR_TABLE[key]), 11)
        for src in cp.SOURCES:
            self.assertLessEqual(len(src), 12)                          # cli_label

    def test_available(self):
        self.assertEqual(provider(FakeDB()).available(), (True, ''))
        self.assertEqual(provider(None).available(), (False, 'stat_calls_no_db'))
        self.assertEqual(provider(object()).available(), (False, 'stat_calls_no_db'))
        self.assertEqual(provider(None).coverage(), {})

    def test_make(self):
        self.assertIsNone(cp.make(None))
        core = mock.Mock(spec=['get_database'])
        core.get_database.return_value = FakeDB()
        self.assertIsInstance(cp.make(core), cp.CallsStatProvider)


class DataTest(unittest.TestCase):

    def setUp(self):
        self.db = FakeDB([
            row('MD1ABC', DAY0, 'MH', 1, n=3, frames=10),
            row('MD1ABC', DAY0, 'MH', 2, n=1, frames=2),
            row('MD1ABC-7', '2026-12-21', 'ARF', -1, n=2),
            row('MD1ABC', '2026-12-21', 'AIS', -1, n=5),
            row('MD1ABC', '2026-12-22', 'NR', -1, n=1),
            row('MD2XYZ', DAY0, 'MH', 1, n=9),
        ])
        self.prov = provider(self.db)
        self.start, self.end = T0 - 2 * DAY_S, T0 + 4 * DAY_S

    def test_base_call_takes_every_ssid(self):
        q = Query(['win_MH', 'win_ARF', 'win_AIS', 'win_NR', 'frames'], self.start, self.end, 'day', ['md1abc'])
        res = self.prov.series(q)
        self.assertEqual(res.resolution, 'day')
        self.assertEqual(self.db.calls[0][0], 'MD1ABC')
        self.assertTrue(self.db.calls[0][2])                              # base
        vals = {s.metric_id: s.values for s in res.series}
        self.assertEqual({s.entity_id for s in res.series}, {'MD1ABC'})
        i = res.buckets.index(day_bucket(DAY0))
        self.assertEqual(vals['win_MH'][i], 4)
        self.assertEqual(vals['frames'][i], 12)
        j = res.buckets.index(day_bucket('2026-12-21'))
        self.assertEqual((vals['win_ARF'][j], vals['win_AIS'][j]), (2, 5))
        self.assertIsNone(vals['win_MH'][j])
        self.assertEqual(sum(v or 0 for v in vals['win_NR']), 1)

    def test_exact_ssid(self):
        res = self.prov.series(Query(['win_ARF', 'win_MH'], self.start, self.end, 'day', ['MD1ABC-7']))
        self.assertEqual(self.db.calls[0][0], 'MD1ABC-7')
        self.assertFalse(self.db.calls[0][2])
        self.assertEqual([s.metric_id for s in res.series], ['win_ARF'])

    def test_only_wanted_metrics(self):
        res = self.prov.series(Query(['win_NR'], self.start, self.end, 'day', ['MD1ABC']))
        self.assertEqual([s.metric_id for s in res.series], ['win_NR'])

    def test_no_call_no_db_query(self):
        for ids in (None, [], ['', ' ', 'X' * 20, 'MD1 ABC']):
            res = self.prov.series(Query(['win_MH'], self.start, self.end, 'day', ids))
            self.assertEqual(res.series, [])
            self.assertIsNone(self.prov.table(cp.TABLE_PORTS, self.start, self.end, ids).rows or None)
        self.assertEqual(self.db.calls, [])

    def test_hour_resolution_not_offered(self):
        self.assertIsNone(self.prov.series(Query(['win_MH'], self.start, self.end, 'hour', ['MD1ABC'])))
        self.assertEqual(self.prov.series(Query(['win_MH'], self.start, self.end, 'auto', ['MD1ABC'])).resolution,
                         'day')

    def test_at_most_max_calls(self):
        ids = [f'MD{i}AAA' for i in range(cp.MAX_CALLS + 5)] + ['MD0AAA']
        self.prov.table(cp.TABLE_PORTS, self.start, self.end, ids)
        self.assertEqual(len(self.db.calls), cp.MAX_CALLS)

    def test_table_ports_sources(self):
        tab = self.prov.table(cp.TABLE_PORTS, self.start, self.end, ['MD1ABC'])
        by = {(r[0], r[1]): r for r in tab.rows}
        self.assertEqual(set(by), {(cp.src_key('MH'), '1'), (cp.src_key('MH'), '2'), (cp.src_key('ARF'), ''),
                                   (cp.src_key('AIS'), ''), (cp.src_key('NR'), '')})
        mh1 = by[(cp.src_key('MH'), '1')]
        self.assertEqual(mh1[4:], [1, 3, 10])                               # days, windows, frames
        self.assertIsNone(by[(cp.src_key('AIS'), '')][6])                    # no frames counted
        self.assertEqual(tab.rows[0][0], cp.src_key('NR'))                  # newest last first
        self.assertEqual(len(self.prov.table(cp.TABLE_PORTS, self.start, self.end, ['MD1ABC'], limit=2).rows), 2)
        self.assertIsNone(self.prov.table('nope', self.start, self.end, ['MD1ABC']))

    def test_table_respects_start(self):
        start = calendar.timegm(time.strptime('2026-12-22', '%Y-%m-%d'))
        tab = self.prov.table(cp.TABLE_PORTS, start, self.end, ['MD1ABC'])
        self.assertEqual([r[0] for r in tab.rows], [cp.src_key('NR')])

    def test_db_error_is_no_data(self):
        prov = provider(FakeDB(boom=True))
        with mock.patch.object(cp, 'log_source_error') as log:
            res = prov.series(Query(['win_MH'], self.start, self.end, 'day', ['MD1ABC']))
            tab = prov.table(cp.TABLE_PORTS, self.start, self.end, ['MD1ABC'])
        self.assertEqual((res.series, tab.rows), ([], []))
        self.assertEqual(log.call_count, 2)

    def test_bad_rows_skipped(self):
        prov = provider(FakeDB([dict(row('MD1ABC', DAY0, 'MH'), day='kaputt'), row('MD1ABC', DAY0, 'MH', n=None)]))
        res = prov.series(Query(['win_MH'], self.start, self.end, 'day', ['MD1ABC']))
        self.assertEqual(res.series, [])


class SQLiteTest(unittest.TestCase):
    """ the real way: inventory rows in SQLite, read by the provider """

    def test_end_to_end(self):
        from db_fixtures import make_memory_db
        db = make_memory_db(with_data=False)
        db.net_seen_day_add([row('MD1ABC', DAY0, 'MH', 1, n=2), row('MD1ABC-7', '2026-12-21', 'AIS', -1, n=4),
                             row('MD2XYZ', DAY0, 'MH', 1)])
        prov = cp.CallsStatProvider(get_db=lambda: db, clock=lambda: T0)
        self.assertEqual(prov.available(), (True, ''))
        res = prov.series(Query(['win_MH', 'win_AIS'], T0 - DAY_S, T0 + 3 * DAY_S, 'day', ['MD1ABC']))
        self.assertEqual({s.metric_id: sum(v or 0 for v in s.values) for s in res.series}, {'win_MH': 2, 'win_AIS': 4})
        tab = prov.table(cp.TABLE_PORTS, T0 - DAY_S, T0 + 3 * DAY_S, ['MD1ABC-7'])
        self.assertEqual([(r[0], r[1], r[5]) for r in tab.rows], [(cp.src_key('AIS'), '', 4)])


if __name__ == '__main__':
    unittest.main()
