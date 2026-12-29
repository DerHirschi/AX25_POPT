"""KOORDINATION>CORE-244 (Testwache PRIO 194): the log mask (cfg.log_helpers.mask_host, also ax25Error.fmt_addr)
keeps loopback (127.0.0.0/8, ::1, IPv4-mapped), wildcard (0.0.0.0, ::) and 'localhost' plain - they name no other
computer, and with two instances on one computer the taken bind address is what the user needs to see. Every
other address and every host name stays masked. Counter-check: without the host_is_local branch in mask_host
test_local_stays_plain is red. Addresses RFC 5737 / RFC 1918 test nets / RFC 3849, ports 10093+n.
"""
import cli  # noqa: F401  (import order)
import unittest

from cfg import log_helpers as lh

PLAIN = ('127.0.0.1', '127.1.2.3', '::1', '[::1]', '0.0.0.0', '::', 'localhost', 'LOCALHOST', ' 127.0.0.1 ',
         '::ffff:127.0.0.1')
MASKED = ('10.0.0.5', '172.16.1.1', '192.0.2.7', '203.0.113.9', '198.51.100.1', 'fe80::1', '2001:db8::1',
          '::ffff:192.0.2.7', 'box.example.org', 'localhost.example.org', '127.0.0.1.example.org', 'host-abc123')


class TestMaskHostLocalPlain(unittest.TestCase):
    def setUp(self):
        lh.set_host_key(b'k' * 32)
        self.addCleanup(lh.set_host_key, None)

    def test_local_stays_plain(self):
        for host in PLAIN:
            with self.subTest(host=host):
                self.assertTrue(lh.host_is_local(host))
                self.assertEqual(lh.mask_host(host), host.strip())

    def test_others_stay_masked(self):
        for host in MASKED:
            with self.subTest(host=host):
                self.assertFalse(lh.host_is_local(host))
                got = lh.mask_host(host)
                self.assertTrue(got.startswith('host-') and len(got) == 11, got)
                self.assertNotIn(host, got)

    def test_empty_and_broken(self):
        self.assertEqual(lh.mask_host(''), '')
        self.assertEqual(lh.mask_host(None), '')
        for host in ('127.0.0.256', '0.0.0', '[::1', 'local host'):
            self.assertFalse(lh.host_is_local(host), host)

    def test_fmt_addr(self):
        from ax25.ax25Error import fmt_addr
        self.assertEqual(fmt_addr(('127.0.0.1', 10093)), '127.0.0.1:10093')
        self.assertEqual(fmt_addr(('0.0.0.0', 10094)), '0.0.0.0:10094')
        self.assertTrue(fmt_addr(('192.0.2.7', 10095)).startswith('host-'))


if __name__ == '__main__':
    unittest.main()
