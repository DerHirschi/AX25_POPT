"""T6.1: radio port selection lists leave out virtual ports (Telnet)."""
import unittest
from types import SimpleNamespace

from gui.settings.port_settings import radio_ports as rp


class TestRadioPorts(unittest.TestCase):
    def test_is_virtual_port(self):
        self.assertTrue(rp.is_virtual_port(cfg=dict(parm_PortTyp='TELNET')))
        self.assertTrue(rp.is_virtual_port(cfg=dict(parm_PortTyp='telnet')))
        self.assertTrue(rp.is_virtual_port(port=SimpleNamespace(is_virtual_port=True)))
        self.assertFalse(rp.is_virtual_port(cfg=dict(parm_PortTyp='KISSTCP')))
        self.assertFalse(rp.is_virtual_port(port=SimpleNamespace(), cfg={}))
        self.assertFalse(rp.is_virtual_port())

    def test_running_ports(self):
        ports = {0: SimpleNamespace(), 3: SimpleNamespace(is_virtual_port=True), 1: SimpleNamespace(), 2: None}
        self.assertEqual(rp.radio_port_ids(ports), [0, 1, 2])
        self.assertEqual(list(rp.radio_ports(ports)), [0, 1, 2])
        self.assertEqual(rp.radio_port_ids(None), [])

    def test_configured_ports(self):
        cfgs = {0: dict(parm_PortTyp='KISSTCP'), 1: dict(parm_PortTyp='TELNET'), 2: dict(parm_PortTyp='AXIP')}
        self.assertEqual(rp.radio_cfg_ids(cfgs), [0, 2])

    def test_without_virtual_ports_nothing_changes(self):
        ports = {0: SimpleNamespace(), 1: SimpleNamespace()}
        self.assertEqual(rp.radio_port_ids(ports), list(ports))
        cfgs = {0: dict(parm_PortTyp='KISSSER'), 5: {}}
        self.assertEqual(rp.radio_cfg_ids(cfgs), [0, 5])


if __name__ == '__main__':
    unittest.main()
