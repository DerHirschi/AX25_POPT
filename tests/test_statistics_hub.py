"""Statistics hub, provider interface, data types, periods and CSV export (core/statistics, S3)."""
import io
import json
import threading
import time
import unittest
from datetime import datetime
from unittest.mock import patch

from core.statistics import hub as hub_mod
from core.statistics.hub import StatisticsHub
from core.statistics.periods import auto_resolution, bucket_of, bucket_starts, period
from core.statistics.provider import StatProvider
from core.statistics.types import Entity, Event, Kpi, MetricDef, Query, Series, SeriesSet, Snapshot, Table

T = datetime(2026, 12, 19, 10, 0, 0).timestamp()


class FakeProvider(StatProvider):
    id = 'fake'
    title_key = 'stat_area_fake'
    order = 50
    public = True

    def __init__(self):
        self.snap_calls = 0
        self.series_calls = 0
        self.release = threading.Event()
        self.release.set()

    def metrics(self):
        return [MetricDef('m', 'stat_m', 'count', 'counter')]

    def series(self, query):
        self.series_calls += 1
        self.release.wait(2)
        return SeriesSet(query.resolution, [query.start], [Series('m', [1.0])])

    def kpis(self, start, end):
        return [Kpi('a', 'k_a', 1.0), Kpi('b', 'k_b', 2.0, public=False)]

    def events(self, start, end, kinds=None):
        return [Event(T + 20, 'x', 'e_x'), Event(T + 5, 'y', 'e_y')]

    def entities(self, entity_type, start, end):
        return [Entity('MD1AAA', 'MD1AAA')] if entity_type == 'link' else []

    def snapshot(self):
        self.snap_calls += 1
        return Snapshot(ts=T, state={'n': self.snap_calls})


class BrokenProvider(StatProvider):
    id = 'broken'
    order = 5

    def kpis(self, start, end):
        raise RuntimeError('boom')

    def available(self):
        return False, 'stat_reason'


def _make_fake(popt_core):
    return FakeProvider()


class TestTypes(unittest.TestCase):

    def test_all_types_are_json_ready(self):
        objs = [MetricDef('m', 't'), Kpi('k', 't', 1.0), Event(T, 'k', 't', {'a': 1}),
                Snapshot(T, [Kpi('k', 't', None)], [Table('x', [[1, 'a']])], {'s': [1, 2]}),
                SeriesSet('hour', [T], [Series('m', [None, 2.0])], [0.5]),
                Query(['m'], T, T + 60)]
        for obj in objs:
            json.dumps(obj.to_dict())


class TestHubProviders(unittest.TestCase):

    def setUp(self):
        self.hub = StatisticsHub(factories=[])
        self.fake = FakeProvider()
        self.hub.register(self.fake)
        self.hub.register(BrokenProvider())
        quiet = patch.object(hub_mod, 'logger')
        self.log = quiet.start()
        self.addCleanup(quiet.stop)
        self.addCleanup(self.hub.stop, 1.0)

    def test_providers_sorted_with_availability(self):
        self.assertEqual([(p['id'], p['available'], p['reason']) for p in self.hub.providers()],
                         [('broken', False, 'stat_reason'), ('fake', True, '')])

    def test_factory_paths_are_loaded_lazily(self):
        hub = StatisticsHub(factories=[f'{__name__}:_make_fake', 'no.such.module:make'])
        self.assertEqual(hub._providers, {})
        with patch.object(hub_mod, 'logger'):
            self.assertEqual([p['id'] for p in hub.providers()], ['fake'])
        self.assertIn('no.such.module:make', hub._failed)

    def test_describe(self):
        desc = self.hub.describe('fake')
        self.assertEqual(desc['metrics'][0]['id'], 'm')
        json.dumps(desc)
        self.assertIsNone(self.hub.describe('nope'))

    def test_provider_error_is_caught(self):
        self.assertIsNone(self.hub._call(BrokenProvider(), 'kpis', 0, 1))
        self.assertTrue(self.log.log.called)

    def test_kpis_skip_unavailable_and_filter_public(self):
        self.assertEqual([(pid, k.id) for pid, k in self.hub.kpis(T, T + 60)], [('fake', 'a'), ('fake', 'b')])
        self.assertEqual([k.id for _, k in self.hub.kpis(T, T + 60, public_only=True)], ['a'])

    def test_events_merged_oldest_first(self):
        self.assertEqual([e.kind for _, e in self.hub.events(T, T + 60)], ['y', 'x'])

    def test_events_of_one_provider_and_entities_job(self):
        self.assertEqual(len(self.hub.events(T, T + 60, provider_id='fake')), 2)
        self.assertEqual(self.hub.events(T, T + 60, provider_id='other'), [])
        self.assertEqual(len(self.hub.run_job('events', 'fake', {'start': T, 'end': T + 60})), 2)
        self.assertEqual(len(self.hub.run_job('events', '', {'start': T, 'end': T + 60})), 2)   # '' = all
        ents = self.hub.run_job('entities', 'fake', {'entity_type': 'link', 'start': T, 'end': T + 60})
        self.assertEqual([e.id for e in ents], ['MD1AAA'])

    def test_snapshot_buffer(self):
        self.assertEqual(self.hub.snapshot('fake', max_age=60).state, {'n': 1})
        self.assertEqual(self.hub.snapshot('fake', max_age=60).state, {'n': 1})
        self.assertEqual(self.hub.snapshot('fake', max_age=0).state, {'n': 2})
        self.assertIsNone(self.hub.snapshot('nope'))

    def test_series_resolves_auto(self):
        res = self.hub.series('fake', Query(['m'], T, T + 3600))
        self.assertEqual(res.resolution, 'minute')
        res = self.hub.series('fake', Query(['m'], T, T + 90 * 86400))
        self.assertEqual(res.resolution, 'day')

    def test_cached_returns_at_once_and_refreshes_in_thread(self):
        done = threading.Event()
        got = []
        self.fake.release.clear()
        query = Query(['m'], T, T + 3600, resolution='hour')
        started = time.monotonic()
        first = self.hub.cached('series', 'fake', callback=lambda r: (got.append(r), done.set()), query=query)
        self.assertIsNone(first)
        self.assertLess(time.monotonic() - started, 0.5)                    # did not wait for the provider
        self.hub.cached('series', 'fake', query=query)                       # same key: not queued twice
        self.fake.release.set()
        self.assertTrue(done.wait(2))
        self.assertEqual(got[0].resolution, 'hour')
        self.assertEqual(self.hub.cached('series', 'fake', query=query).resolution, 'hour')
        self.assertEqual(self.fake.series_calls, 1)
        self.assertEqual(self.hub._thread.name, 'StatisticsHub')

    def test_lookup_says_whether_a_callback_follows(self):
        done = threading.Event()
        got = []
        self.fake.release.clear()
        query = Query(['m'], T, T + 3600, resolution='hour')
        result, queued = self.hub.lookup('series', 'fake', callback=lambda r: (got.append(r), done.set()),
                                         query=query)
        self.assertIsNone(result)
        self.assertTrue(queued)
        self.assertTrue(self.hub.lookup('series', 'fake', query=query)[1])         # still running: queued
        self.fake.release.set()
        self.assertTrue(done.wait(2))
        result, queued = self.hub.lookup('series', 'fake', callback=got.append, query=query)
        self.assertEqual(result.resolution, 'hour')
        self.assertFalse(queued)                                                    # fresh: no callback
        time.sleep(0.1)
        self.assertEqual(len(got), 1)
        result, queued = self.hub.lookup('series', 'fake', max_age=0.0, query=query)  # too old: refresh
        self.assertEqual(result.resolution, 'hour')
        self.assertTrue(queued)

    def test_lookup_failed_provider_answers_none(self):
        done = threading.Event()
        got = []
        result, queued = self.hub.lookup('table', 'broken', callback=lambda r: (got.append(r), done.set()),
                                         table_id='t', start=T, end=T + 60)     # no such table: job fails
        self.assertTrue(queued)
        self.assertTrue(done.wait(2))
        self.assertEqual(got, [None])

    def test_same_request_twice_every_caller_answered(self):
        got = []
        both = threading.Event()

        def cb(name):
            def call(result):
                got.append((name, result.resolution))
                if len(got) == 2:
                    both.set()
            return call
        self.fake.release.clear()
        query = Query(['m'], T, T + 3600, resolution='hour')
        self.hub.cached('series', 'fake', callback=cb('pie'), query=query)
        self.hub.cached('series', 'fake', callback=cb('table'), query=query)     # queued once, answered twice
        self.fake.release.set()
        self.assertTrue(both.wait(2))
        self.assertEqual(sorted(got), [('pie', 'hour'), ('table', 'hour')])
        self.assertEqual(self.fake.series_calls, 1)
        self.assertEqual(self.hub._queued, {})

    def test_thread_registered_at_core_thread_manager(self):
        started = []

        class TM:
            def add_thread(self, thread):
                started.append(thread.name)
                thread.start()
                return True

        class Core:
            thread_manager = TM()

        hub = StatisticsHub(Core(), factories=[])
        hub.start()
        self.assertEqual(started, ['StatisticsHub'])
        self.assertTrue(hub.stop(1.0))

    def test_stop_returns_within_timeout(self):
        self.hub.start()
        started = time.monotonic()
        self.assertTrue(self.hub.stop(1.0))
        self.assertLess(time.monotonic() - started, 1.0)


class TestPeriods(unittest.TestCase):

    def test_period(self):
        start, end = period('24h', now=T)
        self.assertEqual(end, T)
        self.assertEqual(datetime.fromtimestamp(start), datetime(2026, 12, 18, 10, 0, 0))
        with self.assertRaises(ValueError):
            period('2h', now=T)

    def test_auto_resolution(self):
        self.assertEqual(auto_resolution(T, T + 86400), 'minute')
        self.assertEqual(auto_resolution(T, T + 7 * 86400), 'hour')
        self.assertEqual(auto_resolution(T, T + 365 * 86400), 'day')
        # minute data younger than the period start, hour data exists -> hour
        self.assertEqual(auto_resolution(T, T + 86400, {'minute': T + 3600, 'hour': T - 86400}), 'hour')
        # in-memory ring younger than the period (same oldest hour for hour and day): hourly, not day bars
        ring = {'minute': T + 86400, 'hour': T + 20 * 3600, 'day': T + 20 * 3600}
        self.assertEqual(auto_resolution(T, T + 86400, ring), 'hour')
        self.assertEqual(auto_resolution(T, T + 7 * 86400, ring), 'hour')
        # hour data younger, day data older (compacted tables) -> day
        self.assertEqual(auto_resolution(T, T + 7 * 86400, {'hour': T + 86400, 'day': T - 86400}), 'day')

    def test_buckets(self):
        self.assertEqual(len(bucket_starts(T, T + 3 * 3600, 'hour')), 3)
        self.assertEqual(len(bucket_starts(T + 1800, T + 3 * 3600, 'hour')), 3)       # first bucket overlaps
        self.assertEqual(bucket_of(datetime(2026, 12, 19, 10, 59, 59), 'hour'), T)
        days = bucket_starts(T, T + 3 * 86400, 'day')
        self.assertEqual([datetime.fromtimestamp(d).hour for d in days], [0, 0, 0, 0])


class TestCsv(unittest.TestCase):

    def setUp(self):
        self.data = SeriesSet('hour', [T, T + 3600], [Series('frames', [1.5, None], entity_id='0')])

    def test_rfc4180(self):
        buf = io.StringIO(newline='')
        self.assertEqual(StatisticsHub.export_csv(buf, self.data), 2)
        self.assertEqual(buf.getvalue(), 'time,frames [0]\r\n2026-12-19 10:00:00,1.5\r\n2026-12-19 11:00:00,\r\n')

    def test_excel_de(self):
        buf = io.StringIO(newline='')
        StatisticsHub.export_csv(buf, self.data, dialect='excel_de', labels={'frames': 'Frames; alle'})
        self.assertEqual(buf.getvalue(), '﻿time;"Frames; alle [0]"\r\n2026-12-19 10:00:00;1,5\r\n'
                                         '2026-12-19 11:00:00;\r\n')

    def test_formula_text_is_defused(self):
        buf = io.StringIO(newline='')
        rows = [['=cmd|x', 1], ['+MD1AAA', -5], ['-1', 2.5], ['@sum', None], ['\tx', 0], ['\rx', 0], ['MD1AAA', 3]]
        StatisticsHub.export_csv(buf, Table('t', rows))
        lines = buf.getvalue().split('\r\n')
        self.assertEqual(lines[0], "'=cmd|x,1")
        self.assertEqual(lines[1], "'+MD1AAA,-5")                         # negative numbers stay numbers
        self.assertEqual(lines[2], "'-1,2.5")                             # text that looks negative is text
        self.assertEqual(lines[3], "'@sum,")
        self.assertEqual(lines[4], "'\tx,0")
        self.assertTrue(lines[5].startswith('"\'\rx"'))
        self.assertEqual(lines[6], 'MD1AAA,3')
        buf = io.StringIO(newline='')
        StatisticsHub.export_csv(buf, SeriesSet('hour', [T], [Series('=x', [-1.5], entity_id='0')]), dialect='excel_de')
        self.assertEqual(buf.getvalue(), "\ufefftime;'=x [0]\r\n2026-12-19 10:00:00;-1,5\r\n")

    def test_table_and_unknown_dialect(self):
        buf = io.StringIO(newline='')
        StatisticsHub.export_csv(buf, Table('t', [['I', 3, 2.0]], total=['', 3, None]),
                                 labels={'__columns__': ['type', 'count', 'x']})
        self.assertEqual(buf.getvalue(), 'type,count,x\r\nI,3,2\r\n')      # WEB-76: no unlabelled total line
        with self.assertRaises(ValueError):
            StatisticsHub.export_csv(io.StringIO(), self.data, dialect='xls')


if __name__ == '__main__':
    unittest.main()
