"""
R73 RE-DOLLAR (KOORDINATION, Testwache RE_MATCH_DOLLAR_R72): patterns ending in '$' with match/search let a trailing
'\\n' through. ax25 part: fwd_connect (_CALL, _PORT_NAME, _ALIAS), mesh config/node_store, peer_params _ID_RE.
Each: the value with '\\n' at the end is refused, the plain value still taken. Calls MD<n>xxx only.
"""
import unittest

import cli  # noqa: F401  (import order)
from ax25.ax25_l3 import fwd_connect as fc
from ax25.ax25_l3.peer_params import LinkMeter
from ax25.ax25_ports.mesh import config as mc
from ax25.ax25_ports.mesh import node_store as ns


class TestFwdConnect(unittest.TestCase):
    def test_call(self):
        self.assertTrue(fc.is_call('MD1ABC-7'))
        self.assertFalse(fc.is_call('MD1ABC-7\n'))

    def test_port_name(self):
        self.assertTrue(fc._is_port_word('AXIP'))
        self.assertFalse(fc._is_port_word('AXIP\n'))

    def test_alias(self):
        self.assertTrue(fc._is_alias('DBX'))
        self.assertFalse(fc._is_alias('DBX\n'))
        self.assertTrue(fc._is_destination('DBX:MD1ABC'))
        self.assertFalse(fc._is_destination('DBX:MD1ABC\n'))


class TestMesh(unittest.TestCase):
    def test_config_call(self):
        self.assertTrue(mc.looks_like_call('MD1ABC'))
        self.assertFalse(mc.looks_like_call('MD1ABC\n'))

    def test_node_store(self):
        entry = dict(node='!0a1b2c3d', hops=1, seen=100.0)
        self.assertIsNotNone(ns._valid_entry('MD1ABC', entry, 0, 200))
        self.assertIsNone(ns._valid_entry('MD1ABC\n', entry, 0, 200))
        self.assertIsNone(ns._valid_entry('MD1ABC', dict(entry, node='!0a1b2c3d\n'), 0, 200))


class TestPeerParamsId(unittest.TestCase):
    def sw(self, data):
        m = LinkMeter('MD1ABC', 0)
        m._scan_sw(data)
        return m.sw

    def test_id_line(self):
        self.assertEqual(self.sw(b'hello\r[FBB-7.00-AB1FHMRX$]\r>\r'), 'FBB-7.00-AB1FHMRX$')
        self.assertEqual(self.sw(b'{PN-1.0-X}'), 'PN-1.0-X')
        self.assertEqual(self.sw(b'  [FBB-7.00-X]  \n'), 'FBB-7.00-X')

    def test_not_alone_on_line(self):
        self.assertEqual(self.sw(b'see [PNX-1.0-X] here\r'), '')


if __name__ == '__main__':
    unittest.main()
