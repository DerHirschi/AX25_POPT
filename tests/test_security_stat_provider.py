"""
Statistics provider 'security' (core/security/stat_provider.py): series, tables, kpis, events and coverage
from archive files and the in-memory snapshot; hosts only masked; state 'now' only for recent periods.
With a display (xvfb-run) every view of the provider loads in the real statistics window.
"""
import json
import os
import shutil
import tempfile
import time
import unittest
from datetime import datetime
from types import SimpleNamespace

from core.security.stat_provider import GROUP_METRICS, SecurityStatProvider, make
from core.security.store import SecurityStore, month_key
from core.statistics.types import Query
from stats_facade_fake import stats_facade

IP_A, IP_B = '192.0.2.10', '198.51.100.20'


def hour_floor(ts):
    return datetime.fromtimestamp(ts).replace(minute=0, second=0, microsecond=0).timestamp()


NOW = hour_floor(1_800_000_000.0) + 1800          # half past a full hour (local time)
H0 = hour_floor(NOW)                              # current hour


class FakeSec:
    """ The parts of the security API the provider reads: snapshot (memory) and the archive (store). """
    active = True

    def __init__(self, path):
        self.engine = SimpleNamespace(store=SecurityStore(path))
        self.snap = {}

    def snapshot(self):
        return self.snap

    def load_archive(self, name, since, until=None, match=None, limit=200000):
        return self.engine.store.load_range(name, since, until, match, limit)

    def iter_archive_newest(self, name, since, until=None, match=None):
        return self.engine.store.iter_newest(name, since, until, match)

    def is_banned(self, ip):
        return ip in {b['key'] for b in self.snap.get('bans', [])} or ip in getattr(self, 'more_banned', ())


def hour(t, events=None, **counts):
    rec = {'t': t, 'events': dict(events or {}), 'bans': 0, 'unbans': 0, 'alerts': 0, 'banned_hits': 0,
           'tx_blocked': 0}
    rec.update(counts)
    return rec


class StatCase(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix='popt_sec_stat_')
        self.sec = FakeSec(self.dir)
        self.clock = lambda: NOW
        self.prov = SecurityStatProvider(lambda: self.sec, clock=lambda: self.clock())
        # archive: two days ago and yesterday; memory: the last two hours (current one open)
        self.write('hours', [
            hour(H0 - 48 * 3600, {'axip:crc_error': 5, 'telnet:tcp_connect': 3}, bans=1),
            hour(H0 - 24 * 3600, {'telnet:login_fail': 4, 'telnet:login_ok': 9, 'axip:decode_error': 1},
                 alerts=1, banned_hits=7),
        ])
        self.write('actions', [
            {'t': H0 - 48 * 3600 + 60, 'action': 'ban', 'key': IP_A, 'until': 0, 'rule': 'axip_garbage',
             'service': 'axip', 'source': 'rule'},
            {'t': H0 - 24 * 3600 + 60, 'action': 'alert', 'ip': IP_B, 'rule': 'login_fail', 'service': 'telnet',
             'port': 2},
            {'t': H0 - 24 * 3600 + 90, 'action': 'call_block', 'key': 'MD2XYZ'},
        ])
        self.write('events', [
            {'t': H0 - 48 * 3600 + 5, 'ip': IP_A, 'service': 'axip', 'kind': 'crc_error', 'port': 3, 'n': 5},
            {'t': H0 - 24 * 3600 + 5, 'ip': IP_B, 'service': 'telnet', 'kind': 'login_fail', 'port': 2, 'n': 4},
            {'t': H0 - 24 * 3600 + 6, 'ip': IP_B, 'service': 'telnet', 'kind': 'login_ok', 'port': 2, 'n': 9},
        ])
        self.sec.snap = {
            'status': {'running': True, 'enabled': True,
                       'per_service': {'lines': {('axip', 3): {'events_1h': 2, 'alerts_1h': 0, 'last': NOW}}}},
            'hours': [hour(H0 - 3600, {'axip:flood': 2}), hour(H0, {'mcast:mcast_new_member': 1, 'axip:crc_error': 2})],
            'bans': [{'key': IP_A, 'until': 0}],
            'services': [{'service': 'axip', 'port_id': 3, 'proto': 'udp'}],
            'traffic': {'services': {('axip', 3): [1000, 2000, 10, 20]}},
        }

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def write(self, name, recs):
        for rec in recs:
            with open(os.path.join(self.dir, f'{name}_{month_key(rec["t"])}.jsonl'), 'a', encoding='utf-8') as f:
                f.write(json.dumps(rec) + '\n')

    def dump(self, obj):
        return json.dumps(obj.to_dict() if hasattr(obj, 'to_dict') else [o.to_dict() for o in obj], default=str)


class TestDescribe(StatCase):
    def test_description_and_availability(self):
        desc = self.prov.describe()
        self.assertEqual((desc['id'], desc['order'], desc['public']), ('security', 70, False))
        metrics = {m['id']: m for m in desc['metrics']}
        self.assertEqual(metrics['events']['entity_type'], 'service')
        self.assertTrue(all(m['resolutions'] == ['hour', 'day'] for m in metrics.values()))
        self.assertTrue(all(not m['public'] for m in metrics.values()))
        self.assertEqual([v['id'] for v in desc['views']], ['overview', 'services', 'bans', 'profile', 'audit'])
        known = set(metrics) | {t['id'] for t in desc['tables']} | {'bans_active', 'events', 'alerts'}
        for view in desc['views']:
            for panel in view['panels']:
                self.assertTrue(set(panel['refs']) <= known, panel)
        self.assertEqual(self.prov.available(), (True, ''))
        self.sec.active = False
        self.assertEqual(self.prov.available(), (False, 'stat_sec_down'))
        self.assertIsNone(self.prov.snapshot())

    def test_strings_exist(self):
        from cfg.string_tab_security import STR_TABLE_SECURITY
        desc = self.prov.describe()
        keys = {desc['title_key'], 'stat_sec_down', 'stat_e_sec_ban', 'stat_e_sec_alert'}
        keys |= {m['title_key'] for m in desc['metrics']} | {v['title_key'] for v in desc['views']}
        for table in desc['tables']:
            keys |= {table['title_key']} | {c['title_key'] for c in table['columns']}
        keys |= {k.title_key for k in self.prov.kpis(NOW - 3600, NOW)}
        for key in keys:
            self.assertEqual(len(STR_TABLE_SECURITY.get(key, ())), 11, key)

    def test_make_uses_the_global_security(self):
        prov = make(None)
        self.assertEqual(prov.available(), (False, 'stat_sec_down'))     # NullSecurity: not running


class TestSeries(StatCase):
    def test_hour_series_archive_and_memory(self):
        res = self.prov.series(Query(['events', 'ev_garbage', 'ev_flood', 'bans', 'banned_hits'],
                                     H0 - 48 * 3600, NOW, 'hour'))
        self.assertEqual(res.resolution, 'hour')
        idx = {b: i for i, b in enumerate(res.buckets)}
        by = {(s.metric_id, s.entity_id): s.values for s in res.series}
        self.assertEqual(by[('events', 'axip')][idx[H0 - 48 * 3600]], 5.0)
        self.assertEqual(by[('events', 'axip')][idx[H0 - 3600]], 2.0)
        self.assertEqual(by[('events', 'telnet')][idx[H0 - 24 * 3600]], 4.0)          # login_ok not counted
        self.assertEqual(by[('ev_garbage', None)][idx[H0 - 24 * 3600]], 1.0)
        self.assertEqual(by[('ev_flood', None)][idx[H0 - 3600]], 2.0)
        self.assertEqual(by[('bans', None)][idx[H0 - 48 * 3600]], 1.0)
        self.assertEqual(by[('banned_hits', None)][idx[H0 - 24 * 3600]], 7.0)
        self.assertEqual(by[('events', 'axip')][idx[H0 - 30 * 3600]], 0.0)            # quiet hour
        self.assertEqual(sum(by[('events', 'mcast')]), 1.0)

    def test_entities_filter_minute_and_gaps(self):
        ents = self.prov.entities('service', H0 - 48 * 3600, NOW)
        self.assertEqual([e.id for e in ents][:2], ['axip', 'telnet'])                  # most events first
        self.assertEqual(ents[0].label, 'AXIP')
        res = self.prov.series(Query(['events', 'connects'], H0 - 72 * 3600, NOW, 'minute', entity_ids=['telnet']))
        self.assertEqual(res.resolution, 'hour')                                        # no minute data
        self.assertEqual({(s.metric_id, s.entity_id) for s in res.series}, {('events', 'telnet'),
                                                                             ('connects', 'telnet')})
        values = next(s.values for s in res.series if s.metric_id == 'connects')
        self.assertIsNone(values[0])                                                    # before the archive
        self.assertEqual(values[24], 3.0)
        self.assertEqual(res.coverage[0], 0.0)

    def test_day_series_sums_groups(self):
        res = self.prov.series(Query(list(GROUP_METRICS), H0 - 48 * 3600, NOW, 'day'))
        self.assertEqual(res.resolution, 'day')
        total = sum(v or 0 for s in res.series for v in s.values)
        self.assertEqual(total, 5 + 4 + 1 + 2 + 1 + 2)


class TestTablesKpisEvents(StatCase):
    def test_tables(self):
        start = H0 - 48 * 3600
        kinds = self.prov.table('kinds', start, NOW)
        self.assertEqual(kinds.rows[0][:3], ['crc_error', 'garbage', 7])
        self.assertNotIn('login_ok', [r[0] for r in kinds.rows])
        # STATISTIK>SECURITY-3 (1): every total row starts with 'Total', the window translates it (stat_win_total);
        # WEB-76: the top hosts with a key of their own ("Summe der Top N"), kinds without (the KPI events)
        self.assertIsNone(kinds.total)
        for tid in ('services', 'ban_rules', 'audit', 'login_waits'):
            table = self.prov.table(tid, start, NOW)
            if table is not None and table.total:
                self.assertTrue(str(table.total[0]).startswith('Total'), (tid, table.total))
        self.assertTrue(self.prov.table('top_hosts', start, NOW).total[0].startswith('stat_sec_top_sum|'))
        services = {r[0]: r for r in self.prov.table('services', start, NOW).rows}
        self.assertEqual(services['Telnet'][1:], [4, 3, 1, 0])
        self.assertEqual(services['AXIP'][1:], [10, 0, 0, 1])
        rules = self.prov.table('ban_rules', start, NOW)
        self.assertEqual(rules.rows, [['axip_garbage', 1, 1]])
        traffic = self.prov.table('traffic', start, NOW)
        self.assertEqual(traffic.rows, [['AXIP', '3', 'udp', 1000, 2000, 30]])

    def test_hosts_plain_only_in_host_places(self):
        """ R83 point 6: the hosts plain in the 'host' column and the event argument (stats.cached masks them for a
        remote client without standing, every export masks them: test_host_plain_point6); nowhere else """
        hosts = self.prov.table('top_hosts', H0 - 48 * 3600, NOW)
        self.assertEqual(hosts.rows[0], [IP_A, 5, 'AXIP', 'yes'])
        self.assertEqual(hosts.rows[1], [IP_B, 4, 'Telnet', 'no'])             # login_ok not counted
        others = ''.join(self.dump(x) for x in (
            self.prov.table('services', 0, NOW), self.prov.table('kinds', 0, NOW),
            self.prov.table('ban_rules', 0, NOW), self.prov.table('traffic', 0, NOW), self.prov.snapshot()))
        for ip in (IP_A, IP_B):
            self.assertNotIn(ip, others)

    def test_state_now_only_for_recent_periods(self):
        old_end = NOW - 3 * 3600
        self.assertIsNone(self.prov.table('traffic', H0 - 48 * 3600, old_end))
        self.assertEqual([k.id for k in self.prov.kpis(H0 - 48 * 3600, old_end)], ['events', 'alerts'])
        self.assertEqual(self.prov.table('top_hosts', H0 - 48 * 3600, old_end).rows[0][3], '')
        kpis = {k.id: k for k in self.prov.kpis(H0 - 48 * 3600, NOW)}
        self.assertEqual((kpis['bans_active'].value, kpis['bans_active'].severity), (1.0, 'warn'))
        self.assertEqual((kpis['events'].value, kpis['alerts'].value), (15.0, 1.0))
        self.assertIsNone(kpis['events'].compare)

    def test_events_marks(self):
        evs = self.prov.events(0, NOW)
        self.assertEqual([(e.kind, e.severity, e.entity_id) for e in evs],
                         [('ban', 'alarm', 'axip'), ('alert', 'warn', 'telnet')])
        self.assertEqual(evs[0].args, {'host': IP_A, 'rule': 'axip_garbage', 'service': 'axip',
                                       'permanent': True})
        self.assertEqual([e.kind for e in self.prov.events(0, NOW, kinds=['alert'])], ['alert'])
        self.assertEqual(self.prov.events(0, NOW, kinds=['other']), [])

    def test_snapshot_and_coverage(self):
        snap = self.prov.snapshot()
        state = snap.state['security']
        self.assertEqual((state['bans_active'], state['events_1h']), (1, 3))
        self.assertEqual(list(state['per_service']), ['axip:3'])
        json.dumps(snap.to_dict())
        self.assertEqual(self.prov.coverage(), {'hour': H0 - 48 * 3600, 'day': H0 - 48 * 3600})
        os.remove(os.path.join(self.dir, f'hours_{month_key(H0 - 48 * 3600)}.jsonl'))
        self.assertEqual(self.prov.coverage()['hour'], H0 - 48 * 3600)                 # cached for an hour

    def test_r16_empty_coverage_not_cached(self):
        # SOLL 1: window opened before security had data -> looked up again, not 'no data' for an hour
        for name in os.listdir(self.dir):
            os.remove(os.path.join(self.dir, name))
        hours = self.sec.snap['hours']
        self.sec.snap['hours'] = []
        self.assertEqual(self.prov.coverage(), {})
        self.sec.snap['hours'] = hours
        self.assertEqual(self.prov.coverage()['hour'], H0 - 3600)

    def test_r16_ban_count_from_status_and_ban_state_from_api(self):
        # SOLL 2: snapshot['bans'] is cut to 2000; the count comes from status, the state from is_banned()
        self.sec.snap['status']['bans'] = 2500
        self.sec.more_banned = {IP_B}                     # not in the cut list (or banned via a network)
        kpis = {k.id: k for k in self.prov.kpis(H0 - 48 * 3600, NOW)}
        self.assertEqual(kpis['bans_active'].value, 2500.0)
        self.assertEqual(self.prov.snapshot().state['security']['bans_active'], 2500)
        rows = self.prov.table('top_hosts', H0 - 48 * 3600, NOW).rows
        self.assertEqual([r[3] for r in rows], ['yes', 'yes'])

    def test_r16_top_hosts_newest_first_and_cut_shown(self):
        # SOLL 3: read from the newest record, stop at the limit and say so in the total line
        from core.security import stat_provider as mod
        self.assertEqual(self.prov.table('top_hosts', H0 - 48 * 3600, NOW).total[0], 'stat_sec_top_sum|2')
        old = mod.TOP_EVENTS_LIMIT
        mod.TOP_EVENTS_LIMIT = 1
        try:
            table = self.prov.table('top_hosts', H0 - 48 * 3600, NOW)
        finally:
            mod.TOP_EVENTS_LIMIT = old
        self.assertEqual([r[0] for r in table.rows], [IP_B])      # the newest one, not IP_A
        self.assertEqual(table.total[0], 'stat_sec_top_sum_cut|1|1')        # WEB-76: translated in the window

    def test_r16_iter_newest_reads_backwards_across_blocks(self):
        from core.security.store import _lines_backwards
        path = os.path.join(self.dir, 'lines.txt')
        with open(path, 'w', encoding='utf-8') as f:
            f.write(''.join(f'line {i} äö\n' for i in range(500)) + 'last without newline')
        got = list(_lines_backwards(path, chunk=7))
        self.assertEqual(got[0], 'last without newline')
        self.assertEqual(got[1:], [f'line {i} äö' for i in reversed(range(500))])
        store = self.sec.engine.store
        times = [r['t'] for r in store.iter_newest('events', 0, NOW)]
        self.assertEqual(times, sorted(times, reverse=True))
        self.assertEqual(len(times), 3)

    def test_oldest_is_smallest_time_of_the_oldest_file(self):
        store = self.sec.engine.store
        self.assertEqual(store.oldest('hours'), H0 - 48 * 3600)
        self.write('hours', [hour(H0 - 49 * 3600)])               # out of order (clock change)
        self.assertEqual(store.oldest('hours'), H0 - 49 * 3600)
        self.assertIsNone(store.oldest('nothing'))

    def test_partial_hour_of_an_earlier_run(self):
        # PoPT stopped in the hour now held in memory: that partial record counts as well
        self.write('hours', [dict(hour(H0 - 3600, {'axip:flood': 1}), partial=True)])
        res = self.prov.series(Query(['ev_flood'], H0 - 2 * 3600, NOW, 'hour'))
        self.assertEqual(res.series[0].values[1], 3.0)



class TestAuditAndLoginWaits(StatCase):
    def setUp(self):
        super().setUp()
        self.write('audit', [
            {'t': H0 - 24 * 3600 + 100, 'service': 'web_sys', 'action': 'login', 'call': 'MD3ADM', 'ip': IP_B},
            {'t': H0 - 24 * 3600 + 200, 'service': 'web_sys', 'action': 'cfg_change', 'call': 'MD3ADM', 'ip': IP_B,
             'detail': {'area': 'beacon'}},
            {'t': H0 - 3600 + 10, 'service': 'cli', 'action': 'login_unlock', 'call': 'MD2PRP',
             'detail': {'source': 'CLI MD3ADM'}},
        ])
        self.sec.snap['login_waits'] = [{'service': 'prp', 'call': 'MD2PRP', 'fails': 6, 'left': 59.0}]

    def test_audit_series_per_service(self):
        res = self.prov.series(Query(['audit'], H0 - 48 * 3600, NOW, 'day'))
        by = {s.entity_id: sum(v or 0 for v in s.values) for s in res.series}
        self.assertEqual(by, {'web_sys': 2, 'cli': 1})
        res = self.prov.series(Query(['audit'], H0 - 48 * 3600, NOW, 'hour', entity_ids=['cli']))
        self.assertEqual([s.entity_id for s in res.series], ['cli'])
        self.assertIn('web_sys', [e.id for e in self.prov.entities('service', H0 - 48 * 3600, NOW)])

    def test_audit_table_newest_first_hosts_plain_no_details(self):
        """ the host plain in its column only (R83 point 6), the details never """
        table = self.prov.table('audit', H0 - 48 * 3600, NOW)
        self.assertEqual([r[2] for r in table.rows], ['login_unlock', 'cfg_change', 'login'])
        self.assertEqual(table.rows[1][3:], ['MD3ADM', IP_B])
        dump = self.dump(table)
        self.assertNotIn('beacon', dump)
        only = self.prov.table('audit', H0 - 48 * 3600, NOW, entity_ids=['cli'])
        self.assertEqual(len(only.rows), 1)

    def test_login_waits_now_only(self):
        rows = self.prov.table('login_waits', H0 - 3600, NOW).rows
        self.assertEqual(rows, [['MD2PRP', 'PRP', 6, 59.0]])
        self.assertIsNone(self.prov.table('login_waits', H0 - 48 * 3600, H0 - 24 * 3600))
        self.assertEqual(self.prov.snapshot().state['security']['login_waits'], 1)

    def test_audit_view(self):
        views = {v.id: v for v in self.prov.views()}
        self.assertEqual([p.refs for p in views['audit'].panels], [['audit'], ['audit'], ['login_waits']])
        tables = {t.id for t in self.prov.tables()}
        self.assertTrue({'audit', 'login_waits'} <= tables)

class TestInStatisticsWindow(StatCase):
    """ The real statistics window (DEV-Statistik) loads every view of the provider. """
    def test_every_view_loads(self):
        import tkinter as tk
        try:
            root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        root.withdraw()
        from core.statistics.hub import StatisticsHub
        from gui.plots.statistic.panels import ChartPanel, TablePanel
        from gui.plots.statistic.window import StatWindow
        # the window asks for periods ending now: one frozen 'now', at least 10 min away from a full hour, so the
        # data of this hour and of 5 h before stays in place for the whole test (no hour change, no load effect)
        fixed = time.time()
        if 3600 - fixed % 3600 < 600:
            fixed -= 1200
        self.clock = lambda: fixed
        self.sec.snap['hours'] = [hour(hour_floor(fixed), {'axip:crc_error': 3, 'telnet:tcp_connect': 2})]
        self.write('hours', [hour(hour_floor(fixed) - 5 * 3600, {'telnet:login_fail': 2}, bans=1)])
        self.write('audit', [{'t': fixed - 600, 'service': 'web_sys', 'action': 'login', 'call': 'MD3ADM',
                              'ip': IP_B}])
        self.sec.snap['login_waits'] = [{'service': 'prp', 'call': 'MD2PRP', 'fails': 6, 'left': 59.0}]
        hub = StatisticsHub(None, factories=())
        hub.register(self.prov)
        core = SimpleNamespace(get_statistics=lambda: hub)
        manager = SimpleNamespace(stat_sec=None)
        root_win = SimpleNamespace(main_win=root, toplevel_manager=manager, get_PH_mainGUI=lambda: core,
                                                                            get_ui_client=lambda: stats_facade(core))
        win = StatWindow(root_win, manager_attr='stat_sec')
        try:
            views = [v['id'] for v in win.model.describe('security')['views']]
            self.assertEqual(views, ['overview', 'services', 'bans', 'profile', 'audit'])
            for view in views:
                self.assertTrue(win.model.select('security', view), view)
                end = time.monotonic() + 60          # wall limit only for a hanging test; done = nothing pending
                while time.monotonic() < end and win._pending:
                    root.update()
                    time.sleep(0.02)
                root.update()
                self.assertEqual(win._pending, 0, view)
                self.assertTrue(win._widgets, view)
                for idx, widget in win._widgets.items():
                    if isinstance(widget, ChartPanel):
                        self.assertIsNotNone(widget.result, (view, idx))
                    elif isinstance(widget, TablePanel):
                        self.assertIsNotNone(widget.tree, (view, idx))
        finally:
            win.destroy_win()
            hub.stop(timeout=2.0)
            root.destroy()


if __name__ == '__main__':
    unittest.main()
