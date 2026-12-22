"""Route audit live findings (PRIO 73, core/statistics/route_findings.py): rules dead / flap / echo / hops with
positive, negative and border cases; the view model's sub tabs and requests; the neighbour CSV rows.
Invented calls only (MD<n>xxx), no network, no Tk."""
import unittest

from core.statistics import route_findings as rf
from core.statistics.provider import RouteProvider
from core.statistics.types import ColumnDef, Table, TableDef


def nbr(name='MD1AAA', **values):
    row = dict({c: 0 for c in rf.NEIGHBOUR_COLUMNS}, nbr=name, port='AXIP', last=None, peak_h=None)
    row.update(values)
    return [row[c] for c in rf.NEIGHBOUR_COLUMNS]


class TestRules(unittest.TestCase):
    def test_dead(self):
        self.assertEqual(rf.neighbour_findings(nbr(tries=31, tries_failed=31)), ('dead',))
        self.assertEqual(rf.neighbour_findings(nbr(tries=10, tries_failed=10)), ('dead',))        # border
        self.assertEqual(rf.neighbour_findings(nbr(tries=9, tries_failed=9)), ())
        self.assertEqual(rf.neighbour_findings(nbr(tries=40, tries_failed=20, ups=1)), ())      # came up once
        # below one hour only 'dead?' (PoPT's own backoff makes at most 12 attempts an hour)
        self.assertEqual(rf.neighbour_findings(nbr(tries=12, tries_failed=12), hours=0.5), ('dead_maybe',))

    def test_flap_peak_and_rate(self):
        self.assertEqual(rf.neighbour_findings(nbr(flaps=6, peak_h=6)), ('flap',))
        self.assertEqual(rf.neighbour_findings(nbr(flaps=5, peak_h=5)), ('flap',))                # border
        self.assertEqual(rf.neighbour_findings(nbr(flaps=4, peak_h=4, ups=5, downs=5)), ())     # ups+downs no flaps
        # 7 days with 20 flaps, all in one hour: the peak counts, not the mean
        self.assertEqual(rf.neighbour_findings(nbr(flaps=20, peak_h=20), hours=168), ('flap',))
        # without peak_h: mean per hour of the range (at least one hour)
        self.assertEqual(rf.neighbour_findings(nbr(flaps=5), hours=1), ('flap',))
        self.assertEqual(rf.neighbour_findings(nbr(flaps=5), hours=0.2), ('flap',))
        self.assertEqual(rf.neighbour_findings(nbr(flaps=5), hours=2), ())
        self.assertEqual(rf.neighbour_findings(nbr(), hours=0), ())

    def test_echo_only_marked_on_p11_or_pingpong(self):
        self.assertEqual(rf.neighbour_findings(nbr(echo=186)), ())              # TNN: echoes by the hundreds
        self.assertEqual(rf.neighbour_findings(nbr(echo=186, pingpong=None, p11=None)), ())
        self.assertEqual(rf.neighbour_findings(nbr(echo=3, pingpong=1)), ('echo',))
        self.assertEqual(rf.neighbour_findings(nbr(echo=0, p11=1)), ('echo',))

    def test_several_and_odd_values(self):
        row = nbr(tries_failed=12, flaps=6, peak_h=6, echo=50, p11=2)
        self.assertEqual(rf.neighbour_findings(row), ('dead', 'flap', 'echo'))
        self.assertEqual(rf.neighbour_findings(rf.as_dict(row)), ('dead', 'flap', 'echo'))
        self.assertEqual(rf.neighbour_findings(['MD1AAA', 'AXIP', 'x', None]), ())           # short, odd row
        self.assertEqual(rf.as_dict(['MD1AAA'])['peak_h'], None)

    def test_hops(self):
        for hops, tt, assumed, state, text in (
                (3, 50, False, '', '3'), (9, 50, False, '', '9'), (10, 50, False, 'unknown', '10?'),
                (11, 50, False, 'unknown', '11?'), (12, 50, False, '', '12'), (30, 50, False, '', '30'),
                (31, 50, False, 'unreachable', '∞'), (30, 60000, False, 'unreachable', '∞'),
                (2, 60000, False, 'unreachable', '∞'), (None, None, False, '', '–'),
                (136, 100, False, 'unreachable', '∞'), (10, 50, True, 'assumed', '(10)'),
                (31, None, True, 'unreachable', '∞')):
            self.assertEqual(rf.hops_state(hops, tt, assumed=assumed), state, (hops, tt, assumed))
            self.assertEqual(rf.hops_text(hops, tt, assumed=assumed), text, (hops, tt, assumed))
        self.assertEqual(rf.hops_state(25, max_lt=20), 'unreachable')

    def test_summary(self):
        rows = [nbr('MD1AAA', tries_failed=31), nbr('MD2BBB', peak_h=7, echo=186, pingpong=2), nbr('MD3CCC'),
                nbr('MD4DDD', tries_failed=12)]
        self.assertEqual(rf.summary(rows, ['unknown', 'unknown', '', 'assumed', 'unreachable']),
                         {'dead': 2, 'flap': 1, 'echo': 1, 'hops_unknown': 2})
        self.assertEqual(rf.summary(rows, (), hours=0.5)['dead'], 2)            # 'dead?' counts as dead
        self.assertEqual(rf.summary(None), {'dead': 0, 'flap': 0, 'echo': 0, 'hops_unknown': 0})
        self.assertEqual(rf.hours_of(0, 1800), 0.5)
        self.assertEqual(rf.hours_of(0, 7 * 86400), 168.0)


class FakeNetRom(RouteProvider):
    """ the contract with DEV-NetRom: routes with 'hops', table NEIGHBOUR_TABLE and a further table """
    id = 'nr_fake'
    title_key = 'ra_kind_netrom'
    route_kind = 'netrom'

    def __init__(self, neighbours=None, routes=None):
        self.neighbours = neighbours if neighbours is not None else [
            nbr('MD9DED', tries=31, tries_failed=31, last=1000.0),
            nbr('MD9FLP', tries=9, tries_failed=2, ups=7, downs=7, flaps=6, peak_h=6, echo=186, pingpong=2,
                last=2000.0),
            nbr('MD9OK', echo=3)]
        self.route_rows = routes if routes is not None else [
            ['MD5AAA|MD9FLP|0', 'MD5AAA', ['MD9FLP'], '0 AXIP', 1.0, 1.0, None, None, 80.0, 10, False],
            ['MD5BBB|MD9OK|0', 'MD5BBB', ['MD9OK'], '0 AXIP', 1.0, 1.0, None, None, 60.0, 3],
            ['MD5CCC|MD9OK|0', 'MD5CCC', ['MD9OK'], '0 AXIP', 1.0, 1.0, None, None, 0.0, 31],
            ['MD5DDD||0', 'MD5DDD', [], '0 AXIP', 1.0, 1.0, None, None, 90.0],          # no 'hops'
            ['MD5EEE|MD9OK|0', 'MD5EEE', ['MD9OK'], '0 AXIP', 1.0, 1.0, None, None, 50.0, 10, True]]

    def available(self):
        return True, ''

    def tables(self):
        return [TableDef('routes', 'ra_t_routes', [ColumnDef('target', 'ra_c_target', 'text')], public=False),
                TableDef(rf.NEIGHBOUR_TABLE, 'ra_t_suspect_neighbours',
                         [ColumnDef(c, 'ra_lb_c_' + c) for c in rf.NEIGHBOUR_COLUMNS], public=False),
                TableDef('suspect_targets', 'ra_lb_c_finding',
                         [ColumnDef('target', 'ra_c_target', 'text'), ColumnDef('changes', 'ra_c_connects'),
                          ColumnDef('last', 'ra_c_last', 'time')], public=False)]

    def table(self, table_id, start, end, entity_ids=None, limit=200):
        if table_id == rf.NEIGHBOUR_TABLE:
            return Table(table_id, [list(r) for r in self.neighbours])
        if table_id == 'suspect_targets':
            return Table(table_id, [['MD5AAA', 17, 1500.0], ['MD5BBB', None, None]])
        return None

    def routes(self, start, end, filters=None):
        return Table('routes', [list(r) for r in self.route_rows])

    def route_detail(self, route_id, start, end):
        return {'chain': ['*'] + route_id.split('|')[1:2] + [route_id.split('|')[0]], 'rows': [], 'facts': {}}

    def kpis(self, start, end):
        return []


class TestModel(unittest.TestCase):
    def model(self, prov=None):
        from core.statistics.hub import StatisticsHub
        from gui.route_audit.model import RouteAuditModel
        hub = StatisticsHub(None, factories=())
        hub.register(prov or FakeNetRom())
        self.addCleanup(hub.stop, timeout=2.0)
        vm = RouteAuditModel(hub, clock=lambda: 86400.0 * 30)
        changes = []
        vm.subscribe(changes.append)
        return vm, changes

    def test_tabs_and_requests(self):
        from gui.route_audit.model import OVERVIEW, ROUTES_TAB
        vm, changes = self.model()
        self.assertEqual(vm.tabs(), [])
        self.assertTrue(vm.select('nr_fake'))
        self.assertEqual(vm.tabs(), [(ROUTES_TAB, 'ra_tab_routes'), (rf.NEIGHBOUR_TABLE, 'ra_t_suspect_neighbours'),
                                     ('suspect_targets', 'ra_lb_c_finding')])
        self.assertTrue(vm.has_findings())
        reqs = vm.requests()
        self.assertEqual([(r.kind, r.args.get('table_id')) for r in reqs],
                         [('kpis', None), ('routes', None), ('table', rf.NEIGHBOUR_TABLE)])
        self.assertFalse(vm.select_tab('nothing'))
        self.assertTrue(vm.select_tab('suspect_targets'))
        self.assertTrue(vm.select_tab('suspect_targets'))
        self.assertEqual([r.args.get('table_id') for r in vm.requests() if r.kind == 'table'],
                         [rf.NEIGHBOUR_TABLE, 'suspect_targets'])
        self.assertEqual(changes, ['area', 'tab'])
        vm.select(OVERVIEW)
        self.assertEqual(vm.tab, ROUTES_TAB)
        self.assertFalse(vm.has_findings())

    def test_provider_without_findings(self):
        from tests.test_route_audit import provider
        vm, _changes = self.model(provider())
        vm.select('ax25_routes')
        self.assertEqual(vm.tabs(), [('routes', 'ra_tab_routes')])
        self.assertFalse(vm.has_findings())
        self.assertEqual([r.kind for r in vm.requests()], ['kpis', 'routes'])

    def test_neighbour_view_and_export(self):
        from gui.route_audit.model import export_neighbour_rows, hops_states, neighbour_view, route_hops
        prov = FakeNetRom()
        prov.neighbours.append(nbr('MD9ECO', echo=25, p11=1, port='AXIP 192.0.2.9'))
        view = neighbour_view(prov.neighbours, 1.0)
        self.assertEqual([(r['nbr'], f) for r, f in view],
                         [('MD9DED', ('dead',)), ('MD9FLP', ('flap', 'echo')), ('MD9ECO', ('echo',)), ('MD9OK', ())])
        anon = export_neighbour_rows(view, False, lambda f: f.upper(), mask_host=lambda h: 'host-x')
        self.assertEqual([r[:3] for r in anon], [['Station 1', 'DEAD', 'AXIP'], ['Station 2', 'FLAP, ECHO', 'AXIP'],
                                                 ['Station 3', 'ECHO', 'AXIP host-x'], ['Station 4', '', 'AXIP']])
        self.assertNotIn('MD9', repr(anon))
        self.assertNotIn('192.0.2.9', repr(anon))
        named = export_neighbour_rows(view, True)
        self.assertEqual(named[1], ['MD9FLP', 'flap, echo', 'AXIP', 9, 2, 7, 7, 6, 186, 2, 0, 2000.0])
        self.assertEqual(route_hops(prov.route_rows), [(10, False), (3, False), (31, False), (None, False),
                                                       (10, True)])
        self.assertEqual(hops_states(prov.route_rows), ['unknown', '', 'unreachable', '', 'assumed'])

    def test_route_export_hops(self):
        from gui.route_audit.model import export_rows
        rows = FakeNetRom().route_rows
        self.assertEqual([r[-1] for r in export_rows(rows, True)], ['10?', '3', '∞', '', '(10)'])


class TestTexts(unittest.TestCase):
    def test_finding_texts(self):
        from cfg.string_tab_stat import STR_TABLE_STAT
        keys = ['ra_tab_routes', 'ra_t_suspect_neighbours', 'ra_c_hops', 'ra_lb_note', 'ra_lb_c_nbr',
                'ra_lb_c_finding']
        keys += [f'ra_lb_f_{f}' for f in rf.FINDINGS]
        keys += [f'ra_lb_hops_{s}' for s in ('unknown', 'unreachable', 'assumed')]
        keys += [f'ra_k_lb_{k}' for k in ('dead', 'flap', 'echo', 'hops')]
        keys += [f'ra_lb_c_{c}' for c in ('tries', 'failed', 'ups', 'downs', 'flaps', 'echo', 'pingpong', 'p11')]
        for key in keys:
            self.assertEqual(len(STR_TABLE_STAT.get(key, ())), 11, key)
            self.assertTrue(all(STR_TABLE_STAT[key]), key)


if __name__ == '__main__':
    unittest.main()
