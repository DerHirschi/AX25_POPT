""" core/statistics/stats_ui_port.py: the statistics hub through the S2 facade (Fern-S2 order 8 l/m). A real
StatisticsHub with a small provider; invented values. """
import threading
import time
import unittest
from unittest import mock

import core.statistics.stats_ui_port as su
from core.statistics.hub import StatisticsHub
from core.statistics.provider import StatProvider
from core.statistics.types import Kpi, MetricDef, Query, Series, SeriesSet, Table, TableDef, ColumnDef
from core.ui_port import LocalClient
from core.ui_port.areas import AREA_MODULES
from core.ui_port.queries import run_query
from test_ui_port_s2_facade import Rec, cid, fake_core
from ui_port_area_check import AreaContract


class Prov(StatProvider):
    id = 'demo'
    title_key = 'stat_demo'
    order = 1

    def metrics(self):
        return [MetricDef('frames', 'stat_frames')]

    def tables(self):
        return [TableDef('t', 'stat_t', [ColumnDef('call', 'stat_call', 'text')])]

    def table(self, table_id, start, end, entity_ids=None, limit=200):
        return Table(table_id, [['MD1AAA', 3]], total=['', 3])

    def kpis(self, start, end):
        return [Kpi('frames', 'stat_frames', 3.0)]

    def series(self, query):
        return SeriesSet('1h', [query.start], [Series('frames', [1.0])])


def stats_core(hub=None):
    core = fake_core()
    if hub is None:
        hub = StatisticsHub(None, factories=())
        hub.register(Prov())
    core.hub = hub
    core.get_statistics = lambda: core.hub
    return core


class TestStatsUiPortContract(AreaContract, unittest.TestCase):
    MODULE = 'core.statistics.stats_ui_port'
    AREA = 'stats'
    SAMPLE_ARGS = {'provider': 'demo', 'kind': 'kpis', 'args': {'start': 0.0, 'end': 10.0}}

    def make_core(self):
        core = stats_core()
        self.addCleanup(core.hub.stop, 2.0)
        return core


class Base(unittest.TestCase):
    def setUp(self):
        self.core = stats_core()
        self.addCleanup(self.core.hub.stop, 2.0)
        self.addCleanup(self.core.ui_jobs.stop, 2.0)
        self.core.ui_tasker_thread = threading.current_thread()

    def q(self, name, role='operator', **args):
        return run_query(self.core, 'local', role, name, args, client=cid(self.core, 'local', role))

    def q_err(self, name, **args):
        with self.assertRaises(Exception) as ctx:
            self.q(name, **args)
        return ctx.exception

    def wait_value(self, **args):
        end = time.monotonic() + 5.0
        while time.monotonic() < end:
            got = self.q('stats.cached', **args)
            if not got['pending']:
                return got
            time.sleep(0.02)
        self.fail('no result')


class TestStats(Base):
    def test_registered_in_areas(self):
        self.assertIn('core.statistics.stats_ui_port', AREA_MODULES)

    def test_providers_and_describe(self):
        provs = self.q('stats.providers')
        self.assertEqual([(p['id'], p['available']) for p in provs], [('demo', True)])
        desc = self.q('stats.describe', provider='demo')
        self.assertEqual(desc['tables'][0]['id'], 't')
        self.assertIsNone(self.q('stats.describe', provider='nope'))
        self.q_err('stats.describe', provider='')

    def test_cached_at_once_then_event(self):
        events = []
        self.core.ui_events.publish = lambda name, /, **f: events.append((name, f)) or 1
        first = self.q('stats.cached', kind='table', provider='demo', args={'table_id': 't', 'start': 0.0,
                                                                            'end': 10.0})
        self.assertEqual(first, {'value': None, 'pending': True})
        got = self.wait_value(kind='table', provider='demo', args={'table_id': 't', 'start': 0.0, 'end': 10.0})
        self.assertEqual(got['value'], {'table_id': 't', 'rows': [['MD1AAA', 3]], 'total': ['', 3]})
        self.assertIn(('stats_ready', {'kind': 'table', 'provider': 'demo'}), events)

    def test_one_event_per_refresh(self):
        gate = threading.Event()
        orig = Prov.kpis
        self.addCleanup(setattr, Prov, 'kpis', orig)
        Prov.kpis = lambda s, start, end: gate.wait(5.0) and orig(s, start, end)
        events = []
        self.core.ui_events.publish = lambda name, /, **f: events.append(name) or 1
        args = {'start': 0.0, 'end': 10.0}
        for _ in range(3):           # the window asks again while the refresh runs
            self.assertTrue(self.q('stats.cached', kind='kpis', provider='demo', args=args)['pending'])
        gate.set()
        self.wait_value(kind='kpis', provider='demo', args=args)
        time.sleep(0.1)
        self.assertEqual(events, ['stats_ready'])
        self.assertTrue(self.q('stats.cached', kind='kpis', provider='demo', args=args)['value'])
        self.assertEqual(su._waiting.get(self.core.hub), {})

    def test_max_age(self):
        """ DEV-APRS: max_age 0 after a new packet asks for fresh data; one refresh per key at a time """
        calls = []
        orig = Prov.kpis
        self.addCleanup(setattr, Prov, 'kpis', orig)
        gate = threading.Event()
        Prov.kpis = lambda s, start, end: calls.append(1) or gate.wait(5.0) and orig(s, start, end)
        args = {'start': 0.0, 'end': 10.0}
        gate.set()
        self.q('stats.cached', kind='kpis', provider='demo', args=args)
        self.wait_value(kind='kpis', provider='demo', args=args)
        self.assertEqual(len(calls), 1)
        self.assertFalse(self.q('stats.cached', kind='kpis', provider='demo', args=args)['pending'])  # cached
        gate.clear()
        for _ in range(3):           # max_age 0 while the refresh runs: still one job
            self.assertTrue(self.q('stats.cached', kind='kpis', provider='demo', args=args, max_age=0)['pending'])
        gate.set()
        end = time.monotonic() + 5.0
        while len(calls) < 2 and time.monotonic() < end:
            time.sleep(0.02)
        time.sleep(0.1)
        self.assertEqual(len(calls), 2)
        self.q_err('stats.cached', kind='kpis', provider='demo', args=args, max_age=-1.0)
        self.q_err('stats.cached', kind='kpis', provider='demo', args=args, max_age=3601.0)

    def test_series_query_from_a_dict(self):
        args = {'query': {'metric_ids': ['frames'], 'start': 100.0, 'end': 200.0, 'resolution': '1h'}}
        self.q('stats.cached', kind='series', provider='demo', args=args)
        got = self.wait_value(kind='series', provider='demo', args=args)
        self.assertEqual(got['value']['buckets'], [100.0])
        self.assertEqual(got['value']['series'][0]['values'], [1.0])

    def test_bad_requests(self):
        self.q_err('stats.cached', kind='nope', provider='demo')
        self.q_err('stats.cached', kind='table', provider='demo', args={'path': '/etc'})
        self.q_err('stats.cached', kind='series', provider='demo', args={'query': {'metric_ids': 'x'}})
        self.q_err('stats.cached', kind='series', provider='demo',
                   args={'query': {'metric_ids': [], 'start': 0, 'end': 1, 'evil': 1}})

    def test_no_hub(self):
        self.core.get_statistics = lambda: None
        self.assertIn('no statistics', str(self.q_err('stats.providers')))


class TestToPlain(unittest.TestCase):
    def test_types(self):
        from datetime import datetime
        q = Query(['a'], 1.0, 2.0)
        self.assertEqual(su.to_plain(q), {'metric_ids': ['a'], 'start': 1.0, 'end': 2.0, 'resolution': 'auto',
                                          'entity_ids': None})
        self.assertEqual(su.to_plain({(1, 2): {1, }, 3: datetime(2026, 1, 1)}),
                         {'(1, 2)': [1], 3: datetime(2026, 1, 1).timestamp()})
        self.assertEqual(su.to_plain(b'\x01'), '01')

    def test_suggestions_are_plain(self):
        from core.route_audit.rules import Suggestion
        sug = Suggestion('B5|bbs|MD2BBB', 'bbs', 'B5', 't', {}, 'r', {}, 'b', 'low', target=('bbs_fwd', 'MD2BBB'))
        self.assertEqual(su.to_plain(sug)['target'], ['bbs_fwd', 'MD2BBB'])


class TestPortReset(Base):
    def run_cmd(self, role='admin', name='stats.port_reset'):
        client = LocalClient(self.core, role=role)
        rec = Rec()
        client.subscribe(rec, kinds={'job_done'})
        client.call(name)
        end = time.monotonic() + 5.0
        while time.monotonic() < end:            # slow jobs finish in the worker thread
            self.core.ui_jobs.run_fast()
            self.core.ui_events.drain_owned()
            done = [f for k, f in rec.got if k == 'job_done']
            if done:
                return done[-1]
            time.sleep(0.01)
        self.fail('no job_done')

    def test_reset(self):
        mh = mock.Mock()
        self.core.get_mh = lambda: mh
        self.assertTrue(self.run_cmd()['ok'])
        mh.PortStat_reset.assert_called_once_with()

    def test_admin_only_and_no_mh(self):
        self.core.get_mh = lambda: None
        self.assertEqual(self.run_cmd()['error'], 'no MH list')
        with self.assertRaises(Exception):
            self.run_cmd(role='operator')


    def test_audit_export_restart(self):
        with mock.patch.object(self.core.hub, 'restart_audit_export', side_effect=[True, False]) as restart:
            self.assertTrue(self.run_cmd(name='stats.audit_export_restart')['ok'])
            self.assertTrue(self.run_cmd(name='stats.audit_export_restart')['ok'])   # False: export off, no error
        self.assertEqual(restart.call_count, 2)
        with self.assertRaises(Exception):
            self.run_cmd(role='operator', name='stats.audit_export_restart')


if __name__ == '__main__':
    unittest.main()
