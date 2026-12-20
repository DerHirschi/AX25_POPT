"""Statistics provider 'routing' (core/routing/stat_provider.py): link round trip graph of
DEV-Statistik (SKIZZE_LINK_LAUFZEIT.md §4). History from a temporary data/routing folder."""
import json
import os
import shutil
import tempfile
import time
import unittest
from datetime import datetime

from core.routing.constants import rtt2qual
from core.routing.history import RoutingHistory, month_key
from core.routing.stat_provider import LINK_COLUMNS, RoutingStatProvider, make
from core.statistics.types import Query

# two local hours of one day: 10:00 and 11:00
BASE = datetime(2026, 12, 18, 10, 0).timestamp()


def _hour(t, rtt=None, rtt_h=None, link_min=None, links=None, his_q=None, hour=None):
    return dict(t=t, end=t + 3600, hour=hour or time.strftime('%Y-%m-%d %H', time.localtime(t)), partial=False,
                nodes=10, counts={}, links=links or {}, link_min=link_min or {}, rtt=rtt or {},
                rtt_h=rtt_h or {}, his_q=his_q or {})


class _Engine:
    def __init__(self, history, peers):
        self.history = history
        self._peers = peers
        self.wanted = []

    def want_snapshot(self, *parts):
        self.wanted.extend(parts)

    def latest_snapshot(self):
        return {'peers': self._peers}


class TestRoutingStatProvider(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        hours = [
            _hour(BASE, rtt={'MD1AAA': [60, 2, 40, 20]}, rtt_h={'MD1AAA': [0, 1, 0, 1, 0, 0, 0, 0]},
                  link_min={'MD1AAA': [60, 60], 'MD2BBB': [30, 60]}, links={'MD1AAA': {'rtt': 1, 'flap': 2}},
                  his_q={'MD1AAA': [5, 9]}),
            _hour(BASE + 3600, rtt={'MD1AAA': [100, 1, 100, 100], 'MD2BBB': [30, 3, 10]},
                  rtt_h={'MD1AAA': [0, 0, 0, 0, 1, 0, 0, 0]}, link_min={'MD1AAA': [60, 60], 'MD2BBB': [60, 60]}),
        ]
        with open(os.path.join(self.dir, f'hours_{month_key(BASE)}.jsonl'), 'w', encoding='utf-8') as file:
            for rec in hours:
                file.write(json.dumps(rec) + '\n')
        events = [dict(t=BASE + 100, k='link', x='MD2BBB port 1 down', l='MD2BBB'),
                  dict(t=BASE + 200, k='link', x='MD2BBB port 1 up (out)', l='MD2BBB'),
                  dict(t=BASE + 250, k='link', x='MD2BBB: N- link on demand', l='MD2BBB'),
                  dict(t=BASE + 300, k='rtt', x='MD1AAA: L3RTT timeout -> link reset', l='MD1AAA'),
                  dict(t=BASE + 400, k='node+', x='MD9XXX', l='')]
        with open(os.path.join(self.dir, f'events_{month_key(BASE)}.jsonl'), 'w', encoding='utf-8') as file:
            for item in events:
                file.write(json.dumps(item) + '\n')
        self.history = RoutingHistory(self.dir)
        peers = [dict(call='MD1AAA', alias='AAA', port_id=0, type_name='INP', link_state='up', last_rtt=25,
                      quality=200, my_quality=12, his_quality=8, internal=False),
                 dict(call='MD2BBB', alias='', port_id=1, type_name='TNN', link_state='down', last_rtt=0,
                      quality=0, my_quality=0, his_quality=0, internal=False),
                 dict(call='MD3LOC', alias='', port_id=-1, type_name='L', link_state='up', internal=True)]
        self.engine = _Engine(self.history, peers)
        self.prov = RoutingStatProvider(get_engine=lambda: self.engine, clock=lambda: BASE + 7200)

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_description(self):
        self.assertEqual(self.prov.available(), (True, ''))
        desc = self.prov.describe()
        self.assertEqual(desc['id'], 'routing')
        self.assertFalse(desc['public'])
        ids = {m['id'] for m in desc['metrics']}
        self.assertTrue({'rtt_mean', 'rtt_min', 'rtt_max', 'rtt_p90', 'link_up_pct', 'rtt_timeouts', 'flaps',
                         'quality', 'his_quality_min', 'his_quality_max', 'rtt_recent'} <= ids)
        for m in desc['metrics']:
            self.assertLessEqual(len(m['cli_label']), 12)
        refs = {r for v in desc['views'] for p in v['panels'] for r in p['refs']}
        self.assertTrue(refs <= ids | {t['id'] for t in desc['tables']})
        # spec statistics_provider.txt section 7
        panels = {(v['id'], p['type']): p for v in desc['views'] for p in v['panels']}
        self.assertTrue(panels[('rtt', 'timeseries')]['options']['by_entity'])
        self.assertEqual(panels[('rtt', 'timeseries')]['options']['events'], ['link_down', 'link_up', 'rtt_timeout'])
        self.assertTrue(panels[('profile', 'heatmap')]['options']['single_entity'])
        self.assertEqual(panels[('distribution', 'histogram')]['refs'], ['rtt_classes'])
        self.assertNotIn('stacked', [p['type'] for v in desc['views'] for p in v['panels']])
        hist = [t for t in desc['tables'] if t['id'] == 'rtt_classes'][0]
        self.assertEqual(hist['columns'][0]['unit'], 'text')
        self.assertEqual(len(hist['columns']), 9)
        json.dumps(desc)

    def test_not_available_without_engine(self):
        prov = RoutingStatProvider(get_engine=lambda: None)
        self.assertFalse(prov.available()[0])
        self.assertIsNone(prov.snapshot())
        self.assertEqual(prov.entities('link'), [])

    def test_entities_from_links_and_history(self):
        ents = self.prov.entities('link', BASE, BASE + 7200)
        # highest mean round trip first: MD1AAA 533 ms, MD2BBB 100 ms
        self.assertEqual([(e.id, e.label) for e in ents], [('MD1AAA', 'AAA:MD1AAA'), ('MD2BBB', 'MD2BBB')])
        self.prov._peers = lambda: [dict(call='MD0ZZZ', alias='ZZZ')]
        self.assertEqual([e.id for e in self.prov.entities('link', BASE, BASE + 7200)],
                         ['MD1AAA', 'MD2BBB', 'MD0ZZZ'])        # no data: after the measured links
        self.assertIn('peers', self.engine.wanted)

    def test_hour_series(self):
        res = self.prov.series(Query(['rtt_mean', 'rtt_min', 'rtt_max', 'rtt_p90', 'link_up_pct', 'quality',
                                      'his_quality_max'], BASE, BASE + 7200, 'hour', ['MD1AAA']))
        self.assertEqual(res.resolution, 'hour')
        self.assertEqual(res.buckets, [BASE, BASE + 3600])
        val = {s.metric_id: s.values for s in res.series}
        self.assertEqual(val['rtt_mean'], [300.0, 1000.0])
        self.assertEqual(val['rtt_min'], [200.0, 1000.0])
        self.assertEqual(val['rtt_max'], [400.0, 1000.0])
        self.assertEqual(val['rtt_p90'], [1000.0, 2000.0])
        self.assertEqual(val['link_up_pct'], [100.0, 100.0])
        self.assertEqual(val['his_quality_max'], [90.0, None])
        mean = [x for x in res.series if x.metric_id == 'rtt_mean'][0]
        self.assertEqual(mean.vmin, [200.0, 1000.0])                # band min..max (spec section 7)
        self.assertEqual(mean.vmax, [400.0, 1000.0])
        self.assertEqual(val['quality'][0], float(rtt2qual(15)))   # 300 ms round trip -> 15 x 10 ms
        self.assertEqual(res.coverage, [1.0, 1.0])
        json.dumps(res.to_dict())

    def test_day_series_merges_hours_and_r2_min(self):
        day = datetime(2026, 12, 18).timestamp()
        res = self.prov.series(Query(['rtt_mean', 'rtt_min', 'link_up_pct'], day, day + 86400, 'day'))
        self.assertEqual(res.resolution, 'day')
        val = {(s.metric_id, s.entity_id): s.values[0] for s in res.series}
        self.assertAlmostEqual(val[('rtt_mean', 'MD1AAA')], 160.0 * 10 / 3, 2)
        self.assertEqual(val[('rtt_min', 'MD1AAA')], 200.0)
        self.assertIsNone(val[('rtt_min', 'MD2BBB')])            # R2 record: no min
        self.assertEqual(val[('link_up_pct', 'MD2BBB')], 75.0)
        self.assertAlmostEqual(res.coverage[0], 2 / 24, 4)

    def test_minute_request_falls_back_to_hours(self):
        res = self.prov.series(Query(['rtt_mean'], BASE, BASE + 3600, 'minute', ['MD1AAA']))
        self.assertEqual(res.resolution, 'hour')

    def test_recent_round_trips_from_memory(self):
        now = time.time()
        self.history.rtt('MD1AAA', 30)
        self.history.rtt('MD1AAA', 50)
        res = self.prov.series(Query(['rtt_recent'], now - 3600, now + 60, 'auto'))
        self.assertEqual(res.resolution, 'minute')
        values = [v for v in res.series[0].values if v is not None]
        self.assertEqual(res.series[0].entity_id, 'MD1AAA')
        self.assertEqual(values, [500.0])                       # same minute: the last one
        for _ in range(60):
            self.history.rtt('MD1AAA', 10)
        self.assertEqual(len(self.history.recent_rtts()['MD1AAA']), 40)
        self.assertIn('minute', self.prov.coverage())

    def test_links_table(self):
        table = self.prov.table('links', BASE, BASE + 7200)
        self.assertEqual(len(table.rows[0]), len(LINK_COLUMNS))
        row = {r[0]: r for r in table.rows}
        aaa = dict(zip(LINK_COLUMNS, row['MD1AAA']))
        self.assertEqual(aaa['typ'], 'INP')
        self.assertEqual(aaa['rtt_now'], 250.0)
        self.assertAlmostEqual(aaa['rtt_mean'], 160.0 * 10 / 3, 2)
        self.assertEqual(aaa['timeouts'], 1.0)
        self.assertEqual(aaa['flaps'], 2.0)
        self.assertIsNone(aaa['trend_pct'])                      # no data in the period before
        later = dict(zip(LINK_COLUMNS, {r[0]: r for r in self.prov.table('links', BASE + 3600, BASE + 7200).rows}['MD1AAA']))
        self.assertEqual(later['trend_pct'], round((1000.0 - 300.0) / 300.0 * 100.0, 1))   # vs 10:00 hour
        self.assertEqual(table.rows[0][0], 'MD1AAA')             # highest mean first
        json.dumps(table.to_dict())

    def test_classes_table(self):
        table = self.prov.table('rtt_classes', BASE, BASE + 7200, ['MD1AAA'])
        self.assertEqual(table.rows, [['MD1AAA', 0, 1, 0, 1, 1, 0, 0, 0]])     # one row per link
        self.assertEqual(table.total, ['Total', 0, 1, 0, 1, 1, 0, 0, 0])
        self.assertEqual(self.prov.table('rtt_classes', BASE, BASE + 7200, ['MD2BBB']).rows, [])

    def test_events(self):
        events = self.prov.events(BASE, BASE + 7200)
        self.assertEqual([(e.kind, e.severity, e.entity_id) for e in events],
                         [('link_down', 'alarm', 'MD2BBB'), ('link_up', 'info', 'MD2BBB'),
                          ('rtt_timeout', 'warn', 'MD1AAA')])
        self.assertEqual(events[0].args['link'], 'MD2BBB')
        self.assertEqual([e.kind for e in self.prov.events(BASE, BASE + 7200, kinds=['rtt_timeout'])],
                         ['rtt_timeout'])

    def test_kpis(self):
        kpis = {k.id: k for k in self.prov.kpis(BASE, BASE + 7200)}
        self.assertEqual(kpis['links_up'].value, 1.0)            # the internal local link is not counted
        self.assertAlmostEqual(kpis['worst_rtt'].value, 160.0 * 10 / 3, 2)
        self.assertEqual(kpis['availability'].value, 87.5)

    def test_snapshot_from_memory(self):
        shutil.rmtree(self.dir)                                  # no file access for the state NOW
        snap = self.prov.snapshot()
        self.assertEqual(snap.state['links']['MD1AAA']['rtt_ms'], 250.0)
        self.assertNotIn('MD3LOC', snap.state['links'])
        self.assertNotIn('axip', json.dumps(snap.to_dict()))
        self.assertEqual(snap.kpis[0].value, 1.0)

    def test_coverage(self):
        self.assertEqual(self.prov.coverage()['hour'], BASE)

    def test_make(self):
        self.assertIsNone(make(None))


if __name__ == '__main__':
    unittest.main()
