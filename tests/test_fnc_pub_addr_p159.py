"""
fnc/pub_addr (SECURITY>KOORDINATION-716 MUSS 1, KOORDINATION>WEB-50): one positive list for every public address a
sysop types in - the AXIP address of the user DB sync (axip_pub) and the public address of an access in MAP (P159).
No real address may be written in a test: a global IPv4 address is simulated by patching is_global on an RFC 5737
address. Host names only under example.org/example.net, ports from 10093.
"""
import ipaddress
import unittest
from unittest import mock

from fnc import pub_addr
from UserDB.sync import axip_pub

GLOBAL = mock.patch.object(ipaddress.IPv4Address, 'is_global', new=property(lambda self: True))
GLOBAL6 = mock.patch.object(ipaddress.IPv6Address, 'is_global', new=property(lambda self: True))


class TestCheck(unittest.TestCase):

    def test_host_names(self):
        self.assertEqual(pub_addr.check(' Telnet.Example.ORG:10094 '), 'telnet.example.org:10094')
        self.assertEqual(pub_addr.check('bbs.example.org', need_port=False), 'bbs.example.org')
        self.assertEqual(pub_addr.check('a-b.example.net:1'), 'a-b.example.net:1')

    def test_port_rules(self):
        for value in ('x.example.net', 'x.example.net:0', 'x.example.net:65536', 'x.example.net:', 'x.example.net:x',
                      'x.example.net:+1', 'x.example.net:1 0', 'x.example.net:¹', 'x.example.net:١'):
            with self.subTest(value=value):
                self.assertIsNone(pub_addr.check(value))
        self.assertIsNone(pub_addr.check('x.example.net:123456', need_port=False))

    def test_refused_always(self):
        for value in ('192.0.2.7:10093', '198.51.100.1:10093', '203.0.113.9:10093',       # documentation
                      '10.0.0.5:10093', '172.16.1.1:10093', '192.168.7.3:10093', '127.0.0.1:10093',
                      '169.254.1.1:10093', '100.64.0.1:10093', '224.0.0.1:10093', '0.0.0.0:10093',
                      '255.255.255.255:10093', '3232235777:10093',
                      '0300.0250.7.3:10093', '192.168.007.003:10093', '1.2.3:10093', 'localhost:10093',
                      '-a.example.net:1', 'a-.example.net:1', 'x' * 90 + '.net:1', 'höst.example.org:10093',
                      'host.example.org\x1b:10093', 'host .example.org:10093', 'http://bbs.example.org',
                      '', '   ', None, 7, b'x.example.net:10093'):
            with self.subTest(value=value):
                self.assertIsNone(pub_addr.check(value))
                self.assertIsNone(pub_addr.check(value, need_port=False, ipv6=True))

    def test_ipv6(self):
        for value in ('[2001:db8::1]:10093', '2001:db8::1', '[::1]', '[fe80::1]', '[fd00::1]:10093', '[ff02::1]',
                      '[::ffff:10.0.0.5]', '[fe80::1%eth0]', '[2001:db8::1', '[2001:db8::1]x', '[]:10093'):
            with self.subTest(value=value):
                self.assertIsNone(pub_addr.check(value, need_port=False, ipv6=True))
        self.assertIsNone(pub_addr.check('[2001:db8::1]:10093'))            # no IPv6 unless asked for

    def test_global_addresses_pass(self):
        with GLOBAL:
            self.assertEqual(pub_addr.check('203.0.113.9:10093'), '203.0.113.9:10093')
            self.assertEqual(pub_addr.check('203.0.113.9', need_port=False), '203.0.113.9')
            self.assertIsNone(pub_addr.check('100.64.0.1:10093'))           # CGNAT stays refused
            self.assertIsNone(pub_addr.check('224.0.0.1:10093'))            # multicast stays refused
            self.assertIsNone(pub_addr.check('203.0.113.09:10093'))         # strict dotted quad only
            # an IPv4-mapped IPv6 address is checked as its IPv4 address
            self.assertEqual(pub_addr.check('[::ffff:203.0.113.9]:10093', ipv6=True), '203.0.113.9:10093')
            self.assertIsNone(pub_addr.check('[::ffff:100.64.0.1]:10093', ipv6=True))
        with GLOBAL6:
            self.assertEqual(pub_addr.check('[2001:DB8::1]:10093', ipv6=True), '[2001:db8::1]:10093')
            self.assertEqual(pub_addr.check('2001:db8::1', need_port=False, ipv6=True), '[2001:db8::1]')
            self.assertIsNone(pub_addr.check('[ff0e::1]:10093', ipv6=True))  # multicast stays refused
            for value in ('[2001:db8::1%eth0]:10093', '2001:db8::1%eth0', '[2001:db8::1%25]:10093',
                          'bbs%2e.example.org'):      # SECURITY>WEB-90 KANN: no zone index, no '%' at all
                with self.subTest(value=value):
                    self.assertIsNone(pub_addr.check(value, need_port=False, ipv6=True))

    def test_max_len(self):
        host = 'a' * 60 + '.example.org'
        self.assertEqual(pub_addr.check(host + ':10093'), host + ':10093')
        self.assertIsNone(pub_addr.check('a' * 70 + '.example.org:10093'))

    def test_never_raises(self):
        class Evil(str):
            def strip(self, *_a):
                raise RuntimeError('x')
        self.assertIsNone(pub_addr.check(Evil('x.example.net:10093')))


class TestAxipPubShares(unittest.TestCase):
    """ axip_pub.check is the shared rule with port and without IPv6 (behaviour of P122 S2 kept) """

    def test_same_rule(self):
        for value in ('md2bbs.example.net:10093', '10.0.0.5:10093', 'md2bbs.example.net', '[2001:db8::1]:10093',
                      '203.0.113.9:10093', 'x.example.net:¹'):
            with self.subTest(value=value):
                self.assertEqual(axip_pub.check(value), pub_addr.check(value, need_port=True, ipv6=False))
        self.assertEqual(axip_pub.MAX_LEN, pub_addr.MAX_LEN)


if __name__ == '__main__':
    unittest.main()
