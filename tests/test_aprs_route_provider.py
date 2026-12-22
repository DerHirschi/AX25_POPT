"""
    PRIO 73 R4 (planung/ROUTEN_AUDIT/PLAN.md, doc/specs/route_audit_spec.txt): E3 heard paths per station in
    the APRS node table and the route audit provider 'aprs_routes' (rows, detail, facts for P1/P2).
"""
import unittest
from datetime import datetime, timedelta

from tests.aprs_fakes import CfgStore, ais_cfg, aprs_cfg_patch, make_aprs_main


def _pos(call, path, port='0', when=None):
    return {'from': call, 'to': 'APRS', 'format': 'uncompressed', 'latitude': 50.0, 'longitude': 8.0,
            'symbol_table': '/', 'symbol': '>', 'path': list(path), 'raw': f'{call}>APRS:!5000.00N/00800.00E>',
            'port_id': port, 'rx_time': when or datetime.now()}


class TestPathKey(unittest.TestCase):
    def test_key(self):
        from ax25aprs.aprs_node_tab import path_key
        self.assertEqual(path_key(0, []), '')
        self.assertEqual(path_key(0, ['WIDE1-1', 'WIDE2-1']), '')                    # nobody repeated it
        self.assertEqual(path_key(0, ['MD2DIG*', 'WIDE2-1']), 'MD2DIG')
        self.assertEqual(path_key(0, ['md2dig', 'WIDE1*', 'MD3DIG*', 'WIDE2-1']), 'MD2DIG,MD3DIG')
        self.assertEqual(path_key('I-NET', ['TCPIP*', 'qAC', 'MD9SRV']), 'IS')

    def test_count_and_limit(self):
        from ax25aprs.aprs_node_tab import count_path
        ent = {}
        count_path(ent, 'A', 0, 10.0)
        count_path(ent, 'A', 1, 20.0)
        self.assertEqual(ent['paths']['A'], [10.0, 20.0, 2, 1])
        for n in range(3):
            count_path(ent, f'B{n}', 0, 30.0 + n, limit=3)
        self.assertEqual(sorted(ent['paths']), ['B0', 'B1', 'B2'])                     # heard longest ago fell
        ent['paths'] = 'broken'
        count_path(ent, '', 0, 5.0)
        self.assertEqual(ent['paths'], {'': [5.0, 5.0, 1, 0]})


class TestNodeTabE3(unittest.TestCase):
    def test_paths_counted_and_copied(self):
        with aprs_cfg_patch(CfgStore(ais=ais_cfg())):
            aprs, _handler = make_aprs_main()
            tab = aprs._aprs_node_tab
            t0 = datetime(2026, 12, 22, 12, 0)
            tab.node_tab_process_rx(_pos('MD1AAA', ['MD2DIG*', 'WIDE2-1'], when=t0))
            tab.node_tab_process_rx(_pos('MD1AAA', ['MD2DIG*', 'WIDE2-1'], when=t0 + timedelta(minutes=5)))
            tab.node_tab_process_rx(_pos('MD1AAA', [], when=t0 + timedelta(minutes=9)))
            paths = aprs.node_paths()
            rec = paths['MD1AAA']
            self.assertEqual(sorted(rec['paths']), ['', 'MD2DIG'])
            self.assertEqual(rec['paths']['MD2DIG'][2], 2)
            self.assertEqual(rec['paths']['MD2DIG'][0], t0.timestamp())
            self.assertEqual(rec['rx_time'], (t0 + timedelta(minutes=9)).timestamp())
            rec['paths']['MD2DIG'][2] = 99                                                # a copy
            self.assertEqual(aprs.node_paths()['MD1AAA']['paths']['MD2DIG'][2], 2)
            tab._node_tab['MD1OLD'] = {'node_id': 'MD1OLD', 'rx_time': t0}
            self.assertNotIn('MD1OLD', aprs.node_paths())
            tab.node_tab_process_rx(_pos('MD1OLD', ['MD2DIG*']))
            self.assertIn('MD1OLD', aprs.node_paths())


class _AIS:
    def __init__(self, nodes):
        self.nodes = nodes

    def node_paths(self):
        return self.nodes


class TestProvider(unittest.TestCase):
    NOW = 1_800_000_000.0

    def _nodes(self):
        n = self.NOW
        return {
            'MD1AAA': {'port_id': 0, 'rx_time': n - 60,
                       'paths': {'MD2DIG,MD3DIG': [n - 7200, n - 60, 12, 0], '': [n - 3600, n - 600, 3, 0]}},
            'MD1BBB': {'port_id': 'I-NET', 'rx_time': n - 30, 'paths': {'IS': [n - 100, n - 30, 4, 'I-NET']}},
            'MD1CCC': {'port_id': 1, 'rx_time': n - 120, 'paths': {'MD2DIG': [n - 900, n - 120, 5, 1]}},
            'MD2DIG': {'port_id': 0, 'rx_time': n - 4000, 'paths': {'': [n - 9000, n - 4000, 7, 0]}},
            'MD9OWN': {'port_id': 0, 'rx_time': n - 50,
                       'paths': {'MD2DIG': [n - 500, n - 50, 2, 0], 'MD2DIG,MD3DIG': [n - 400, n - 70, 1, 0]}},
            'MD1OLD': {'port_id': 0, 'rx_time': n - 10 * 86400,
                       'paths': {'MD4DIG': [n - 11 * 86400, n - 10 * 86400, 1, 0]}},
        }

    def _prov(self, nodes=None, beacons=None):
        from ax25aprs.aprs_route_provider import APRSRoutesProvider
        ais = _AIS(self._nodes() if nodes is None else nodes)
        return APRSRoutesProvider(get_ais=lambda: ais, get_beacons=lambda: beacons or {},
                                  get_ports=lambda: {}, get_own_calls=lambda: ['MD9OWN'], clock=lambda: self.NOW)

    def test_contract(self):
        from core.statistics.provider import ROUTE_COLUMNS, RouteProvider
        prov = self._prov()
        self.assertIsInstance(prov, RouteProvider)
        self.assertEqual((prov.id, prov.area, prov.route_kind), ('aprs_routes', 'routes', 'aprs'))
        self.assertEqual(prov.available(), (True, ''))
        from ax25aprs.aprs_route_provider import APRSRoutesProvider
        self.assertFalse(APRSRoutesProvider(get_ais=lambda: None).available()[0])
        self.assertIsNone(APRSRoutesProvider(get_ais=lambda: None).routes(0, 1))
        rows = prov.routes(self.NOW - 86400, self.NOW + 1).rows
        self.assertTrue(all(len(r) == len(ROUTE_COLUMNS) - 2 for r in rows))

    def test_rows(self):
        prov = self._prov()
        rows = {r[0]: r for r in prov.routes(self.NOW - 86400, self.NOW + 1).rows}
        self.assertNotIn('MD1OLD|MD4DIG', rows)                                           # outside the range
        row = rows['MD1AAA|MD2DIG,MD3DIG']
        self.assertEqual(row[1:4], ['MD1AAA', ['MD3DIG', 'MD2DIG'], '0'])                  # from us: reversed
        self.assertEqual(row[4:9], [self.NOW - 60, self.NOW - 60, None, None, None])
        self.assertEqual(rows['MD1AAA|'][2], [])
        self.assertEqual(rows['MD1BBB|IS'][2:4], [[], 'APRS-IS'])
        search = prov.routes(self.NOW - 86400, self.NOW + 1, {'search': 'md3'}).rows
        self.assertEqual(sorted(r[1] for r in search), ['MD1AAA', 'MD9OWN'])
        port1 = prov.routes(self.NOW - 86400, self.NOW + 1, {'port': 1}).rows
        self.assertEqual([r[0] for r in port1], ['MD1CCC|MD2DIG'])
        kpis = {k.id: k.value for k in prov.kpis(self.NOW - 86400, self.NOW + 1)}
        self.assertEqual(kpis, {'routes': 7.0, 'via_digi': 4.0})

    def test_detail(self):
        prov = self._prov()
        det = prov.route_detail('MD1AAA|MD2DIG,MD3DIG', 0, self.NOW)
        self.assertEqual(det['chain'], ['*', 'MD3DIG', 'MD2DIG', 'MD1AAA'])
        self.assertEqual(det['rows'], [[self.NOW - 7200, 'ra_d_path_first', {}],
                                       [self.NOW - 60, 'ra_d_heard_n', {'n': 12}]])
        self.assertEqual(det['facts']['frames'], 12)
        self.assertTrue(prov.route_detail('MD1BBB|IS', 0, self.NOW)['facts']['is'])
        self.assertIsNone(prov.route_detail('MD1AAA|NOPE', 0, self.NOW))
        self.assertIsNone(prov.route_detail('garbage', 0, self.NOW))

    def test_facts_p2(self):
        facts = self._prov().facts()
        self.assertEqual(facts['kind'], 'aprs')
        # RF paths of the last 24 h: AAA x2, CCC, DIG, OWN x2 = 6; MD2DIG in 4, MD3DIG in 2; IS and MD1OLD out
        self.assertEqual(facts['digi_share'], {'MD2DIG': round(4 / 6, 3), 'MD3DIG': round(2 / 6, 3)})
        self.assertEqual(facts['digi_last'], {'MD2DIG': self.NOW - 50, 'MD3DIG': self.NOW - 60})

    def test_facts_p1(self):
        beacons = {'MD9OWN': {'be_enabled': True, 'be_from': 'MD9OWN', 'be_via': 'WIDE1-1', 'be_wide': 2,
                              'be_ports': [0, 1], 'be_symbol': '/>'},
                   'MD9FIX': {'be_enabled': True, 'be_from': 'MD9FIX', 'be_via': 'WIDE2-1 ', 'be_wide': 0,
                              'be_ports': [0], 'be_symbol': '/-'},
                   'MD9OFF': {'be_enabled': False, 'be_from': 'MD9OFF', 'be_via': '', 'be_ports': [0]}}
        facts = self._prov(beacons=beacons).facts()
        self.assertEqual(facts['own_beacon_paths'], [
            {'call': 'MD9FIX', 'port': '0', 'path': 'WIDE2-1', 'hops': 1, 'echo_hops': None, 'fixed': True},
            {'call': 'MD9OWN', 'port': '0', 'path': 'WIDE1-1,WIDE2-2', 'hops': 3, 'echo_hops': 2, 'fixed': False},
            {'call': 'MD9OWN', 'port': '1', 'path': 'WIDE1-1,WIDE2-2', 'hops': 3, 'echo_hops': None,
             'fixed': False}])

    def test_beacon_path_like_the_task(self):
        from ax25aprs.aprs_route_provider import beacon_path, path_hops
        self.assertEqual(beacon_path({'be_via': 'md2dig  WIDE2-1', 'be_wide': 0}), ['MD2DIG', 'WIDE2-1'])
        self.assertEqual(beacon_path({'be_via': '', 'be_wide': 'x'}), [])
        self.assertEqual(path_hops(['MD2DIG', 'WIDE2-2', 'WIDE1-1']), 4)

    def test_empty_and_broken(self):
        prov = self._prov(nodes={})
        self.assertEqual(prov.facts()['digi_share'], {})
        self.assertEqual(prov.routes(0, self.NOW).rows, [])

        class Broken:
            @staticmethod
            def node_paths():
                raise RuntimeError('x')
        from ax25aprs.aprs_route_provider import APRSRoutesProvider
        prov = APRSRoutesProvider(get_ais=lambda: Broken())
        self.assertEqual(prov.routes(0, self.NOW).rows, [])

    def test_registered_in_hub(self):
        from core.statistics.hub import DEFAULT_PROVIDERS
        self.assertIn('ax25aprs.aprs_route_provider:make', DEFAULT_PROVIDERS)
        from ax25aprs.aprs_route_provider import make
        self.assertIsNone(make(None))


if __name__ == '__main__':
    unittest.main()
