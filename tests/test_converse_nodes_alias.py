"""U2: NODES alias of the converse station (like xnet's CONV node), default off.

cfg.converse_cfg.with_converse_alias() is the hook of the routing engine (DEV-NetRom): the converse
station becomes a local station with the alias. The routing part runs with the routing simulation
(tests/test_routing_sim.py, real RoutingEngine/L3). Calls are invented (MD<n>xxx).
"""
import unittest
from unittest import mock

from cfg.converse_cfg import (converse_local_entry, getNew_converse_cfg, normalize_converse_cfg,
                              normalize_nodes_alias, with_converse_alias)
from core.routing.config import normalize_routing_cfg
from gui.settings import converse_model as model


def conv(**kw):
    return normalize_converse_cfg(dict(getNew_converse_cfg(), **kw))


class TestConfig(unittest.TestCase):
    def test_default_off(self):
        self.assertEqual(getNew_converse_cfg()['nodes_alias'], '')
        self.assertEqual(normalize_converse_cfg({})['nodes_alias'], '')       # old config
        self.assertIsNone(converse_local_entry(conv(station_call='MD2NOD-10')))

    def test_normalize(self):
        self.assertEqual(normalize_nodes_alias(' conv '), 'CONV')
        self.assertEqual(normalize_nodes_alias('#conv'), 'CONV')
        self.assertEqual(normalize_nodes_alias('converse'), 'CONVER')
        self.assertEqual(normalize_nodes_alias(None), '')
        self.assertEqual(normalize_nodes_alias('Ä?x'), 'X')

    def test_needs_the_station(self):
        self.assertIsNone(converse_local_entry(conv(nodes_alias='CONV')))
        self.assertEqual(converse_local_entry(conv(nodes_alias='conv', station_call='md2nod-10')),
                         dict(call='MD2NOD-10', alias='CONV', typ='L', hidden=False, enabled=True))

    def test_with_converse_alias(self):
        routing = dict(enabled=True, local=[dict(call='MD6BBS', alias='BOX')])
        cfg = conv(nodes_alias='CONV', station_call='MD2NOD-10')
        out = with_converse_alias(routing, cfg)
        self.assertEqual([e['call'] for e in out['local']], ['MD6BBS', 'MD2NOD-10'])
        self.assertEqual(len(routing['local']), 1)                          # never changed
        self.assertIs(with_converse_alias(routing, conv()), routing)       # off: same object
        own = dict(local=[dict(call='MD2NOD-10', alias='CHAT', hidden=True)])
        self.assertIs(with_converse_alias(own, cfg), own)                  # the sysop's entry wins
        self.assertIs(with_converse_alias(None, cfg), None)


class TestSettingsForm(unittest.TestCase):
    def _parse(self, **texts):
        base = dict(rate_lines='20', rate_window='10', host_ssid='0', hostname='', station_call='',
                    host_enabled=False, trace=False, web_hostnet=False, nodes_alias='')
        return model.parse_main(dict(base, **texts))

    def test_alias_with_station(self):
        values, errors = self._parse(nodes_alias='conv', station_call='MD2NOD-10')
        self.assertEqual((values['nodes_alias'], errors), ('CONV', []))

    def test_alias_needs_station_and_valid_text(self):
        self.assertEqual(self._parse(nodes_alias='CONV')[1], [('nodes_alias', 'cv_err_nodes_alias_station', ())])
        self.assertEqual(self._parse(nodes_alias='CONV!', station_call='MD2NOD-10')[1],
                         [('nodes_alias', 'cv_err_nodes_alias', ())])
        self.assertEqual(self._parse()[1], [])


class TestReload(unittest.TestCase):
    """ LocalConverse tells the routing engine when the alias or the station changes """

    def _lc(self, engine):
        from cli.LocalConverse import LocalConverse
        handler = mock.MagicMock()
        handler.get_routing_engine.return_value = engine
        return LocalConverse(handler, hostname='md2nod')

    def test_reload_only_on_change(self):
        engine = mock.MagicMock(node_call='MD2NOD')
        cfgs = [conv(nodes_alias='CONV', station_call='MD2NOD-10')]
        with mock.patch('cfg.popt_config.POPT_CFG.get_converse_cfg', side_effect=lambda: cfgs[0]):
            lc = self._lc(engine)
            engine.reload_config.assert_not_called()        # start: the engine reads it itself
            lc.reload_cfg()
            engine.reload_config.assert_not_called()        # unchanged
            cfgs[0] = conv(nodes_alias='', station_call='MD2NOD-10')
            lc.reload_cfg()
            self.assertEqual(engine.reload_config.call_count, 1)
            cfgs[0] = conv(nodes_alias='CONV', station_call='MD2NOD-11')
            lc.reload_cfg()
            self.assertEqual(engine.reload_config.call_count, 2)


class TestBroadcast(unittest.TestCase):
    """ With the hook the neighbour learns CONV:<station> from the NODES broadcast; off: nothing """

    def _run(self, converse_cfg):
        import test_routing_sim as sim
        base = sim.RoutingSimBase('run')
        base.setUp()
        self.addCleanup(base.tearDown)
        routing = normalize_routing_cfg(dict(version=2, enabled=True, node_call='CCC', alias='NODEC',
                                             links=[dict(call='BBB', typ='I', port_id=0)]))
        routing = normalize_routing_cfg(with_converse_alias(routing, converse_cfg))
        base.c.db.set_peers(base.c.links.build_peers(routing))
        base.c.links.setup_static_routes()
        base.advance(15)
        base.advance(10)
        return {n.call: n.alias for n in base.a.db.nodes.values()}

    def test_alias_in_nodes(self):
        nodes = self._run(conv(nodes_alias='CONV', station_call='MD2NOD-10'))
        self.assertEqual(nodes.get('MD2NOD-10'), 'CONV')

    def test_off_by_default(self):
        nodes = self._run(conv(station_call='MD2NOD-10'))
        self.assertNotIn('MD2NOD-10', nodes)


if __name__ == '__main__':
    unittest.main()
