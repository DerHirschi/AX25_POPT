"""
N199 (home network without TLS), the client side: without TLS the remote GUI connects only to a target whose every
address is a private one (core.security.private_source, the same list as the listener) - the password never goes
in clear text to a public or CGNAT address. A profile without TLS may name a private address or a host name
(resolved at the connect); a public address needs TLS. Addresses RFC 5737 / RFC 6598 / RFC 1918, port 10093.
"""
import unittest
from unittest import mock

from core.ui_port.net import client as nc
from gui.remote_connect import connect_model as cm

PORT = 10093


class PlainAddress(unittest.TestCase):
    def test_private_targets(self):
        for host in ('127.0.0.1', '10.0.0.5', '192.168.77.20', '172.16.0.9', '[::1]'):
            with self.subTest(host=host):
                self.assertIsNotNone(nc.plain_address(host, PORT))

    def test_public_and_cgnat_refused(self):
        for host in ('203.0.113.5', '198.51.100.7', '100.64.0.1', '', 'not a host name!'):
            with self.subTest(host=host):
                self.assertIsNone(nc.plain_address(host, PORT))

    def test_a_name_with_one_public_address_is_refused(self):
        infos = [(2, 1, 6, '', ('10.0.0.5', PORT)), (2, 1, 6, '', ('203.0.113.5', PORT))]
        with mock.patch('socket.getaddrinfo', return_value=infos):
            self.assertIsNone(nc.plain_address('bbs.example', PORT))
        with mock.patch('socket.getaddrinfo', return_value=infos[:1]):
            self.assertEqual(nc.plain_address('bbs.example', PORT), '10.0.0.5')

    def test_helper_error_fails_closed(self):
        with mock.patch('core.security.private_source.is_private_source', side_effect=RuntimeError('x')):
            self.assertIsNone(nc.plain_address('10.0.0.5', PORT))

    def test_login_to_a_public_address_without_tls_sends_nothing(self):
        """ WEB-68: without the confirmed warning (plain_public_ok) still nothing is sent """
        client = nc.NetClient('203.0.113.5', PORT, tls=False)
        with mock.patch('socket.create_connection', side_effect=AssertionError('no connection')):
            info, error = client._login_steps(0, 'MD1ABC', 'not sent')
        self.assertIsNone(info)
        self.assertTrue(error.startswith('Refused'))
        with self.assertRaises(ConnectionRefusedError):
            nc._Conn('203.0.113.5', PORT, False, None).open()


class PrivateAddress(unittest.TestCase):
    """ the facade helper of the profile check (connect_model imports only core.ui_port, test_ui_port_arch_s2) """
    def test_addresses(self):
        for host, want in (('10.0.0.5', True), ('[fc00::5]', True), ('127.0.0.1', True), ('203.0.113.5', False),
                           ('100.64.0.1', False), ('bbs.example', False), ('', False), (None, False)):
            with self.subTest(host=host):
                self.assertIs(nc.is_private_address(host), want)

    def test_helper_error_fails_closed(self):
        with mock.patch('core.security.private_source.is_private_source', side_effect=RuntimeError('x')):
            self.assertIs(nc.is_private_address('10.0.0.5'), False)

    def test_connect_model_imports_only_the_facade(self):
        import inspect
        src = inspect.getsource(cm)
        self.assertNotIn('core.security', src)
        self.assertIn('from core.ui_port.net.client import plain_is_public', src)     # GUI-2-129: the warning's check


class Profile(unittest.TestCase):
    def errors(self, host, tls=False):
        return [e[1] for e in cm.check({'host': host, 'port': PORT, 'tls': tls, 'call': 'MD1ABC'})]

    def test_home_network_without_tls(self):
        for host in ('10.0.0.5', '192.168.77.20', 'bbs.example', '127.0.0.1'):
            with self.subTest(host=host):
                self.assertNotIn('rcon_err_tls', self.errors(host))

    def test_public_without_tls_is_checked_then_warned(self):
        # GUI-2-129 (user 29.12. 03:45): no refusal in the profile any more - the dialog asks plain_is_public and warns
        for host in ('203.0.113.5', '100.64.0.1'):
            with self.subTest(host=host):
                self.assertEqual(self.errors(host), [])
                self.assertTrue(cm.plain_may_warn({'host': host, 'port': PORT, 'tls': False}))
                self.assertTrue(cm.plain_is_public(host, PORT))
                self.assertFalse(cm.plain_may_warn({'host': host, 'port': PORT, 'tls': True}))
        self.assertFalse(cm.plain_is_public('10.0.0.5', PORT))


if __name__ == '__main__':
    unittest.main()
