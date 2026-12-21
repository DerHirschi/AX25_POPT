"""Statistics window view model (DEV-Statistik S4a): Tk-free, period/zoom/compare, hub requests."""
import ast
import unittest
from datetime import datetime

from core.statistics.hub import StatisticsHub
from core.statistics.provider import StatProvider
from core.statistics.types import MetricDef, PanelDef, TableDef, ColumnDef, ViewDef
from gui.plots.statistic import model as m
from gui.plots.statistic.model import AUDIT, OVERVIEW, StatViewModel

NOW = datetime(2026, 12, 19, 12, 0, 0).timestamp()
H = 3600.0


class _Prov(StatProvider):
    id = 'ports'
    title_key = 'stat_area_ports'
    order = 10

    def metrics(self):
        return [MetricDef('frames', 'k', 'count', 'counter', 'port')]

    def tables(self):
        return [TableDef('types', 'k', [ColumnDef('type', 'k', 'text')])]

    def views(self):
        return [ViewDef('traffic', 'v_traffic', [PanelDef('stacked', ['n_I', 'n_UI']),
                                                 PanelDef('pie', ['types']),
                                                 PanelDef('table', ['types'], {'top': 20})]),
                ViewDef('profile', 'v_profile', [PanelDef('heatmap', ['frames'])]),
                ViewDef('rtt', 'v_rtt', [PanelDef('timeseries', ['frames'], {'by_entity': True,
                                                                             'events': ['link_down']}),
                                         PanelDef('histogram', ['types'])])]


class _Off(StatProvider):
    id = 'routing'
    title_key = 'stat_area_routing'
    order = 40

    def available(self):
        return False, 'stat_no_routing'

    def views(self):
        raise AssertionError('views of an unavailable provider must not be asked')


def _model():
    hub = StatisticsHub(None, factories=())
    hub.register(_Prov())
    hub.register(_Off())
    clock = [NOW]
    vm = StatViewModel(hub, clock=lambda: clock[0])
    changes = []
    vm.subscribe(changes.append)
    return vm, clock, changes


class TestTkFree(unittest.TestCase):
    def test_model_imports_no_tk(self):
        tree = ast.parse(open(m.__file__, encoding='utf-8').read())
        names = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names += [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom):
                names.append(node.module or '')
        bad = [n for n in names if n.split('.')[0] in ('tkinter', 'matplotlib', 'gui', 'PIL')]
        self.assertEqual(bad, [])


class TestNavigation(unittest.TestCase):
    def test_nav_overview_first_unavailable_greyed(self):
        vm, _, _ = _model()
        nav = vm.nav()
        self.assertEqual([n['id'] for n in nav], [OVERVIEW, AUDIT, 'ports', 'routing'])
        self.assertEqual([v['id'] for v in nav[2]['views']], ['traffic', 'profile', 'rtt'])
        self.assertEqual((nav[3]['available'], nav[3]['reason'], nav[3]['views']),
                         (False, 'stat_no_routing', []))

    def test_select_first_view_and_unknown(self):
        vm, _, changes = _model()
        self.assertTrue(vm.select('ports'))
        self.assertEqual((vm.area, vm.view_id), ('ports', 'traffic'))
        self.assertTrue(vm.select('ports', 'nope'))
        self.assertEqual(vm.view_id, 'traffic')
        self.assertFalse(vm.select('routing'))
        self.assertEqual(vm.area, 'ports')
        self.assertEqual(changes, ['view'])


class TestPeriod(unittest.TestCase):
    def test_default_24h_and_presets(self):
        vm, _, changes = _model()
        self.assertEqual((vm.end - vm.start, vm.period_name), (24 * H, '24h'))
        vm.set_period('7d')
        self.assertEqual(vm.span, 7 * 24 * H)
        vm.set_period('all')
        self.assertEqual(vm.span, m.ALL_FALLBACK_DAYS * 86400)
        self.assertEqual(changes, ['range', 'range'])
        with self.assertRaises(ValueError):
            vm.set_period('2w')

    def test_all_uses_oldest(self):
        hub = StatisticsHub(None, factories=())
        vm = StatViewModel(hub, clock=lambda: NOW, oldest=lambda: NOW - 40 * 86400)
        vm.set_period('all')
        self.assertEqual(vm.start, NOW - 40 * 86400)

    def test_zoom_shift_back(self):
        vm, clock, _ = _model()
        vm.zoom(NOW - 2 * H, NOW - 4 * H)                       # reversed: swapped
        self.assertEqual((vm.start, vm.end, vm.period_name), (NOW - 4 * H, NOW - 2 * H, ''))
        vm.shift(-1)
        self.assertEqual((vm.start, vm.end), (NOW - 6 * H, NOW - 4 * H))
        vm.shift(+1)
        vm.shift(+1)                                            # not past now
        self.assertEqual((vm.start, vm.end), (NOW - 2 * H, NOW))
        for _ in range(4):
            self.assertTrue(vm.back())
        self.assertEqual((vm.period_name, vm.span), ('24h', 24 * H))
        self.assertFalse(vm.back())

    def test_range_minimum_and_future(self):
        vm, _, _ = _model()
        vm.set_range(NOW - 10, NOW + 3 * H)
        self.assertEqual((vm.start, vm.end), (NOW - m.MIN_SPAN, NOW))

    def test_refresh_follows_clock_only_for_presets(self):
        vm, clock, _ = _model()
        clock[0] += 600
        vm.refresh()
        self.assertEqual(vm.end, NOW + 600)
        self.assertFalse(vm.can_back)
        vm.set_range(NOW - H, NOW)
        clock[0] += 600
        vm.refresh()
        self.assertEqual(vm.end, NOW)

    def test_history_bounded(self):
        vm, _, _ = _model()
        for i in range(m.HISTORY_MAX + 5):
            vm.set_range(NOW - (i + 2) * H, NOW - H)
        self.assertEqual(len(vm._history), m.HISTORY_MAX)


class TestCompare(unittest.TestCase):
    def test_prev_and_year(self):
        vm, _, _ = _model()
        vm.set_compare('prev')
        self.assertEqual(vm.compare_range(), (NOW - 48 * H, NOW - 24 * H))
        vm.set_compare('year')
        start, end = vm.compare_range()
        self.assertEqual(datetime.fromtimestamp(end), datetime(2025, 12, 19, 12, 0, 0))
        vm.set_compare('')
        self.assertIsNone(vm.compare_range())
        with self.assertRaises(ValueError):
            vm.set_compare('week')

    def test_year_from_29_february(self):
        vm, _, _ = _model()
        vm.set_range(datetime(2024, 2, 28).timestamp(), datetime(2024, 2, 29, 12).timestamp())
        vm.set_compare('year')
        self.assertEqual(datetime.fromtimestamp(vm.compare_range()[1]), datetime(2023, 2, 28, 12))


class TestRequests(unittest.TestCase):
    def test_overview(self):
        vm, _, _ = _model()
        self.assertEqual([(r.kind, r.provider_id) for r in vm.requests()], [('kpis', ''), ('events', '')])
        vm.set_compare('prev')
        reqs = vm.requests()
        self.assertEqual((reqs[-1].kind, reqs[-1].compare, reqs[-1].args['end']), ('kpis', True, vm.start))

    def test_view_panels(self):
        vm, _, _ = _model()
        vm.select('ports')
        vm.set_entities([1, '0', 1])
        vm.set_resolution('minute')
        reqs = vm.requests()
        self.assertEqual([(r.panel, r.kind) for r in reqs], [(0, 'series'), (1, 'table'), (2, 'table')])
        q = reqs[0].args['query']
        self.assertEqual((q.metric_ids, q.entity_ids, q.resolution, q.start), (['n_I', 'n_UI'], ['0', '1'],
                                                                              'minute', vm.start))
        self.assertEqual((reqs[2].args['table_id'], reqs[2].args['limit']), ('types', 20))

    def test_compare_only_for_series(self):
        vm, _, _ = _model()
        vm.select('ports')
        vm.set_compare('prev')
        cmp_reqs = [r for r in vm.requests() if r.compare]
        self.assertEqual([(r.panel, r.kind) for r in cmp_reqs], [(0, 'series')])
        self.assertEqual(cmp_reqs[0].args['query'].end, vm.start)

    def test_heatmap_always_hourly_no_compare(self):
        vm, _, _ = _model()
        vm.select('ports', 'profile')
        vm.set_resolution('day')
        vm.set_compare('year')
        reqs = [r for r in vm.requests() if r.kind == 'series']
        self.assertEqual(len(reqs), 1)
        self.assertEqual(reqs[0].args['query'].resolution, 'hour')

    def test_requests_usable_by_hub_cached(self):
        vm, _, _ = _model()
        vm.select('ports')
        hub = vm._hub
        for req in vm.requests():
            StatisticsHub._cache_key(req.kind, req.provider_id, req.args)       # hashable args
            self.assertIn(req.kind, ('series', 'table', 'kpis', 'events', 'entities'))

    def test_entity_list_and_events_requested(self):
        vm, _, _ = _model()
        vm.select('ports', 'rtt')
        vm.set_entities(['MD1AAA'])
        vm.set_compare('prev')
        reqs = vm.requests()
        self.assertEqual([(r.panel, r.kind, r.compare) for r in reqs],
                         [(m.ENTITY_PANEL, 'entities', False), (0, 'events', False), (0, 'series', False),
                          (1, 'table', False), (0, 'series', True)])
        self.assertEqual(reqs[0].args, {'entity_type': 'port', 'start': vm.start, 'end': vm.start + 86400})
        self.assertEqual(reqs[1].args['kinds'], ['link_down'])
        self.assertEqual(reqs[3].args['table_id'], 'types')                 # histogram reads a table
        vm.select('ports', 'traffic')                                       # n_I/n_UI: no entity type
        self.assertNotIn('entities', [r.kind for r in vm.requests()])

    def test_entities_reset_to_all(self):
        vm, _, changes = _model()
        vm.select('ports')
        vm.set_entities(['0'])
        vm.set_entities(None)
        self.assertIsNone(vm.entities())
        self.assertEqual(changes, ['view', 'entities', 'entities'])


    def test_selection_per_entity_type(self):
        """ one provider, two entity types (sensors: 'sensor', 'host_sensor'): each view keeps its own """
        class _Two(StatProvider):
            id = 'sensors'
            title_key = 'stat_area_sensors'
            order = 80

            def metrics(self):
                return [MetricDef('temperature', 'k', 'temperature', 'gauge', 'sensor'),
                        MetricDef('load', 'k', 'number', 'gauge', 'host_sensor')]

            def views(self):
                return [ViewDef('env', 'v', [PanelDef('timeseries', ['temperature'], {'by_entity': True})]),
                        ViewDef('sys', 'v', [PanelDef('timeseries', ['load'], {'by_entity': True})])]
        hub = StatisticsHub(None, factories=())
        hub.register(_Two())
        vm = StatViewModel(hub, clock=lambda: NOW)
        vm.select('sensors', 'env')
        vm.set_entities(['bme280.temp'])
        vm.select('sensors', 'sys')
        self.assertIsNone(vm.entities())
        q = [r for r in vm.requests() if r.kind == 'series'][0].args['query']
        self.assertIsNone(q.entity_ids)
        vm.set_entities(['cpu.load'])
        vm.select('sensors', 'env')
        self.assertEqual(vm.entities(), ['bme280.temp'])
        self.assertEqual(vm.entities('sensors', 'host_sensor'), ['cpu.load'])

if __name__ == '__main__':
    unittest.main()
