import cli  # noqa: F401
"""Virtual ports (Telnet, no radio) in the routing core: no routing links and no autorouting
there, also when a port becomes a Telnet port after links were configured on it."""
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock

from core.routing.admin import AdminError
from core.routing.auto_route import PID_NETROM, PID_FLEXNET
from core.routing.config import virtual_port_ids
from core.routing.config_check import validate, ERROR, WARNING
from core.routing.engine import RoutingEngine
from tests.test_routing_sim import make_engine


class TestVirtualPortIds(unittest.TestCase):
    def test_from_config_and_running_ports(self):
        cfgs = {0: {'parm_PortTyp': 'KISSTCP'}, 2: {'parm_PortTyp': 'telnet'}, 5: {}}
        running = {3: SimpleNamespace(is_virtual_port=True), 4: SimpleNamespace(), 6: MagicMock()}
        self.assertEqual(virtual_port_ids(cfgs, running), {2, 3})
        self.assertEqual(virtual_port_ids({}, None), set())

    def test_engine_finds_them_only_with_popt(self):
        eng = make_engine('AAA', 'A', [])
        cfg = SimpleNamespace(get_port_CFGs=lambda: {2: {'parm_PortTyp': 'TELNET'}})
        self.assertEqual(eng._find_virtual_ports(cfg), frozenset())          # simulation: none
        eng.popt = SimpleNamespace(port_manager=SimpleNamespace(
            ax25_ports={3: SimpleNamespace(is_virtual_port=True)}))
        self.assertEqual(eng._find_virtual_ports(cfg), frozenset({2, 3}))


class TestValidate(unittest.TestCase):
    def draft(self):
        return dict(enabled=True, node_call='MD1NOD',
                    links=[dict(call='TEST01', port_id=2, typ='N'), dict(call='TEST02', port_id=0, typ='N')],
                    auto=dict(ports={2: 4, 0: 4}))

    def test_link_and_auto_on_virtual_port(self):
        problems = validate(self.draft(), ports={0, 1}, virtual_ports={2})
        found = {(p.level, p.key, p.args.get('port')) for p in problems}
        self.assertIn((ERROR, 'rt_val_port_virtual', 2), found)
        self.assertIn((WARNING, 'rt_val_auto_port_virtual', 2), found)
        self.assertNotIn((ERROR, 'rt_val_port_missing', 2), found)       # the precise message only
        self.assertFalse([p for p in problems if p.args.get('port') == 0])

    def test_not_checked_without_virtual_ports(self):
        keys = {p.key for p in validate(self.draft())}
        self.assertNotIn('rt_val_port_virtual', keys)
        self.assertNotIn('rt_val_auto_port_virtual', keys)


class TestEngine(unittest.TestCase):
    def setUp(self):
        self.eng = make_engine('AAA', 'A', [])
        self.eng.virtual_ports = frozenset({2})

    def test_no_autorouting_on_virtual_port(self):
        self.eng.auto.configure(dict(ports={2: 4, 0: 4}))
        self.assertIsNone(self.eng.auto.link_type(2, PID_NETROM))
        self.assertIsNone(self.eng.auto.link_type(2, PID_FLEXNET))
        self.assertIsNotNone(self.eng.auto.link_type(0, PID_NETROM))
        self.assertEqual(self.eng.auto.decide('MD5TES', 2, PID_NETROM)[1], 'mode')

    def test_link_on_virtual_port_ignored(self):
        peers = self.eng.links.build_peers(dict(links=[dict(call='TEST01', port_id=2, typ='N'),
                                                       dict(call='TEST02', port_id=0, typ='N')]))
        self.assertEqual([(p.call, p.port_id) for p in peers], [('TEST02', 0)])
        self.assertTrue(any('ignored, virtual port' in text for _ts, _kind, text in self.eng.db.changes))

    def test_auto_mode_refused_on_virtual_port(self):
        with self.assertRaises(AdminError):
            self.eng.admin.auto_set(ports={2: 4})

    def test_attribute_exists_on_new_engine(self):
        self.assertEqual(RoutingEngine(popt_handler=None).virtual_ports, frozenset())



class TestPortLookup(unittest.TestCase):
    """AP-10 B5: a link is checked against the real port list; a failing lookup refuses the link
    (fail closed, one WARNING with the reason), no port list at all (start, simulation) keeps it."""

    def setUp(self):
        self.eng = make_engine('MD1NOD', 'NOD', [])

    def test_lookup_fails_link_refused(self):
        from cfg.logger_config import logger

        class Broken(dict):
            def get(self, *_a):
                raise RuntimeError('port table busy')
        self.eng.popt = SimpleNamespace(port_manager=SimpleNamespace(ax25_ports=Broken()))
        with self.assertLogs(logger, 'WARNING') as logs:
            with self.assertRaises(AdminError):
                self.eng.admin.link_add('N', 0, '', 'MD2TES', [])
        self.assertEqual(len(logs.records), 1)
        self.assertIn('lookup failed, link refused', logs.output[0])

    def test_missing_and_real_port(self):
        self.eng.popt = SimpleNamespace(port_manager=SimpleNamespace(ax25_ports={0: SimpleNamespace()}))
        self.assertTrue(self.eng.admin._port_exists(0))
        self.assertFalse(self.eng.admin._port_exists(5))

    def test_no_port_list_yet(self):
        self.eng.popt = SimpleNamespace()
        self.assertTrue(self.eng.admin._port_exists(0))
        self.eng.popt = SimpleNamespace(port_manager=None)
        self.assertTrue(self.eng.admin._port_exists(0))


if __name__ == '__main__':
    unittest.main()
