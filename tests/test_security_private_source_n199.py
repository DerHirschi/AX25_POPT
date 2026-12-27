""" N199 SOLL B (SECURITY>KOORDINATION-594): core.security.private_source.is_private_source """
import unittest
from unittest import mock

from core.security import private_source
from core.security.private_source import is_private_source


class TestPrivateSource(unittest.TestCase):

    def test_private_v4(self):
        for ip in ('127.0.0.1', '127.255.255.254', '10.0.0.5', '10.255.255.255', '172.16.0.1', '172.31.255.254',
                   '192.168.200.1', '192.168.255.254', '169.254.10.20'):
            with self.subTest(ip=ip):
                self.assertIs(is_private_source(ip), True)

    def test_private_v6(self):
        for ip in ('::1', 'fc00::1', 'fd12:3456::7', 'fe80::1', 'FE80::1', '[fd00::5]', 'fe80::1%eth0'):
            with self.subTest(ip=ip):
                self.assertIs(is_private_source(ip), True)

    def test_mapped_is_unpacked(self):
        self.assertIs(is_private_source('::ffff:10.0.0.5'), True)
        self.assertIs(is_private_source('::ffff:192.168.200.2'), True)
        self.assertIs(is_private_source('::ffff:203.0.113.5'), False)
        self.assertIs(is_private_source('::ffff:100.64.0.1'), False)

    def test_public_and_cgnat_are_not(self):
        for ip in ('203.0.113.5', '198.51.100.7', '192.0.2.1', '8.8.8.8', '100.64.0.1', '100.127.255.254',
                   '172.15.255.255', '172.32.0.1', '192.169.0.1', '11.0.0.1', '2001:db8::1', 'fbff::1', 'fec0::1'):
            with self.subTest(ip=ip):
                self.assertIs(is_private_source(ip), False)

    def test_special_are_not(self):
        for ip in ('0.0.0.0', '::', '255.255.255.255', '224.0.0.1', 'ff02::1'):
            with self.subTest(ip=ip):
                self.assertIs(is_private_source(ip), False)

    def test_zone_only_on_link_local(self):
        self.assertIs(is_private_source('fd00::5%eth0'), False)
        self.assertIs(is_private_source('10.0.0.5%eth0'), False)
        self.assertIs(is_private_source('::ffff:10.0.0.5%eth0'), False)

    def test_fail_closed_on_garbage(self):
        for ip in (None, '', ' ', 'localhost', 'example.org', '10.0.0', '10.0.0.5/8', '10.0.0.5\n', b'10.0.0.5',
                   ('10.0.0.5', 10093), 167772165, True, '１０.0.0.5', '10.0.0.5 extra'):
            with self.subTest(ip=ip):
                self.assertIs(is_private_source(ip), False)

    def test_only_exact_text(self):
        for ip in (' 10.0.0.5', '10.0.0.5 ', '\t10.0.0.5', '\r\n10.0.0.5', '010.0.0.5', '10.000.0.5', ' ::1'):
            with self.subTest(ip=ip):
                self.assertIs(is_private_source(ip), False)

    def test_error_inside_is_false(self):
        with mock.patch.object(private_source, '_address', side_effect=RuntimeError('boom')):
            self.assertIs(is_private_source('10.0.0.5'), False)

    def test_nets_are_the_config_list(self):
        from core.security.config import PRIVATE_NETS
        self.assertEqual(tuple(str(n) for n in private_source._NETS), PRIVATE_NETS)
        self.assertNotIn('100.64.0.0/10', PRIVATE_NETS)


if __name__ == '__main__':
    unittest.main()
