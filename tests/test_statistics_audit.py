"""Audit area "events" (PRIO 71 A1, core/statistics/audit.py): collect in the hub, filters, events per
bucket, tiles, the hub kind 'audit', the view model's filters and the texts in all languages.
Providers are stand-ins with invented links and entities (MD<n>xxx)."""
import time
import unittest
from datetime import datetime
from unittest import mock

from core.statistics import audit
from core.statistics.hub import StatisticsHub
from core.statistics.provider import StatProvider
from core.statistics.types import Event

NOW = datetime(2026, 12, 21, 12, 30).timestamp()
TEXTS = {'ev_down': 'Link {link} down', 'ev_up': 'Link {link} up', 'ev_ban': 'Ban {host}',
         'ev_note': 'Note', 'prov_b': 'Security area'}


def tr(key):
    return TEXTS.get(key, key)


def _events():
    return [('routing', Event(NOW - 7200, 'link_down', 'ev_down', {'link': 'MD1AAA'}, 'MD1AAA', 'alarm')),
            ('routing', Event(NOW - 3600, 'link_up', 'ev_up', {'link': 'MD1AAA'}, 'MD1AAA', 'info')),
            ('security', Event(NOW - 1800, 'ban', 'ev_ban', {'host': 'h#12ab'}, None, 'alarm')),
            ('security', Event(NOW - 600, 'alert', 'ev_note', {}, None, 'warn')),
            ('logs', Event(NOW - 60, 'odd', 'ev_note', {}, None, 'ok'))]


class _Prov(StatProvider):
    def __init__(self, pid, events, fail=False):
        self.id = pid
        self.title_key = f'prov_{pid}'
        self._events = events
        self._fail = fail

    def events(self, start, end, kinds=None):
        if self._fail:
            raise RuntimeError('broken provider')
        return [ev for ev in self._events if start <= ev.ts <= end]


class TestFilter(unittest.TestCase):
    def test_default_hides_info_newest_first(self):
        got = audit.filter_events(_events(), audit.DEFAULT_SEVERITIES)
        self.assertEqual([ev.kind for _p, ev in got], ['alert', 'ban', 'link_down'])

    def test_info_on_counts_ok_as_info(self):
        got = audit.filter_events(_events(), ('info',))
        self.assertEqual([ev.kind for _p, ev in got], ['odd', 'link_up'])

    def test_area_filter(self):
        got = audit.filter_events(_events(), audit.AUDIT_SEVERITIES, area_ids=['security'])
        self.assertEqual({p for p, _e in got}, {'security'})
        self.assertEqual(audit.filter_events(_events(), audit.AUDIT_SEVERITIES, area_ids=[]), [])

    def test_search_text_entity_area_case_insensitive(self):
        sev = audit.AUDIT_SEVERITIES
        self.assertEqual(len(audit.filter_events(_events(), sev, text='md1aaa', tr=tr)), 2)
        self.assertEqual([e.kind for _p, e in audit.filter_events(_events(), sev, text='DOWN', tr=tr)],
                         ['link_down'])
        self.assertEqual(len(audit.filter_events(_events(), sev, text='security area', tr=tr,
                                                 area_titles={'security': 'Security area'})), 2)
        self.assertEqual(audit.filter_events(_events(), sev, text='nothing like this', tr=tr), [])

    def test_event_text_missing_arg_keeps_template(self):
        ev = Event(NOW, 'link_down', 'ev_down', {}, None, 'alarm')
        self.assertEqual(audit.event_text(ev, tr), 'Link {link} down')
        self.assertEqual(audit.event_text(_events()[0][1], tr), 'Link MD1AAA down')

    def test_areas_first_seen_order(self):
        self.assertEqual(audit.areas(_events()), ['routing', 'security', 'logs'])


    def test_kind_filter_and_kinds(self):
        got = audit.filter_events(_events(), audit.AUDIT_SEVERITIES, kind='ban')
        self.assertEqual([ev.kind for _p, ev in got], ['ban'])
        self.assertEqual(audit.kinds(_events()), ['alert', 'ban', 'link_down', 'link_up', 'odd'])
        self.assertEqual(audit.kinds(_events(), ['routing']), ['link_down', 'link_up'])

    def test_to_table(self):
        table = audit.to_table(audit.filter_events(_events(), ('alarm',)), tr, {'routing': 'Routing'})
        self.assertEqual(len(table.rows), 2)
        self.assertEqual(table.rows[1][2:], ['Routing', 'Link MD1AAA down', 'MD1AAA'])
        self.assertEqual(table.rows[1][1], 'stat_audit_sev_alarm')
        self.assertEqual(len(audit.EXPORT_COLUMNS), len(table.rows[0]))


class TestBuckets(unittest.TestCase):
    def test_hours_by_severity(self):
        start = NOW - 3 * 3600
        got = audit.per_bucket(_events(), start, NOW, audit.AUDIT_SEVERITIES)
        self.assertEqual(got.resolution, 'hour')
        self.assertEqual([s.metric_id for s in got.series], ['alarm', 'warn', 'info'])
        sums = {s.metric_id: sum(s.values) for s in got.series}
        self.assertEqual(sums, {'alarm': 2, 'warn': 1, 'info': 2})
        self.assertEqual(len(got.buckets), len(got.series[0].values))

    def test_only_chosen_severities_and_range(self):
        got = audit.per_bucket(_events(), NOW - 2000, NOW, ('alarm',))
        self.assertEqual([(s.metric_id, sum(s.values)) for s in got.series], [('alarm', 1)])

    def test_long_period_in_days(self):
        self.assertEqual(audit.resolution_for(NOW - 365 * 86400, NOW), 'day')
        self.assertEqual(audit.resolution_for(NOW - 30 * 86400, NOW), 'hour')


class TestTiles(unittest.TestCase):
    def test_counts_without_notices(self):
        got = {k.id: (pid, k.value, k.severity) for pid, k in audit.tiles(_events())}
        self.assertEqual(got, {'alarms': ('', 2.0, 'alarm'), 'warnings': ('', 1.0, 'warn'),
                               'links_down': ('', 1.0, 'warn')})

    def test_notices_and_area_filter(self):
        got = {k.id: (pid, k.value, k.severity) for pid, k in audit.tiles(_events(), (3, 1), ['security'])}
        self.assertEqual(got['notices_open'], ('security', 3.0, 'alarm'))
        self.assertEqual(got['alarms'][1], 1.0)
        self.assertEqual(got['links_down'][1], 0.0)
        quiet = {k.id: k.severity for _p, k in audit.tiles([], (0, 0))}
        self.assertEqual(quiet['notices_open'], 'ok')
        self.assertTrue(all(not k.public for _p, k in audit.tiles(_events(), (1, 0))))


class TestHub(unittest.TestCase):
    def _hub(self):
        hub = StatisticsHub(None, factories=())
        hub.register(_Prov('a', [ev for p, ev in _events() if p == 'routing']))
        hub.register(_Prov('b', [ev for p, ev in _events() if p == 'security']))
        hub.register(_Prov('c', [], fail=True))
        return hub

    def test_collect_all_providers_oldest_first(self):
        got = audit.collect(self._hub(), NOW - 86400, NOW, lambda: (2, 0))
        self.assertEqual([p for p, _e in got['events']], ['a', 'a', 'b', 'b'])
        self.assertEqual(got['notices'], (2, 0))

    def test_collect_survives_broken_notice_counter(self):
        def broken():
            raise RuntimeError('engine gone')
        self.assertIsNone(audit.collect(self._hub(), NOW - 86400, NOW, broken)['notices'])

    def test_run_job_audit(self):
        hub = self._hub()
        with mock.patch.object(StatisticsHub, 'notice_counts', staticmethod(lambda: (1, 1))):
            got = hub.run_job('audit', '', {'start': NOW - 86400, 'end': NOW})
        self.assertEqual(len(got['events']), 4)
        self.assertEqual(got['notices'], (1, 1))

    def test_cached_audit_in_hub_thread(self):
        hub = self._hub()
        box = []
        try:
            with mock.patch.object(StatisticsHub, 'notice_counts', staticmethod(lambda: None)):
                hub.cached('audit', '', callback=box.append, start=NOW - 86400, end=NOW)
                end = time.monotonic() + 5
                while not box and time.monotonic() < end:
                    time.sleep(0.02)
        finally:
            hub.stop(timeout=2.0)
        self.assertEqual(len(box[0]['events']), 4)

    def test_notice_counts_null_and_running(self):
        null = {'enabled': False, 'level': 'none', 'notices_open': 0, 'notices_alarm': 0}
        live = {'enabled': True, 'level': 'warn', 'notices_open': 4, 'notices_alarm': 0}
        for state, want in ((null, None), (live, (4, 0)), ({}, None)):
            sec = mock.Mock()
            sec.state.return_value = state
            with mock.patch('core.security.get_security', return_value=sec):
                self.assertEqual(StatisticsHub.notice_counts(), want, state)


class TestViewModel(unittest.TestCase):
    def _vm(self):
        from gui.plots.statistic.model import StatViewModel
        vm = StatViewModel(StatisticsHub(None, factories=()), clock=lambda: NOW)
        changes = []
        vm.subscribe(changes.append)
        return vm, changes

    def test_audit_area_requests_and_no_compare(self):
        from gui.plots.statistic.model import AUDIT
        vm, changes = self._vm()
        self.assertTrue(vm.select(AUDIT))
        vm.set_compare('prev')
        reqs = vm.requests()
        self.assertEqual([(r.kind, r.provider_id, r.compare) for r in reqs], [('audit', '', False)])
        self.assertEqual(vm.panels(), [])
        self.assertIsNone(vm.entity_type())
        self.assertEqual(changes[:1], ['view'])

    def test_filters_only_on_change(self):
        vm, changes = self._vm()
        self.assertEqual(vm.ev_severities, set(audit.DEFAULT_SEVERITIES))
        vm.set_event_filter(['alarm', 'warn'])
        self.assertEqual(changes, [])
        vm.set_event_filter(['info', 'bogus'])
        self.assertEqual((vm.ev_severities, changes), ({'info'}, ['filter']))
        vm.set_event_filter(None, ['security'])
        vm.set_event_filter(None, ..., 'md1')
        vm.set_event_filter(None, None)
        self.assertEqual((vm.ev_areas, vm.ev_text, changes), (None, 'md1', ['filter'] * 4))
        vm.set_event_filter(kind='ban')
        vm.set_event_filter(kind='ban')
        self.assertEqual((vm.ev_kind, len(changes)), ('ban', 5))


class TestTexts(unittest.TestCase):
    KEYS = ('stat_area_audit', 'stat_audit_severity', 'stat_audit_sev_alarm', 'stat_audit_sev_warn',
            'stat_audit_sev_info', 'stat_audit_areas', 'stat_audit_all_areas', 'stat_audit_search',
            'stat_audit_chart', 'stat_audit_c_severity', 'stat_audit_c_entity', 'stat_audit_more',
            'stat_audit_count', 'stat_k_audit_alarms', 'stat_k_audit_warnings', 'stat_k_audit_links_down',
            'stat_k_audit_notices', 'stat_audit_kind', 'stat_audit_all_kinds', 'stat_audit_export',
            'stat_audit_open')

    def test_all_languages_and_placeholders(self):
        from cfg.string_tab_stat import STR_TABLE_STAT
        for key in self.KEYS:
            texts = STR_TABLE_STAT[key]
            self.assertEqual(len(texts), 11, key)
            self.assertTrue(all(t.strip() for t in texts), key)
        for text in STR_TABLE_STAT['stat_audit_more']:
            self.assertEqual(text.count('{}'), 1, text)
            text.format(5)
        for text in STR_TABLE_STAT['stat_audit_count']:
            self.assertEqual(text.count('{}'), 2, text)
            text.format(1, 2)
        # translated, not English copies (NL..ESP), except words that are the same everywhere
        same = {'stat_audit_sev_info', 'stat_audit_sev_alarm'}
        for key in set(self.KEYS) - same:
            self.assertNotEqual(STR_TABLE_STAT[key][2:], (STR_TABLE_STAT[key][1],) * 9, key)


if __name__ == '__main__':
    unittest.main()
