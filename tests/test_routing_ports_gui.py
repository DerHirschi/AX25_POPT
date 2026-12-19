"""Port lists of the routing GUI (gui/routing/port_model.py, used by link_dialog.port_choices):
virtual ports (Telnet, no radio) are never offered for links, autorouting or IP/ARP."""
import unittest
from types import SimpleNamespace

from core.routing.config_check import validate, ERROR
from gui.routing import port_model as pm
from tests.test_routing_config_check import draft, keys

PORT_CFGS = {
    0: dict(parm_PortName='KISS', parm_PortTyp='KISSTCP'),
    1: dict(parm_PortName='TEL', parm_PortTyp='TELNET'),
    2: dict(parm_PortName='AXIP', parm_PortTyp='AXIP'),
    3: {},
}


def popt_with(ports):
    return SimpleNamespace(port_manager=SimpleNamespace(ax25_ports=ports))


class TestRoutingPorts(unittest.TestCase):
    def test_telnet_port_left_out(self):
        self.assertEqual(pm.routing_ports(PORT_CFGS), {0: ('KISS', 'KISSTCP'), 2: ('AXIP', 'AXIP')})

    def test_type_is_case_insensitive(self):
        self.assertTrue(pm.is_virtual_port(dict(parm_PortTyp='telnet')))
        self.assertFalse(pm.is_virtual_port(dict(parm_PortTyp='KISSTCP')))
        self.assertFalse(pm.is_virtual_port({}))

    def test_running_port_object_is_asked(self):
        running = pm.running_ports(popt_with({0: SimpleNamespace(), 2: SimpleNamespace(is_virtual_port=True)}))
        self.assertEqual(pm.routing_ports(PORT_CFGS, running), {0: ('KISS', 'KISSTCP')})

    def test_without_virtual_ports_nothing_changes(self):
        """Without feature/telnet: no port has is_virtual_port, no TELNET type."""
        cfgs = {k: v for k, v in PORT_CFGS.items() if k != 1}
        running = pm.running_ports(popt_with({0: SimpleNamespace(), 2: SimpleNamespace()}))
        self.assertEqual(pm.routing_ports(cfgs, running), pm.routing_ports(cfgs))
        self.assertEqual(set(pm.routing_ports(cfgs)), {0, 2})

    def test_unreachable_port_manager(self):
        for popt in (None, SimpleNamespace(), SimpleNamespace(port_manager=None),
                     SimpleNamespace(port_manager=SimpleNamespace(ax25_ports=None))):
            self.assertEqual(pm.running_ports(popt), {})
            self.assertEqual(set(pm.routing_ports(PORT_CFGS, pm.running_ports(popt))), {0, 2})

    def test_link_on_telnet_port_reported_missing(self):
        """Config check: a link still on a Telnet port is an error (rt_val_port_missing), no crash."""
        ports = set(pm.routing_ports(PORT_CFGS))
        cfg = draft()
        cfg['links'][0]['port_id'] = 1
        self.assertIn('rt_val_port_missing', keys(validate(cfg, ports=ports), ERROR))
        self.assertNotIn('rt_val_port_missing', keys(validate(draft(), ports=ports), ERROR))


if __name__ == '__main__':
    unittest.main()
