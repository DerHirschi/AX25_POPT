"""
N199 (user decision, SECURITY>KOORDINATION-594): the remote GUI listener in the home network without TLS.
- (a) it starts outside loopback without TLS (0.0.0.0); listener_open has its own text, severity warn;
  login and step-up audit say tls=False;
- (b) was SOLL B (only private sources); since KOORDINATION>WEB-68 (the user's decision 29.12.) a public source
  without TLS is admitted too - a warning in the log, ban and whitelist decide as for every source, and its login
  writes the audit line gui_plain_public (a private one does not); with TLS 203.0.113.5 reaches the login as before;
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
        """ WEB-68: public and CGNAT sources are admitted too, never reported as not_whitelisted """
        for ip in (PUBLIC, CGNAT, LAN, LAN_MAPPED):
            with self.subTest(ip=ip):
                with mock.patch('web.gui_listener.log_throttled') as warned:     # once per run: not the order
                    self.assertIs(verify(self.listener, ip), True)
                if ip in (PUBLIC, CGNAT):
                    text = warned.call_args[0][3]
                    self.assertIn('clear text', text)
                    self.assertNotIn(ip, text)                          # masked
                else:
                    warned.assert_not_called()
        self.assertEqual(self.sec.reports('not_whitelisted'), [])

    def test_public_source_still_passes_ban_and_whitelist(self):
        with mock.patch.object(self.listener.security, 'admit', return_value=False):
            self.assertFalse(verify(self.listener, PUBLIC))

    def test_login_from_a_public_source_audited(self):
        c = self.conn()
        with mock.patch('web.gui_listener._private', return_value=False):
            self.ok_login(c)
        plain = [x for x in self.sec.calls if x[0] == 'audit' and x[2] == 'gui_plain_public']
        self.assertEqual(len(plain), 1, self.sec.calls)
        self.assertEqual(plain[0][5].get('way'), 'login')
        self.assertEqual(plain[0][3:5], (L.CALL, '127.0.0.1'))
        self.assertNotIn(L.PW, repr(plain))

    def test_login_from_the_home_network_not_audited_as_public(self):
        self.ok_login(self.conn())
        self.assertFalse([x for x in self.sec.calls if x[0] == 'audit' and x[2] == 'gui_plain_public'])

    def test_whitelist_is_the_intersection(self):
        """ KANN B2: a private source still has to pass the security system's gui whitelist (admit) """
        with mock.patch.object(self.listener.security, 'admit', return_value=False):
            self.assertFalse(verify(self.listener, LAN))

    def test_helper_error_counts_as_public(self):
        """ a source the helper cannot read counts as public: admitted with the warning, audited at its login """
        with mock.patch('core.security.private_source.is_private_source', side_effect=RuntimeError('x')):
            with mock.patch('web.gui_listener.log_throttled') as warned:
                self.assertTrue(verify(self.listener, LAN))
            warned.assert_called_once()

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
