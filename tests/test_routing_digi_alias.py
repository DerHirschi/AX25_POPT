"""
Routing digi via the routing alias (PRIO 9 L3 (1), like TNN: the node takes 'C TARGET via ALIAS' with any SSID
of the alias as it takes 'via NODECALL'). End to end over a real AX25Port with tests/node_e2e_sim.py (DEV-AX25):
A -> D -> C, A's path names D's alias. The alias stays in the path as A wrote it.
"""
import unittest
from types import SimpleNamespace
from unittest import mock

from ax25.ax25_ports import ax25Port as P
from node_e2e_sim import CALL_A, NodeSim, STATION

DATA_A = bytes((i * 7) % 26 + 65 for i in range(500))
DATA_C = bytes((i * 11) % 26 + 97 for i in range(500))
ALIAS = 'DIGNOD'


def _alias_sim(via):
    sim = NodeSim(mode='route', node_call=STATION)
    sim.engine.alias = ALIAS
    sim.a.via_calls = [via]
    return sim


class TestAliasEndToEnd(unittest.TestCase):
    def _run(self, via, from_c=False):
        with _alias_sim(via) as sim:
            self.assertTrue(sim.run_until(lambda: sim.a_up() and sim.c_up(), max_s=60))
            self.assertEqual(sim.c_seen_path, (CALL_A, [via]))
            self.assertEqual(sim.digi_entries(), 1)
            sim.a.tx_raw += DATA_A
            sim.c.tx_raw += DATA_C
            self.assertTrue(sim.run_until(lambda: len(sim.c.rx_data) >= len(DATA_A)
                                          and len(sim.a.rx_data) >= len(DATA_C), max_s=600))
            self.assertEqual((bytes(sim.c.rx_data), bytes(sim.a.rx_data)), (DATA_A, DATA_C))
            (sim.c if from_c else sim.a).conn_disco()
            self.assertTrue(sim.run_until(lambda: sim.a.closed and sim.c.closed and not sim.d_conns()
                                          and not sim.digi_entries(), max_s=300))
            self.assertEqual(sim.errors.lines, [])

    def test_alias_without_ssid(self):
        self._run(ALIAS)

    def test_alias_with_ssid_end_from_target(self):
        self._run(f'{ALIAS}-7', from_c=True)

    def test_other_call_is_not_taken(self):
        with _alias_sim('MD9XYZ') as sim:
            sim.run_for(30)
            self.assertFalse(sim.a_up())
            self.assertIsNone(sim.c)
            self.assertEqual(sim.digi_entries(), 0)


class TestViaRule(unittest.TestCase):
    """AX25Port._routing_digi_via: which open via is ours."""

    @staticmethod
    def _via(call_str):
        return SimpleNamespace(call_str=call_str, call=call_str.split('-')[0])

    def _rule(self, via, digi_enabled=(), digi_cfg=None, alias=ALIAS, stations=('MD2NOD',)):
        cfg = SimpleNamespace(get_digi_is_enabled=lambda call: call in digi_enabled,
                              get_digi_CFG=lambda: dict(digi_cfg or {}),
                              get_stat_CFG_fm_call=lambda call: {'stat_parm_Call': call} if call in stations else {})
        engine = SimpleNamespace(alias=alias)
        with mock.patch.object(P, 'POPT_CFG', cfg):
            return P.AX25Port._routing_digi_via(engine, 'MD2NOD', self._via(via))

    def test_node_call_and_alias(self):
        self.assertEqual(self._rule('MD2NOD'), 'MD2NOD')
        self.assertEqual(self._rule(ALIAS), ALIAS)
        self.assertEqual(self._rule(f'{ALIAS}-3'), f'{ALIAS}-3')
        self.assertEqual(self._rule('MD2NOD-1'), '')            # node call: exact SSID, like before
        self.assertEqual(self._rule('MD9XYZ'), '')
        self.assertEqual(self._rule(ALIAS, alias=''), '')

    def test_alias_that_is_an_own_station_stays_with_it(self):
        self.assertEqual(self._rule(ALIAS, stations=('MD2NOD', ALIAS)), '')
        self.assertEqual(self._rule(f'{ALIAS}-1', stations=('MD2NOD', f'{ALIAS}-1')), '')
        self.assertEqual(self._rule('MD2NOD', stations=('MD2NOD',)), 'MD2NOD')

    def test_alias_of_a_popt_digi_stays_with_it(self):
        self.assertEqual(self._rule(ALIAS, digi_enabled=(ALIAS,)), '')
        self.assertEqual(self._rule(f'{ALIAS}-2', digi_cfg={'MD5DIG': dict(digi_alias=f'{ALIAS}-2')}), '')
        self.assertEqual(self._rule(f'{ALIAS}-4', digi_cfg={'MD5DIG': dict(digi_alias=f'{ALIAS}-2')}),
                         f'{ALIAS}-4')


class TestNodePortHint(unittest.TestCase):
    """PRIO 9 L3 (3): a link on a port without the node station gets a warning."""

    def _hints(self, links, node_ports, ports=None, virtual=()):
        from core.routing.config import getNew_routing_cfg
        from core.routing.config_check import validate
        draft = getNew_routing_cfg()
        draft['links'] = links
        return [p.args['port'] for p in validate(draft, ports=ports, node_ports=node_ports, virtual_ports=virtual)
                if p.key == 'rt_val_link_port_not_node']

    def test_hint_per_port(self):
        links = [dict(call='MD1AAA', typ='N', port_id=1), dict(call='MD1BBB', typ='I', port_id=2),
                 dict(call='MD1CCC', typ='N', port_id=2), dict(call='MD1DDD', typ='N', port_id=4, enabled=False)]
        self.assertEqual(self._hints(links, node_ports=[1]), [2])
        self.assertEqual(self._hints(links, node_ports=[1, 2]), [])
        self.assertEqual(self._hints(links, node_ports=None), [])           # not checked
        self.assertEqual(self._hints(links, node_ports=[1], ports=[1]), [])   # port 2 missing: own error
        self.assertEqual(self._hints(links, node_ports=[1], virtual={2}), [])


if __name__ == '__main__':
    unittest.main()
