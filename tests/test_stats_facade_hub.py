"""FacadeHub (gui/plots/statistic/facade_hub.py, Fern-S2 order 8): the statistics window's hub over stats.* -
round trip of every kind through stats_ui_port.to_plain and back, pending requests, refused queries. Tk-free."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import unittest

from core.statistics import stats_ui_port as sp
from core.statistics.types import Condition, Entity, Event, Kpi, Query, Series, SeriesSet, Snapshot, Table
from fake_ui_client import FakeUiClient
from gui.plots.statistic import facade_hub as fh
from log_assert import assert_no_logs

KPI = Kpi('k1', 'stat_k_busy_max', 12.5, unit='percent', trend=[1.0, None], severity='warn', compare=3.0)
EVENT = Event(1700000000.0, 'conn', 'stat_ev_conn', args={'call': 'MD1XYZ'}, entity_id='0', severity='warn')
SAMPLES = {
    'series': SeriesSet('hour', [1700000000.0, 1700003600.0],
                        [Series('m1', [1.0, None], entity_id='0', vmin=[0.5, None], vmax=[2.0, None])],
                        coverage=[1.0, 0.5], source='mh'),
    'table': Table('t1', [['MD1XYZ', 3, 1.5]], total=['', 3, 1.5]),
    'kpis': [('ports', KPI)],
    'events': [('ports', EVENT)],
    'entities': [Entity('0', 'Port 0'), Entity('1', 'Port 1')],
    'conditions': [('ports', Condition('silent:3', 'stat_cond_silent', args={'port': 3}, since=1700000000.0,
                                       open=['ports', 'x']))],
    'snapshot': Snapshot(1700000000.0, kpis=[KPI], tables=[Table('t1', [['a', 1]])], state={'up': True}),
    'audit': {'events': [('ports', EVENT)], 'notices': (2, 1), 'since': {'ports': 1700000000.0}},
}


class TestFromPlain(unittest.TestCase):

    def test_round_trip_of_every_kind(self):
        for kind, value in SAMPLES.items():
            with self.subTest(kind=kind):
                self.assertEqual(fh.from_plain(kind, sp.to_plain(value)), value)

    def test_none_and_junk(self):
        for kind in SAMPLES:
            self.assertIsNone(fh.from_plain(kind, None))
        self.assertEqual(fh.from_plain('kpis', [['ports', 'junk'], ['only one']]), [])
        self.assertIsNone(fh.from_plain('table', 'junk'))

    def test_newer_core_sends_more_fields(self):
        raw = dict(sp.to_plain(KPI), future_field=1)
        self.assertEqual(fh.from_plain('kpis', [['ports', raw]]), [('ports', KPI)])

    def test_args_plain(self):
        q = Query(['m1'], 1.0, 2.0, 'hour', ['0'])
        self.assertEqual(fh.plain_args('series', {'query': q, 'max_age': 5}),
                         {'query': {'metric_ids': ['m1'], 'start': 1.0, 'end': 2.0, 'resolution': 'hour',
                                    'entity_ids': ['0']}})
        self.assertEqual(fh.plain_args('table', {'table_id': 't', 'entity_ids': ('0',)}),
                         {'table_id': 't', 'entity_ids': ['0']})


class Clock:
    def __init__(self):
        self.t = 100.0

    def __call__(self):
        return self.t


class TestFacadeHub(unittest.TestCase):

    def setUp(self):
        self.answer = {'value': sp.to_plain(SAMPLES['table']), 'pending': True}
        self.ui = FakeUiClient(queries={'stats.providers': [{'id': 'ports'}],
                                        'stats.describe': lambda provider: {'id': provider},
                                        'stats.cached': lambda **_a: dict(self.answer)})
        self.clock = Clock()
        self.hub = fh.FacadeHub(self.ui, clock=self.clock)
        self.got = []

    def test_providers_and_describe(self):
        self.assertEqual(self.hub.providers(), [{'id': 'ports'}])
        self.assertEqual(self.hub.describe('ports'), {'id': 'ports'})
        self.assertIsNone(self.hub.describe(''))

    def test_pending_result_follows_from_poll(self):
        hit = self.hub.cached('table', 'ports', callback=self.got.append, table_id='t1', start=1.0, end=2.0)
        self.assertEqual(hit, SAMPLES['table'])                  # the buffered one at once
        self.assertEqual(self.ui.asked[-1], ('stats.cached', {'kind': 'table', 'provider': 'ports',
                                                               'args': {'table_id': 't1', 'start': 1.0, 'end': 2.0}}))
        self.assertEqual(self.hub.poll(), 0)                      # still pending
        self.clock.t += fh.POLL_S
        self.answer = {'value': sp.to_plain(Table('t1', [['new', 1]])), 'pending': False}
        self.assertEqual(self.hub.poll(), 1)
        self.assertEqual(self.got, [Table('t1', [['new', 1]])])
        self.assertFalse(self.hub.has_open())

    def test_same_request_twice_one_poll(self):
        for _ in range(2):
            self.hub.cached('kpis', '', callback=self.got.append, start=1.0, end=2.0)
        self.answer = {'value': [], 'pending': False}
        self.assertEqual(self.hub.poll(force=True), 1)
        self.assertEqual(self.got, [[], []])

    def test_given_up_after_a_while(self):
        self.hub.cached('table', 'ports', callback=self.got.append, table_id='t1')
        self.clock.t += fh.PENDING_MAX_S + 1
        self.assertEqual(self.hub.poll(), 1)
        self.assertEqual(self.got, [SAMPLES['table']])           # the last value it had, as a failed refresh

    def test_fresh_result_no_callback(self):
        self.answer['pending'] = False
        self.hub.cached('table', 'ports', callback=self.got.append, table_id='t1')
        self.assertFalse(self.hub.has_open())

    def test_refused_query_logged_once(self):
        del self.ui.queries['stats.cached']
        with self.assertLogs('PoPT', 'WARNING') as logs:
            self.assertIsNone(self.hub.cached('table', 'ports', callback=self.got.append, table_id='t1'))
            self.assertIsNone(self.hub.cached('table', 'ports', callback=self.got.append, table_id='t1'))
        self.assertEqual(len(logs.output), 1)
        self.assertFalse(self.hub.has_open())

    def test_restart_audit_export(self):
        with assert_no_logs(self, 'PoPT', 'WARNING'):
            self.assertTrue(self.hub.restart_audit_export())
        self.assertEqual(self.ui.calls[-1][0], 'stats.audit_export_restart')
        self.ui.refuse.add('stats.audit_export_restart')
        with self.assertLogs('PoPT', 'WARNING'):
            self.assertFalse(self.hub.restart_audit_export())

    def test_on_ready_asks_at_once(self):
        self.hub.cached('table', 'ports', callback=self.got.append, table_id='t1')
        self.hub.poll(force=True)
        self.answer['pending'] = False
        self.assertEqual(self.hub.poll(), 0)                     # not due yet
        self.hub.on_ready('table', 'ports')
        self.assertEqual(self.hub.poll(), 1)


if __name__ == '__main__':
    unittest.main()
