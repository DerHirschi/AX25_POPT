"""
N199 (user decision, SECURITY>KOORDINATION-594): the remote GUI listener in the home network without TLS.
- (a) it starts outside loopback without TLS (0.0.0.0); listener_open has its own text, severity warn;
  login and step-up audit say tls=False;
- (b) SOLL B: without TLS only private sources, right after accept, before any byte - 203.0.113.5 and 100.64.0.1
  (CGNAT) refused as 'not_whitelisted', 10.0.0.5 and ::ffff:10.0.0.5 admitted; with TLS 203.0.113.5 reaches the
  login as before;
- (d) SOLL D: no reveal (secret_read) through a listener outside loopback without TLS; loopback without TLS keeps it.
Port 0 (any free port), calls MD<n>xxx, addresses RFC 5737 / RFC 6598.
"""
import shutil
import socket
import unittest
from unittest import mock

import test_gui_listener_loopback_r66 as L

PUBLIC, CGNAT, LAN, LAN_MAPPED = '203.0.113.5', '100.64.0.1', '10.0.0.5', '::ffff:10.0.0.5'


def verify(listener, ip):
    """ the server's check right after accept for a source ip (a real socket as the request, closed after) """
    a, b = socket.socketpair()
    try:
        ok = listener.server._verify(a, (ip, 40000))
        with listener.server._conn_lock:
            state = listener.server._conns.pop(a, None)
            if state is not None:
                listener.server._per_ip.pop(state.peer_ip, None)
        return ok
    finally:
        a.close()
        b.close()


class PlainLan(L.Env):
    """ bound to 0.0.0.0 without TLS (the tests connect over 127.0.0.1, a private source) """
    extra = {'host': '0.0.0.0'}

    def test_starts_and_is_plain(self):
        self.assertTrue(self.listener.plain)
        self.assertIsNotNone(self.listener.server)

    def test_notice_text_and_warn(self):
        opened = self.sec.notices('listener_open')
        self.assertEqual(len(opened), 1)
        self.assertEqual((opened[0][3]['tls'], opened[0][3]['plain'], opened[0][4]), (False, True, 'warn'))

    def test_sources(self):
        for ip, ok in ((PUBLIC, False), (CGNAT, False), (LAN, True), (LAN_MAPPED, True), ('', False),
                       ('not an address', False)):
            with self.subTest(ip=ip):
                before = len(self.sec.reports('not_whitelisted'))
                self.assertIs(verify(self.listener, ip), ok)
                self.assertEqual(len(self.sec.reports('not_whitelisted')) - before, 0 if ok else 1)

    def test_refused_before_the_ban_and_whitelist_check(self):
        with mock.patch.object(self.listener.security, 'admit', side_effect=AssertionError('read on')):
            self.assertFalse(verify(self.listener, PUBLIC))

    def test_whitelist_is_the_intersection(self):
        """ KANN B2: a private source still has to pass the security system's gui whitelist (admit) """
        with mock.patch.object(self.listener.security, 'admit', return_value=False):
            self.assertFalse(verify(self.listener, LAN))

    def test_helper_error_fails_closed(self):
        with mock.patch('core.security.private_source.is_private_source', side_effect=RuntimeError('x')):
            self.assertFalse(verify(self.listener, LAN))

    def test_login_audit_says_no_tls(self):
        c = self.conn()
        self.ok_login(c)
        audits = [x for x in self.sec.calls if x[0] == 'audit' and x[2] == 'login_ok']
        self.assertEqual([x[5].get('tls') for x in audits], [False])

    def test_no_reveal(self):
        c = self.conn()
        a = self.ok_login(c)
        status, answer, _ = self.send(c, 'POST', '/gui/v1/query', {'name': 'channels', 'reveal': True}, a['token'])
        self.assertEqual(status, 403, answer)
        self.assertIn('TLS', answer['msg'])
        refused = [x for x in self.sec.calls if x[0] == 'audit' and x[2] == 'secret_refused']
        self.assertEqual([(x[5]['why'], x[5]['tls']) for x in refused], [('no_tls', False)])
        self.assertEqual(self.send(c, 'POST', '/gui/v1/query', {'name': 'channels'}, a['token'])[0], 200)


class LoopbackPlain(L.Env):
    """ 127.0.0.1 without TLS (today's default): no filter, no new refusal """
    def test_not_plain(self):
        self.assertFalse(self.listener.plain)
        self.assertTrue(verify(self.listener, PUBLIC))      # a loopback listener never gets such a source

    def test_reveal_is_not_refused_for_tls(self):
        c = self.conn()
        a = self.ok_login(c)
        status, answer, _ = self.send(c, 'POST', '/gui/v1/query', {'name': 'channels', 'reveal': True}, a['token'])
        self.assertNotIn('only over TLS', str(answer))
        self.assertFalse([x for x in self.sec.calls if x[0] == 'audit' and x[2] == 'secret_refused'])

    def test_notice_text(self):
        self.assertEqual(self.sec.notices('listener_open')[0][3]['plain'], False)


@unittest.skipUnless(shutil.which('openssl'), 'openssl not here')
class WithTls(L.TestTls):
    """ with TLS everything as before: a public source reaches the login """
    def test_public_source_admitted(self):
        self.assertFalse(self.listener.plain)
        self.assertTrue(verify(self.listener, PUBLIC))

    def test_login_audit_says_tls(self):
        c = self.conn()
        self.ok_login(c)
        audits = [x for x in self.sec.calls if x[0] == 'audit' and x[2] == 'login_ok']
        self.assertEqual([x[5].get('tls') for x in audits], [True])

    test_login_over_tls = None      # inherited, runs in test_gui_listener_loopback_r66


if __name__ == '__main__':
    unittest.main()
