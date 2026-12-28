""" TW-P147-5 (R75/R76): stats.cached to a net client stays below net_fit() - a series too big comes one resolution coarser, a long
list is cut and continued with offset, anything else too big is a clean refusal. A local client gets everything.
Fake hub, invented values. """
import threading
import unittest

import core.statistics.stats_ui_port as su
from core.statistics.types import Entity, Series, SeriesSet
from test_ui_port_s2_facade import cid, fake_core

POINTS = {'minute': 1440, 'hour': 24, 'day': 1}


class BigHub:
    def __init__(self, n_series=0, n_entities=0, waiting=()):
        self.n_series, self.n_entities, self.waiting = n_series, n_entities, set(waiting)
        self.asked, self._results = [], {}

    def _cache_key(self, kind, provider, args):
        return repr((kind, provider, sorted((k, repr(v)) for k, v in args.items())))

    def lookup(self, kind, provider, callback=None, max_age=30.0, **args):
        res = args['query'].resolution if kind == 'series' else ''
        self.asked.append((kind, res))
        if res in self.waiting:
            return None, True
        key = self._cache_key(kind, provider, args)
        if key not in self._results:                # the hub keeps one object per cached result
            self._results[key] = self._make(kind, res)
        return self._results[key], False

    def _make(self, kind, res):
        if kind == 'series':
            n = POINTS[res]
            return SeriesSet(res, [float(i) for i in range(n)],
                             [Series('frames', [12345.5] * n, entity_id=f'port{i}') for i in range(self.n_series)])
        if kind == 'entities':
            return [Entity(f'MD{i % 10}X{i:05d}', f'MD{i % 10}X{i:05d} Musterstadt') for i in range(self.n_entities)]
        return {'events': [], 'notices': ['x' * 300000], 'since': {}}     # audit: nothing to cut


SERIES = {'query': {'metric_ids': ['frames'], 'start': 0.0, 'end': 86400.0, 'resolution': 'minute',
                    'entity_ids': None}}


class FitTest(unittest.TestCase):
    def setUp(self):
        self.core = fake_core()
        self.addCleanup(self.core.ui_jobs.stop, 2.0)
        self.core.ui_tasker_thread = threading.current_thread()

    def ask(self, hub, origin='net', **args):
        self.core.get_statistics = lambda: hub
        return su._cached(self.core, max_age=30.0, client=cid(self.core, origin, 'operator'),
                          **dict({'provider': '', 'args': {}, 'offset': 0}, **args))

    def test_small_unchanged(self):
        got = self.ask(BigHub(n_series=2), kind='series', provider='ports', args=SERIES)
        self.assertEqual(got['value']['resolution'], 'minute')
        self.assertNotIn('coarsened_from', got['value'])
        self.assertNotIn('more', got)

    def test_big_series_coarser(self):
        for factor in (1, 10, 20, 50):          # 8 ports at x1, a day at minute resolution
            with self.subTest(factor=factor):
                hub = BigHub(n_series=8 * factor)
                got = self.ask(hub, kind='series', provider='ports', args=SERIES)
                self.assertLessEqual(su.wire_bytes(got['value']), su.net_fit())
                self.assertEqual(len(got['value']['series']), 8 * factor)
                if su.wire_bytes(su.to_plain(hub._make('series', 'minute'))) > su.net_fit():
                    self.assertEqual(got['value']['resolution'], 'hour')
                    self.assertEqual(got['value']['coarsened_from'], 'minute')

    def test_coarser_pending(self):
        hub = BigHub(n_series=400, waiting={'hour'})
        got = self.ask(hub, kind='series', provider='ports', args=SERIES)
        self.assertEqual(got, {'value': None, 'pending': True})
        self.assertEqual(hub.asked, [('series', 'minute'), ('series', 'hour')])

    def test_entities_pages(self):
        for factor in (1, 10, 20, 50):          # 2000 stations at x1
            with self.subTest(factor=factor):
                hub, seen, offset = BigHub(n_entities=2000 * factor), [], 0
                while True:
                    got = self.ask(hub, kind='entities', provider='mh', offset=offset,
                                   args={'entity_type': 'station', 'start': 0.0, 'end': 86400.0})
                    self.assertLessEqual(su.wire_bytes(got['value']), su.net_fit())
                    seen += [e['id'] for e in got['value']]
                    if 'more' not in got:
                        break
                    self.assertEqual(got['more']['total'], 2000 * factor)
                    offset = got['more']['offset']
                self.assertEqual(len(seen), 2000 * factor)
                self.assertEqual(len(set(seen)), 2000 * factor)

    def test_local_gets_everything(self):
        got = self.ask(BigHub(n_entities=20000), origin='local', kind='entities', provider='mh',
                       args={'entity_type': 'station', 'start': 0.0, 'end': 86400.0})
        self.assertEqual(len(got['value']), 20000)
        self.assertNotIn('more', got)

    def test_table_pages_keep_rows_total(self):
        rows = [[f'MD{i % 9 + 1}X{i:05d}', 'PORT1', 1.8e9 - i] for i in range(20000)]
        table = {'id': 'routes', 'rows': rows}
        seen, offset = [], 0
        while True:
            part, more = su.net_cut(table, offset)
            self.assertLessEqual(su.wire_bytes(part), su.net_fit())
            self.assertEqual(part['rows_total'], 20000)
            seen += part['rows']
            if more is None:
                break
            offset = more['offset']
        self.assertEqual(seen, rows)

    def test_one_entry_too_big_refused(self):
        with self.assertRaises(Exception):
            su.net_cut(['x' * 300000, 'y'])

    def test_too_big_without_list_refused(self):
        with self.assertRaises(Exception) as ctx:
            self.ask(BigHub(), kind='audit', provider='', args={'start': 0.0, 'end': 1.0})
        self.assertIn('too large', str(ctx.exception))

    def test_offset_range(self):
        with self.assertRaises(Exception):
            self.ask(BigHub(n_entities=3), kind='entities', provider='mh', offset=-1,
                     args={'entity_type': 'station', 'start': 0.0, 'end': 1.0})

    def test_memo_per_result(self):
        hub = BigHub(n_entities=10)
        value = hub.lookup('entities', 'mh', entity_type='station', start=0.0, end=1.0)[0]
        a = su.plain_sized(value)
        self.assertIs(su.plain_sized(value)[0], a[0])


if __name__ == '__main__':
    unittest.main()
