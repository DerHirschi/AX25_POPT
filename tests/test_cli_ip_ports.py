import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""
KOORDINATION>CLI-69 B1/B2 (Doku-Fehlersuche): ARP with a Telnet (virtual) port word never becomes a NETROM entry
with that word as call; IPROUTE refuses an unknown or virtual port word and takes KERNEL only as the exact word.
"""
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock

from test_routing_cli import make_node_cli, tnn_like_engine


class Base(unittest.TestCase):
    def setUp(self):
        self.eng = tnn_like_engine()
        self.eng.admin = MagicMock()
        self.cli = make_node_cli(sysop=True, engine=self.eng)
        ports = {0: SimpleNamespace(portname='2m', is_virtual_port=False),
                 7: SimpleNamespace(portname='telnet', is_virtual_port=True)}
        for cmd in ('ARP', 'IPROUTE'):
            self.cli._command_set[cmd][1].__self__._popt_handler.port_manager.ax25_ports = ports

    def run_cmd(self, cmd, args):
        self.cli.set_parameter([a.encode() for a in args.split()])
        return self.cli._command_set[cmd][1]()

    def admin_calls(self, name):
        return [c for c in self.eng.admin.mock_calls if c[0] == name]


class TestArp(Base):
    def test_virtual_port_refused(self):
        for args in ('10.1.1.1 + 7 MD2ABC', '10.1.1.1 + TELNET MD2ABC', '10.1.1.1 + telnet', '10.1.1.1 - 7'):
            self.assertIn('Port or Call invalid', self.run_cmd('ARP', args), args)
        self.assertEqual(self.admin_calls('arp_add') + self.admin_calls('arp_drop'), [])

    def test_radio_port_and_netrom_still_work(self):
        self.run_cmd('ARP', '10.1.1.1 + 0 DG MD2ABC')
        self.run_cmd('ARP', '10.1.1.2 + NETROM MD3ABC')
        calls = [c.args[:3] for c in self.admin_calls('arp_add')]
        self.assertEqual(calls, [('10.1.1.1', 0, 'MD2ABC'), ('10.1.1.2', 'NETROM', 'MD3ABC')])


class TestIproute(Base):
    def test_unknown_or_virtual_port_word_refused(self):
        for args in ('10.1.0.0/16 + 7', '10.1.0.0/16 + TELNET', '10.1.0.0/16 + KAPUTT', '10.1.0.0/16 + 9'):
            self.assertIn('Port invalid', self.run_cmd('IPROUTE', args), args)
        self.assertEqual(self.admin_calls('ip_route_add'), [])

    def test_kernel_exact_word_port_and_gateway(self):
        self.run_cmd('IPROUTE', '10.1.0.0/16 + KERNEL')
        self.run_cmd('IPROUTE', '10.2.0.0/16 + 2M 192.0.2.1 3')
        self.run_cmd('IPROUTE', '10.3.0.0/16 + 192.0.2.9')
        calls = [c.args[:5] for c in self.admin_calls('ip_route_add')]
        self.assertEqual(calls, [('10.1.0.0', 16, 'KERNEL', '', 0), ('10.2.0.0', 16, 0, '192.0.2.1', 3),
                                 ('10.3.0.0', 16, 'NETROM', '192.0.2.9', 0)])


if __name__ == '__main__':
    unittest.main()
