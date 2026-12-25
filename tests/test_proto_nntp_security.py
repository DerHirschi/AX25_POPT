"""
NNTP server and the security system (spec doc/protokolle/bbs_nntp.md section 6; section 11 items 12d, 19, 21, 22):
independent tests of DEV-Testwache with FakeSecurity (the real API names). Skipped until the NNTP server exists.
Items 20 and 23 (setup hints / audit, console MAILSRV NNTP and PRP SET_CONFIG) follow once DEV-BBS names the
facade and console commands (the POP3 tests 6.6/6.8/M1 are the pattern).
"""
import unittest

from tests import nntp_spec_fakes as F
from tests.nntp_spec_fakes import CODES, code

skip = unittest.skipUnless(F.SESSION_BUILT, F.SKIP_TEXT)


@skip
class ConnectionGateTest(F.WorldCase):
    """ item 19 (6.2) """

    def test_accept_false_no_greeting(self):
        self.w.sec.ban(F.FOREIGN_IP)
        h = self.w.session(ip=F.FOREIGN_IP)
        self.assertEqual(h.greeting, [])
        self.assertTrue(h.closed)
        self.assertTrue(any(c[1][0] == 'nntp' for c in self.w.sec.calls_of('accept')))

    def test_check_data_once_on_the_first_line(self):
        h = self.w.session()
        h.cmd('CAPABILITIES')
        h.cmd('DATE')
        h.cmd('HELP')
        calls = self.w.sec.calls_of('check_data')
        self.assertEqual(len(calls), 1, calls)
        self.assertEqual(calls[0][1][0], 'nntp')
        self.assertEqual(calls[0][2].get('expect'), 'text')

    def test_http_first_line_closes(self):
        h = self.w.session()
        h.feed(b'GET / HTTP/1.1\r\nHost: x\r\n\r\n')
        self.assertTrue(h.closed)
        self.assertEqual(len(self.w.sec.reports_of('protocol_probe', service='nntp')), 1)

    def test_ban_during_session_ends_it(self):
        self.bulletins(1)
        h = self.login()
        self.w.sec.ban(F.LOCAL_IP)
        h.cmd('GROUP ' + F.group_name('AMSAT'))
        h.tick(1)
        self.assertTrue(h.closed)

    def test_reports_only_under_nntp(self):
        h = self.w.session()
        F.login(h, password='falsch-beispiel')
        F.login(h)
        self.assertEqual(self.w.sec.reports_of(service='mail'), [])
        self.assertEqual({r['service'] for r in self.w.sec.reports}, {'nntp'})

    def test_count_per_block_not_per_line(self):
        h = self.w.session()
        h.feed(b'DATE\r\nDATE\r\nDATE\r\nHELP\r\n')
        rx = [c for c in self.w.sec.counts if c[0] == 'nntp' and c[2]]
        self.assertEqual(len(rx), 1, rx)


@skip
class FirstLinePasswordTest(F.WorldCase):
    """ item 12d (6.2, 280 S4) """

    def test_check_data_gets_no_password(self):
        h = self.w.session()
        h.cmd('AUTHINFO PASS ' + F.USER_PW)
        calls = self.w.sec.calls_of('check_data')
        self.assertEqual(len(calls), 1)
        data = calls[0][1][2]
        self.assertTrue(data.upper().startswith(b'AUTHINFO PASS'), data)
        self.assertNotIn(F.USER_PW.encode(), data)
        self.assertEqual(data.strip().upper(), b'AUTHINFO PASS')


@skip
class FailClosedTest(F.WorldCase):
    """ item 21 (6.7): a raising stub never lets a client in """

    def _no_login(self, name):
        self.w.sec.raise_on.add(name)
        with F.LogCapture():
            try:
                h = self.w.session()
            except F.StubDown:
                self.fail(f'{name} raising reached the caller')
            if h.closed:
                return
            reply = F.login(h)
        self.assertFalse(reply and code(reply[-1]) == CODES['pass_ok'], f'{name} down: {reply!r}')

    def test_security_stubs(self):
        for name in ('accept', 'check_data', 'allow', 'allow_tx', 'login_wait', 'login_wait_ip'):
            with self.subTest(name=name):
                self._no_login(name)
                self.w.sec.raise_on.clear()

    def test_userdb_down(self):
        self.w.userdb.fail = True
        h = self.w.session()
        with F.LogCapture():
            reply = F.login(h)
        self.assertEqual(reply[:1], [F.AUTH_FAILED_LINE])

    def test_verify_raises(self):
        import contextlib
        h = self.w.session()
        with contextlib.ExitStack() as stack, F.LogCapture():
            F.P.patch_verify(stack, side_effect=RuntimeError('verify test stub'))
            reply = F.login(h)
        self.assertFalse(reply and code(reply[-1]) == CODES['pass_ok'], reply)

    def test_without_security_own_brake(self):
        self.w.with_security = False
        h = self.w.session()
        for _ in range(F.LOGIN_ATTEMPTS):
            if h.closed:
                break
            early = h.cmd('AUTHINFO USER ' + F.USER) and h.cmd('AUTHINFO PASS falsch-beispiel')
            self.assertEqual(early, [], 'no 1 s delay without the security system')
            h.tick(F.PASS_DELAY + 0.05)
        self.assertTrue(h.closed)


@skip
class RevocationTest(F.WorldCase):
    """ item 22 (6.6): mail_access off ends a running session of the call """

    def test_mail_access_off(self):
        self.bulletins(1)
        h = self.login()
        other = self.login(ip='127.0.0.2', call=F.USER2, password=F.USER2_PW)
        F.revoke(self.w, F.USER)
        h.tick(F.REVOKE_RECHECK + 1)
        self.assertTrue(h.closed)
        self.assertFalse(other.closed)

    def test_password_removed(self):
        h = self.login()
        F.revoke(self.w, F.USER, what='mail_pw')
        h.tick(F.REVOKE_RECHECK + 1)
        self.assertTrue(h.closed)

    def test_recheck_without_hook(self):
        # the 30 s recheck alone (no hook called): the UserDB entry changes only
        h = self.login()
        self.w.userdb.db[F.USER].mail_access = False
        h.tick(F.REVOKE_RECHECK + 1)
        h.cmd('DATE')
        self.assertTrue(h.closed)


if __name__ == '__main__':
    unittest.main()
