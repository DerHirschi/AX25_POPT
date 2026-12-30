"""
A14 (LUECKEN_AUDIT_GESAMT): the RX-Echo box of the system schema copied the live dicts of the port threads itself
(core/schema_sources: "no core snapshot exists yet"). Now PortManager.rx_echo_snapshot(): a frozen copy (tuples),
any thread, never raises; a port start that changes rx_echo during the copy makes it copy again, in the end an
error mark the schema shows as "no data". Stand-ins only (no ports, no thread of PoPT).
"""
import unittest
from types import SimpleNamespace as NS

from core import port_manager as P
from core.port_manager import PortManager


class Flaky(dict):
    """ rx_echo whose items() fails n times as if a port start changed it during the copy """
    def __init__(self, data, fails):
        super().__init__(data)
        self.fails = fails

    def items(self):
        if self.fails:
            self.fails -= 1
            raise RuntimeError('dictionary changed size during iteration')
        return super().items()


def manager(echo, on=True):
    return NS(rx_echo=echo, rx_echo_on=on)


class Snapshot(unittest.TestCase):
    def test_frozen_sorted(self):
        calls = ['MD2XYZ']
        snap = PortManager.rx_echo_snapshot(manager({1: NS(rx_ports={0: calls}), 0: NS(rx_ports={1: []})}))
        self.assertEqual(snap, {'on': True, 'rules': ((0, 1, ('MD2XYZ',)), (1, 0, ()))})
        calls.append('MD3ABC')
        self.assertEqual(snap['rules'][0][2], ('MD2XYZ',))
        self.assertIsInstance(snap['rules'], tuple)

    def test_changed_during_copy(self):
        echo = Flaky({1: NS(rx_ports={0: ['MD2XYZ']})}, fails=P.RX_ECHO_SNAP_TRIES - 1)
        self.assertEqual(PortManager.rx_echo_snapshot(manager(echo))['rules'], ((0, 1, ('MD2XYZ',)),))
        echo = Flaky({1: NS(rx_ports={0: ['MD2XYZ']})}, fails=P.RX_ECHO_SNAP_TRIES)
        self.assertEqual(PortManager.rx_echo_snapshot(manager(echo, on=False)),
                         {'on': False, 'rules': (), 'error': True})

    def test_never_raises(self):
        self.assertTrue(PortManager.rx_echo_snapshot(manager(None))['error'])
        self.assertEqual(PortManager.rx_echo_snapshot(manager({2: NS()}))['rules'], ())     # no rx_ports yet

    def test_schema_uses_it(self):
        from core.schema_sources import SchemaSources
        src = SchemaSources.__new__(SchemaSources)
        src._core = NS(port_manager=NS(rx_echo_snapshot=lambda: {'on': True, 'rules': ((0, 1, ()),)}))
        self.assertEqual(src._rx_echo(), {'on': True, 'rules': [(0, 1, ())]})
        src._core = NS(port_manager=NS(rx_echo_snapshot=lambda: {'on': True, 'rules': (), 'error': True}))
        self.assertIsNone(src._rx_echo())
        src._core = NS(port_manager=NS(rx_echo={1: NS(rx_ports={0: []})}))       # the live dict alone: not read
        self.assertIsNone(src._rx_echo())


if __name__ == '__main__':
    unittest.main()
