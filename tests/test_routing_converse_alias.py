"""NODES alias of the converse station (DEV-Converse): the node uses the routing config plus the
station from cfg.converse_cfg.with_converse_alias; nothing is saved."""
import unittest
from types import SimpleNamespace
from unittest import mock

from core.routing import local_link

ROUTING = dict(enabled=True, node_call='MD1NOD', local=[])
STATION = dict(call='MD1NOD-10', alias='CONV', typ='L', hidden=False, enabled=True)


def _add_station(routing, converse):
    if not converse.get('nodes_alias'):
        return routing
    return dict(routing, local=list(routing.get('local', [])) + [STATION])


class TestNodeRoutingCfg(unittest.TestCase):
    def cfg(self, converse):
        return SimpleNamespace(get_routing_cfg=lambda: dict(ROUTING), get_converse_cfg=lambda: converse)

    def test_alias_adds_station(self):
        with mock.patch('cfg.converse_cfg.with_converse_alias', _add_station, create=True):
            routing = local_link.node_routing_cfg(self.cfg(dict(nodes_alias='CONV')))
        self.assertEqual(routing['local'], [STATION])
        self.assertEqual(ROUTING['local'], [])                       # saved config untouched

    def test_alias_off(self):
        with mock.patch('cfg.converse_cfg.with_converse_alias', _add_station, create=True):
            routing = local_link.node_routing_cfg(self.cfg(dict(nodes_alias='')))
        self.assertEqual(routing, ROUTING)

    def test_without_converse_cfg_or_on_error(self):
        plain = SimpleNamespace(get_routing_cfg=lambda: dict(ROUTING))
        self.assertEqual(local_link.node_routing_cfg(plain), ROUTING)

        def broken(_routing, _converse):
            raise KeyError('x')
        with mock.patch('cfg.converse_cfg.with_converse_alias', broken, create=True), \
                self.assertLogs(level='WARNING'):
            self.assertEqual(local_link.node_routing_cfg(self.cfg({})), ROUTING)

    def test_local_stations_show_the_alias(self):
        from core.routing.engine import RoutingEngine
        from cfg.popt_config import POPT_CFG
        eng = RoutingEngine(popt_handler=None)
        eng.node_call, eng.alias = 'MD1NOD', 'NOD'
        with mock.patch('cfg.converse_cfg.with_converse_alias', _add_station, create=True), \
                mock.patch.object(POPT_CFG, 'get_routing_cfg', lambda: dict(ROUTING)), \
                mock.patch.object(POPT_CFG, 'get_converse_cfg', lambda: dict(nodes_alias='CONV'), create=True), \
                mock.patch.object(POPT_CFG, 'get_stat_CFGs', lambda: {'MD1NOD': {}, 'MD1NOD-10': {}}):
            stations = eng.local_stations()
        got = [(st['call'], st['alias']) for st in stations if st['call'] == 'MD1NOD-10']
        self.assertEqual(got, [('MD1NOD-10', 'CONV')])


if __name__ == '__main__':
    unittest.main()
