"""Route audit R1 (PRIO 73, planung/ROUTEN_AUDIT/PLAN.md): RouteProvider/area in the hub, the provider
'ax25_routes' from a stand-in MH list and connect history, the Tk-free window model and the CSV rules.
Invented calls (MD<n>xxx) and RFC 5737 addresses only."""
import unittest
from datetime import datetime, timedelta
from types import SimpleNamespace

from core.statistics.ax25_routes_provider import Ax25RoutesProvider, connect_ok, route_id, split_id
from core.statistics.hub import DEFAULT_PROVIDERS, StatisticsHub
from core.statistics.provider import ROUTE_COLUMNS, RouteProvider, StatProvider

NOW = datetime(2026, 12, 21, 12, 0)
COL = {c: i for i, c in enumerate(ROUTE_COLUMNS)}


def ent(call, route, all_routes, last):
    return SimpleNamespace(own_call=call, route=route, all_routes=all_routes, last_seen=last)


def conn(t, call, via, disco=False, dur=0, rx=0, incoming=False, port=1, inter=False):
    return {'time': t, 'port_id': port, 'from_call': call, 'via': via, 'disco': disco,
            'duration': timedelta(seconds=dur), 'rx_bytes_n': rx, 'tx_bytes_n': 0, 'conn_incoming': incoming,
            'inter_connect': inter}


class FakeMH:
    def __init__(self):
        # heard: MD1AAA's frames came MD1AAA -> MD9DIG -> MD8DIG -> us; earlier also direct
        self.MH_db = {1: {'MD1AAA': ent('MD1AAA', ['MD9DIG', 'MD8DIG'], [[], ['MD9DIG', 'MD8DIG']],
                                         NOW - timedelta(minutes=5))},
                      2: {'MD2BBB': ent('MD2BBB', [], [[]], NOW - timedelta(hours=2))}}
        self.hist = [
            conn(NOW - timedelta(hours=3), 'MD1AAA', ['MD8DIG', 'MD9DIG']),
            conn(NOW - timedelta(hours=3) + timedelta(minutes=5), 'MD1AAA', ['MD8DIG', 'MD9DIG'], True, 300, 900),
            conn(NOW - timedelta(hours=2), 'MD1AAA', ['MD8DIG', 'MD9DIG']),
            conn(NOW - timedelta(hours=2) + timedelta(seconds=8), 'MD1AAA', ['MD8DIG', 'MD9DIG'], True, 8, 0),
            conn(NOW - timedelta(hours=1), 'MD3CCC', ['MD7DIG*'], incoming=True, port=1),
            conn(NOW - timedelta(minutes=30), 'MD4DDD', [], inter=True),
        ]

    def get_conn_hist_range(self, since, until):
        return [e for e in self.hist if since <= e['time'] < until]


def provider(mh=None):
    mh = mh or FakeMH()
    ports = {1: SimpleNamespace(portname='KISS1'), 2: SimpleNamespace(portname='AXIP')}
    return Ax25RoutesProvider(lambda: mh, lambda: ports, clock=lambda: NOW.timestamp())


START, END = (NOW - timedelta(days=1)).timestamp(), NOW.timestamp()


class TestBase(unittest.TestCase):
    def test_route_provider_defaults(self):
        prov = RouteProvider()
        self.assertEqual((prov.area, prov.routes(0, 1), prov.route_detail('x', 0, 1), prov.facts()),
                         ('routes', None, None, {}))
        self.assertEqual(StatProvider.area, 'stats')
        self.assertEqual(provider().describe()['area'], 'routes')

    def test_hub_area_and_statistics_window_hides_routes(self):
        from gui.plots.statistic.model import StatViewModel
        hub = StatisticsHub(None, factories=())
        hub.register(provider())
        info = hub.providers()
        self.assertEqual([(p['id'], p['area']) for p in info], [('ax25_routes', 'routes')])
        self.assertNotIn('ax25_routes', [a['id'] for a in StatViewModel(hub).nav()])
        self.assertIn('core.statistics.ax25_routes_provider:make', DEFAULT_PROVIDERS)
        table = hub.run_job('routes', 'ax25_routes', {'start': START, 'end': END})
        self.assertTrue(table.rows)
        rid = table.rows[0][COL['id']]
        self.assertIsNotNone(hub.run_job('route_detail', 'ax25_routes', {'route_id': rid, 'start': START,
                                                                          'end': END}))
        self.assertIsNone(hub.routes('nothing', START, END))

    def test_missing_provider_module_is_quiet(self):
        # a provider of another branch that is not merged yet: INFO, no exception in the log
        hub = StatisticsHub(None, factories=('core.statistics.no_such_module_x:make',))
        with self.assertLogs(level='INFO') as logs:
            self.assertEqual(hub.providers(), [])
        self.assertFalse(any(r.levelname in ('ERROR', 'WARNING') for r in logs.records))
        self.assertIn('core.routing.route_stat_provider:make', DEFAULT_PROVIDERS)


class TestAx25Routes(unittest.TestCase):
    def rows(self, **filters):
        return {(r[COL['port']], r[COL['target']], tuple(r[COL['path']])): r
                for r in provider().routes(START, END, filters or None).rows}

    def test_heard_turned_round_and_merged_with_connects(self):
        rows = self.rows()
        key = ('1 KISS1', 'MD1AAA', ('MD8DIG', 'MD9DIG'))
        self.assertIn(key, rows)                     # heard MD9DIG,MD8DIG -> from us MD8DIG,MD9DIG
        row = rows[key]
        self.assertEqual((row[COL['connects']], row[COL['ok']], row[COL['quality']]), (2, 1, 50.0))
        self.assertEqual(row[COL['heard']], (NOW - timedelta(minutes=5)).timestamp())
        self.assertEqual(row[COL['last']], row[COL['heard']])
        direct = rows[('1 KISS1', 'MD1AAA', ())]
        self.assertIsNone(direct[COL['heard']])      # an older route: no time known (E1 follows in R2)
        self.assertIsNone(direct[COL['connects']])
        self.assertIn(('1 KISS1', 'MD3CCC', ('MD7DIG',)), rows)      # '*' removed
        self.assertNotIn('MD4DDD', {k[1] for k in rows})              # inter connect not counted
        self.assertEqual(rows[('2 AXIP', 'MD2BBB', ())][COL['heard']], (NOW - timedelta(hours=2)).timestamp())

    def test_filters(self):
        self.assertEqual({k[1] for k in self.rows(port='2')}, {'MD2BBB'})
        self.assertEqual({k[1] for k in self.rows(port='1 KISS1')}, {'MD1AAA', 'MD3CCC'})
        self.assertEqual({k[1] for k in self.rows(search='md7')}, {'MD3CCC'})
        self.assertEqual(self.rows(search='MD9DIG').keys(), {('1 KISS1', 'MD1AAA', ('MD8DIG', 'MD9DIG'))})

    def test_kpis_and_detail(self):
        prov = provider()
        kpis = {k.id: k.value for k in prov.kpis(START, END)}
        self.assertEqual(kpis, {'routes': 4.0, 'used': 2.0, 'via_digi': 2.0, 'weak': 0.0})
        detail = prov.route_detail(route_id(1, 'MD1AAA', ['MD8DIG', 'MD9DIG']), START, END)
        self.assertEqual(detail['chain'], ['*', 'MD8DIG', 'MD9DIG', 'MD1AAA'])
        self.assertEqual([r[1] for r in detail['rows']], ['ra_d_connect_out', 'ra_d_connect_out', 'ra_d_heard'])
        self.assertEqual([r[2].get('state') for r in detail['rows'][:2]], ['ra_d_ok', 'ra_d_failed'])
        self.assertEqual(detail['facts']['hops'], 2)
        self.assertIsNone(prov.route_detail('broken', START, END))

    def test_without_mh(self):
        prov = Ax25RoutesProvider(lambda: None)
        self.assertEqual(prov.available(), (False, 'stat_no_mh'))
        self.assertIsNone(prov.routes(START, END))
        self.assertEqual(prov.kpis(START, END), [])

    def test_broken_source_is_logged(self):
        # AP-10: a failing MH list says so in the log (throttled), the provider answers 'no data'
        def broken():
            raise RuntimeError('broken MH')
        prov = Ax25RoutesProvider(broken)
        with self.assertLogs('PoPT', level='WARNING') as logs:
            self.assertEqual(prov.available(), (False, 'stat_no_mh'))
        self.assertIn('ax25_routes: reading MH list failed', logs.output[0])

    def test_ids_and_success_rule(self):
        self.assertEqual(split_id(route_id(3, 'MD1AAA', ['MD8DIG'])), (3, 'MD1AAA', ['MD8DIG']))
        self.assertEqual(split_id('x'), (None, '', []))
        self.assertTrue(connect_ok({'duration': 31, 'rx_bytes_n': 1}))
        self.assertFalse(connect_ok({'duration': 300, 'rx_bytes_n': 0, 'tx_bytes_n': 0}))
        self.assertFalse(connect_ok({'duration': timedelta(seconds=10), 'tx_bytes_n': 50}))


class TestModel(unittest.TestCase):
    def model(self):
        from gui.route_audit.model import RouteAuditModel
        hub = StatisticsHub(None, factories=())
        hub.register(provider())
        vm = RouteAuditModel(hub, clock=lambda: NOW.timestamp())
        changes = []
        vm.subscribe(changes.append)
        return vm, changes

    def test_nav_requests_filters(self):
        from gui.route_audit.model import OVERVIEW, SUGGESTIONS
        vm, changes = self.model()
        self.assertEqual([a['id'] for a in vm.nav()], [OVERVIEW, 'ax25_routes', SUGGESTIONS])
        self.assertEqual([(r.kind, r.provider_id) for r in vm.requests()],
                         [('kpis', 'ax25_routes'), ('suggestions', '')])
        self.assertTrue(vm.select('ax25_routes'))
        self.assertFalse(vm.select('nothing'))
        vm.set_filter('1', 'MD1')
        vm.set_filter('1', 'MD1')
        vm.select_route('1|MD1AAA|')
        reqs = vm.requests()
        self.assertEqual([r.kind for r in reqs], ['kpis', 'routes', 'route_detail'])
        self.assertEqual(reqs[1].args['filters'], {'port': '1', 'search': 'MD1'})
        self.assertEqual(changes, ['area', 'filter', 'route'])
        with self.assertRaises(ValueError):
            vm.set_period('5y')
        vm.set_period('30d')
        self.assertAlmostEqual(vm.end - vm.start, 30 * 86400, delta=7200)

    def test_export_rows(self):
        from gui.route_audit.model import export_rows
        rows = [['id1', 'MD1AAA', ['MD8DIG', 'MD9DIG'], '1 KISS1', 1.0, None, 2, 1, 50.0],
                ['id2', 'MD9DIG', [], 'AXIP 192.0.2.7', 2.0, 2.0, None, None, None]]
        anon = export_rows(rows, False, 'direct', mask_host=lambda h: 'host-x')
        self.assertEqual(anon[0][:2], ['Station 1', 'Station 2 > Station 3'])
        self.assertEqual(anon[1][:3], ['Station 3', 'direct', 'AXIP host-x'])
        self.assertNotIn('MD', repr(anon))
        named = export_rows(rows, True, 'direct', mask_host=lambda h: 'host-x')
        self.assertEqual(named[0][:2], ['MD1AAA', 'MD8DIG > MD9DIG'])
        self.assertNotIn('192.0.2.7', repr(named))
        self.assertEqual(named[0][3:], [1.0, None, 2, 1, 50.0, ''])

    def test_suggestions_area(self):
        from gui.route_audit.model import SUGGESTIONS
        vm, changes = self.model()
        self.assertTrue(vm.select(SUGGESTIONS))
        first = vm.requests()
        self.assertEqual([(r.kind, r.args['force'], r.args['with_hidden']) for r in first],
                         [('suggestions', True, False)])
        again = vm.requests()[0]
        self.assertFalse(again.args['force'])                       # forced once, on opening
        self.assertEqual(again.args['rev'], first[0].args['rev'])
        vm.set_show_hidden(True)
        vm.suggestions_changed()
        last = vm.requests()[0]
        self.assertTrue(last.args['with_hidden'])
        self.assertGreater(last.args['rev'], first[0].args['rev'])  # new cache key after hide/unhide
        vm.select_suggestion('A1|ax25|MD1AAA|P1')
        self.assertEqual(vm.tabs(), [])
        self.assertEqual(changes, ['area', 'filter', 'filter', 'suggestion'])


class TestTexts(unittest.TestCase):
    def test_route_audit_texts(self):
        import re
        from cfg.string_tab_stat import STR_TABLE_STAT
        src = ''
        for path in ('gui/route_audit/window.py', 'core/statistics/ax25_routes_provider.py',
                     'gui/route_audit/model.py', 'core/route_audit/rules.py'):
            with open(path, encoding='utf-8') as file:
                src += file.read()
        keys = set(re.findall(r"'(ra_[a-z0-9_]+)'", src))
        self.assertGreater(len(keys), 20)
        for key in sorted(keys):
            self.assertIn(key, STR_TABLE_STAT, key)
            self.assertEqual(len(STR_TABLE_STAT[key]), 11, key)
        for text in STR_TABLE_STAT['ra_d_connect_in'] + STR_TABLE_STAT['ra_d_connect_out']:
            text.format(state='x')
        # keys of the NET/ROM provider (DEV-NetRom, core/routing/route_stat_provider.py)
        for key in ('ra_kind_netrom', 'ra_d_nr_best', 'ra_d_nr_more', 'ra_d_nr_node_up', 'ra_d_nr_node_down',
                    'ra_d_nr_link', 'ra_d_nr_check', 'ra_k_nr_destinations', 'ra_k_nr_alternatives',
                    'ra_k_nr_best_changes', 'ra_k_nr_dead'):
            self.assertEqual(len(STR_TABLE_STAT[key]), 11, key)
            for text in STR_TABLE_STAT[key]:
                text.format(old='a', new='b', more=2, text='t')



class TestDetailOneStation(unittest.TestCase):
    """ Bug hunt many stations: route_detail built the heard map of every station (7 s per click on pi1 with
    60 000 stations). Now only the clicked station; the result is the same as from the full map. """

    def test_same_detail_as_full_map(self):
        from unittest import mock
        mh = FakeMH()
        mh.path_stats = lambda: {(1, 'MD1AAA'): {'MD8DIG,MD9DIG': (NOW - timedelta(days=2), NOW, 7), '': (
            NOW - timedelta(days=9), NOW - timedelta(days=1), 3)}, (2, 'MD2BBB'): {'': (NOW, NOW, 1)}}
        prov = provider(mh)
        rows = prov.routes(START, END).rows
        self.assertTrue(rows)
        full_heard, full_stats = Ax25RoutesProvider._heard, Ax25RoutesProvider._path_stats
        for row in rows:
            fast = prov.route_detail(row[0], START, END)
            with mock.patch.object(Ax25RoutesProvider, '_heard',
                                   lambda self, mh, stats=None, only=None: full_heard(self, mh, None)), \
                    mock.patch.object(Ax25RoutesProvider, '_path_stats',
                                      lambda self, mh, only=None: full_stats(self, mh)):
                slow = prov.route_detail(row[0], START, END)
            self.assertEqual(fast, slow, row[0])

    def test_only_reads_the_station(self):
        mh = FakeMH()
        prov = provider(mh)
        heard = prov._heard(mh, only=(1, 'MD1AAA'))
        self.assertTrue(heard)
        self.assertEqual({(k[0], k[1]) for k in heard}, {(1, 'MD1AAA')})


if __name__ == '__main__':
    unittest.main()
