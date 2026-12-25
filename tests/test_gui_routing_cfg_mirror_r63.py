""" R63: the routing tabs read the config over the CfgMirror; tab_network takes only lat/lon of aprs_ais """
import ast
import pathlib
import unittest
from types import SimpleNamespace
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[1]
LIVE_READS = ('get_routing_cfg', 'get_port_CFG_fm_id', 'get_stat_CFGs', 'get_CFG_aprs_ais')


class TestRoutingTabsMirror(unittest.TestCase):

    def test_no_live_reads(self):
        for name in ('tab_config', 'tab_ip', 'tab_network'):
            tree = ast.parse((ROOT / 'gui' / 'routing' / f'{name}.py').read_text(encoding='utf-8'))
            for node in ast.walk(tree):
                if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) \
                        and node.value.id == 'POPT_CFG':
                    with self.subTest(name, line=node.lineno):
                        self.assertNotIn(node.attr, LIVE_READS)
                if isinstance(node, ast.Call) and any(isinstance(a, ast.Name) and a.id == 'POPT_CFG'
                                                       for a in node.args):
                    with self.subTest(name, line=node.lineno):
                        self.fail('POPT_CFG handed to a helper')

    def test_own_lat_lon_only(self):
        from gui.routing import tab_network
        ais = {'ais_lat': '50.5', 'ais_lon': 7.25, 'ais_call': 'MD1XYZ', 'ais_pass': '12345'}
        tab = SimpleNamespace(_win=object())
        with mock.patch.object(tab_network, 'mirror_of', return_value=SimpleNamespace(get_CFG_aprs_ais=lambda: ais)):
            self.assertEqual(tab_network.NetworkTab._own_lat_lon(tab), (50.5, 7.25))
        for bad in (None, {}, {'ais_lat': 'x'}):
            with self.subTest(bad), mock.patch.object(
                    tab_network, 'mirror_of', return_value=SimpleNamespace(get_CFG_aprs_ais=lambda b=bad: b)):
                self.assertEqual(tab_network.NetworkTab._own_lat_lon(tab), (0.0, 0.0))


if __name__ == '__main__':
    unittest.main()
