"""KOORDINATION>CORE-244 (Testwache PRIO 194): the log line of an own bind / listen address (ax25Error.fmt_bind:
AXIP bind, Telnet listen, TNC-EMU) keeps loopback (127.0.0.0/8, ::1, IPv4-mapped), wildcard (0.0.0.0, ::) and
'localhost' plain - with two instances on one computer the taken bind address is what the user needs to see. Every
other address and every host name stays masked; a peer's address is always masked (mask_host / fmt_addr: from
loopback it may stand for a tunnel). Counter-check: fmt_bind as fmt_addr - test_bind_local_plain is red.
Addresses RFC 5737 / RFC 1918 test nets / RFC 3849, ports 10093+n.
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

    def test_bind_local_plain(self):
        from ax25.ax25Error import fmt_bind
        for host in PLAIN:
            with self.subTest(host=host):
                self.assertTrue(lh.host_is_local(host))
                got = fmt_bind((host, 10093))
                self.assertFalse(got.startswith('host-'), got)
                self.assertTrue(got.endswith(':10093'), got)
        self.assertEqual(fmt_bind(('127.0.0.1', 10093)), '127.0.0.1:10093')
        self.assertEqual(fmt_bind(('0.0.0.0', 10094)), '0.0.0.0:10094')
        self.assertEqual(fmt_bind(('::1', 10095)), '[::1]:10095')
        self.assertEqual(fmt_bind(('', 10096)), '-')

    def test_bind_others_masked(self):
        from ax25.ax25Error import fmt_bind
        for host in MASKED:
            with self.subTest(host=host):
                self.assertFalse(lh.host_is_local(host))
                got = fmt_bind((host, 10093))
                self.assertTrue(got.startswith('host-'), got)
                self.assertNotIn(host, got)

    def test_peer_always_masked(self):
        # a peer from loopback may stand for a tunnel or proxy: mask_host / fmt_addr mask every host
        from ax25.ax25Error import fmt_addr
        for host in PLAIN + MASKED:
            with self.subTest(host=host):
                self.assertTrue(lh.mask_host(host).startswith('host-'))
                self.assertTrue(fmt_addr((host, 10093)).startswith('host-'))
        self.assertEqual(lh.mask_host(''), '')
        self.assertEqual(lh.mask_host(None), '')

    def test_broken_is_not_local(self):
        for host in ('127.0.0.256', '0.0.0', '[::1', 'local host'):
            self.assertFalse(lh.host_is_local(host), host)

    def test_bind_lines_use_fmt_bind(self):
        # the own bind / listen lines; connect-to, TX-to and client lines keep fmt_addr
        import os
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        for rel, text in (('ax25/ax25_ports/ax25Port_AXIP.py', 'AXIP bind failed ({fmt_bind('),
                          ('ax25/ax25_ports/ax25Port_Telnet.py', 'cannot listen on {fmt_bind('),
                          ('ax25/ax25_ports/ax25Port_TNC_EMU.py', 'bind {fmt_bind('),
                          ('ax25/ax25_ports/telnet/telnet_server.py', 'server bind {fmt_bind(')):
            with open(os.path.join(root, rel), encoding='utf-8') as f:
                self.assertIn(text, f.read(), rel)


if __name__ == '__main__':
    unittest.main()
