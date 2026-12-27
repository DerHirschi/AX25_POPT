"""
PRIO 105 (SECURITY>KOORDINATION-454 MUSS 2, -463): a sender over the NET/ROM IP (popt0) is never protected by
protect_private (radio nets are often 10.x), nor by a known partner - only a manual 'protect' entry holds.
Addresses: 10.0.0.x as the radio net (placeholder of SERVER_NETROM_IP.md), RFC 5737 otherwise.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)

import tempfile
import unittest

from core.routing.ip import ip_servers
from core.security.admin import SecurityAdmin
from core.security.login_guard import IP_FREE
from tests.test_security_core import Clock, make_engine

RADIO = '10.0.0.5'          # in the NET/ROM IP net 10.0.0.0/24
LAN = '10.0.1.5'            # private, not in the NET/ROM IP net
DOC = '203.0.113.7'


def radio_cfg(**ip):
    cfg = {'my_ip': '10.0.0.1', 'my_bits': 24, 'allowed_nets': []}
    cfg.update(ip)
    return lambda: (cfg, {'exists': True, 'operstate': 'up'})


class TestNetromProtect(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.addCleanup(self._dir.cleanup)
        ip_servers.set_provider(radio_cfg())
        self.addCleanup(ip_servers.set_provider, None)
        self.clock = Clock()
        self.eng = make_engine(self.clock, self._dir.name, protect_private=True)

    def probe(self, ip):
        self.eng.report('pop3', ip, 'protocol_probe', proto='http')
        self.eng.pump()

    def test_radio_sender_not_protected_by_private(self):
        """ the real ip_servers.is_netrom_ip_peer, no mock: 10.0.0.5 over popt0 is banned at once """
        self.assertFalse(self.eng.is_protected(RADIO))
        with self.assertLogs('PoPT', 'WARNING') as logs:
            self.probe(RADIO)
        self.assertTrue(self.eng.bans.is_banned(RADIO))
        self.assertTrue(any(f'banned {RADIO} over the NET/ROM IP' in line for line in logs.output))

    def test_lan_stays_protected(self):
        self.assertTrue(self.eng.is_protected(LAN))
        self.probe(LAN)
        self.assertFalse(self.eng.bans.is_banned(LAN))
        self.assertTrue(self.eng.is_protected('127.0.0.1'))

    def test_allowed_nets_decide(self):
        ip_servers.set_provider(radio_cfg(allowed_nets=['10.0.1.0/24']))
        self.assertFalse(self.eng.is_protected(LAN))
        self.assertTrue(self.eng.is_protected(RADIO))      # not a NET/ROM IP sender now

    def test_partner_entry_does_not_protect(self):
        self.eng.set_auto_protect([{'net': RADIO, 'note': 'link MD1XXX'}])
        self.assertFalse(self.eng.is_protected(RADIO))

    def test_manual_entry_protects(self):
        self.eng.apply_cfg(dict(self.eng.cfg, protect=[{'net': '10.0.0.0/24', 'note': 'own radio net'}]))
        self.assertTrue(self.eng.is_protected(RADIO))
        self.probe(RADIO)
        self.assertFalse(self.eng.bans.is_banned(RADIO))

    def test_ip_login_brake_counts(self):
        self.assertEqual(self.eng.login_wait_ip('pop3', LAN), 0.0)
        for _ in range(IP_FREE + 2):
            self.eng.report('pop3', RADIO, 'login_fail', call='MD1XXX')
            self.eng.report('pop3', LAN, 'login_fail', call='MD1XXX')
        self.assertEqual(self.eng.login_wait_ip('pop3', LAN), 0.0)          # LAN: protected, no address brake
        self.assertGreater(self.eng.login_wait_ip('pop3', RADIO), 0.0)

    def test_check_error_not_protected(self):
        """ B-0318: the check failing never keeps the automatic protection """
        def broken(_ip):
            raise RuntimeError('boom')
        self.eng._netrom_peer = broken
        with self.assertLogs('PoPT', 'WARNING'):
            self.assertFalse(self.eng.is_protected(LAN))
        self.assertGreater(self.eng.errors, 0)

    def test_no_radio_net_unchanged(self):
        ip_servers.set_provider(radio_cfg(my_ip=''))
        self.assertTrue(self.eng.is_protected(RADIO))
        self.assertFalse(self.eng.is_protected(DOC))

    def test_manual_ban_without_force(self):
        admin = SecurityAdmin(self.eng)
        _ban, error = admin.ban(LAN, 60)
        self.assertIn('protected', error)
        ban, error = admin.ban(RADIO, 60)
        self.assertEqual(error, '')
        self.assertTrue(self.eng.bans.is_banned(RADIO))


if __name__ == '__main__':
    unittest.main()
