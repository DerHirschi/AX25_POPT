"""
POP3 server of the PoPT BBS (spec pop3_spec 621689c74): login (3.2), waits (6.3), maildrop lock (3.6), the fixed
1 s PASS delay, plain login only local (6.11), logs without secrets (6.9), DB off (5).
Pop3Session without a socket (tests/pop3_spec_fakes.py). Skipped until DEV-BBS builds R57.
"""
import contextlib
import time
import unittest
from unittest import mock

from tests import pop3_spec_fakes as F

WRONG = 'falsches-passwort'


@unittest.skipUnless(F.SESSION_BUILT, F.SKIP_TEXT)
class LoginTest(F.WorldCase):
    def setUp(self):
        super().setUp()
        self.mails(3)
        self.w.userdb.add('MD3OFF', 'passwort-off', access=False)
        self.w.userdb.add('MD4NPW', None)

    def test_success(self):
        """ item 2, 3.2: USER +OK, PASS -> '+OK 3 messages', TRANSACTION; login_ok reported (6.3) """
        h = self.w.session()
        self.assertEqual(h.cmd('USER ' + F.USER), [b'+OK'])
        reply = h.cmd('PASS ' + F.USER_PW) + h.tick(F.PASS_DELAY + 0.05)
        self.assertEqual(reply, [b'+OK 3 messages'])
        self.assertEqual(h.state, 'TRANSACTION')
        ok = self.w.sec.reports_of('login_ok', 'pop3')
        self.assertEqual(len(ok), 1)
        self.assertEqual(ok[0]['call'], F.USER)
        self.assertEqual(ok[0]['ip'], F.LOCAL_IP)

    def test_user_always_ok(self):
        """ 3.2.1: '+OK' also for unknown calls (no user enumeration) """
        h = self.w.session()
        self.assertEqual(h.cmd('USER MD9UNK'), [b'+OK'])
        self.assertEqual(h.cmd('USER ' + F.USER), [b'+OK'])

    def test_ssid_cut(self):
        """ 3.2.1: the SSID is cut (base call) """
        h = self.w.session()
        self.assertEqual(F.user_pass(h, 'MD1XYZ-5', F.USER_PW), [b'+OK 3 messages'])

    def test_user_lowercase(self):
        """ 3.2.1 / 2.2: the call like the BBS login (upper case) """
        h = self.w.session()
        self.assertEqual(F.user_pass(h, 'md1xyz', F.USER_PW), [b'+OK 3 messages'])

    def test_password_with_spaces(self):
        """ 3.2.2: the rest of the line after one SP """
        self.w.userdb.add('MD5SPC', 'mit leer zeichen')
        h = self.w.session()
        self.assertEqual(F.user_pass(h, 'MD5SPC', 'mit leer zeichen')[-1][:3], b'+OK')

    def test_utf8_password(self):
        """ 2.2: bytes >= 0x80 accepted in the PASS argument (UTF-8 password) """
        self.w.userdb.add('MD6UTF', 'Grüße-Passwort')
        h = self.w.session()
        self.assertEqual(F.user_pass(h, 'MD6UTF', 'Grüße-Passwort')[-1][:3], b'+OK')

    def test_four_refusals_same_text(self):
        """ item 2: wrong password, unknown call, mail_access off, no mail_pw -> the SAME text """
        for call, pw in ((F.USER, WRONG), ('MD9UNK', WRONG), ('MD3OFF', 'passwort-off'), ('MD4NPW', 'irgendwas1')):
            h = self.w.session()
            reply = F.user_pass(h, call, pw)
            self.assertEqual(reply, [F.LOGIN_FAILED], call)
            self.assertNeverTransaction(h, reply)
            h.lost()

    def test_failure_reports_and_reasons(self):
        """ item 4 + 6.3: each failure = report('pop3', ip, 'login_fail', call, attempt, reason); reason only there """
        cases = ((F.USER, WRONG, 'password'), ('MD9UNK', WRONG, 'unknown'), ('MD3OFF', 'passwort-off', 'no_access'),
                 ('MD4NPW', 'irgendwas1', 'no_password'))
        for call, pw, reason in cases:
            h = self.w.session()
            before = len(self.w.sec.reports_of('login_fail'))
            reply = F.user_pass(h, call, pw)
            fails = self.w.sec.reports_of('login_fail')[before:]
            self.assertEqual(len(fails), 1, (call, fails))
            self.assertEqual(fails[0]['service'], 'pop3')
            self.assertEqual(fails[0]['ip'], F.LOCAL_IP)
            self.assertEqual(fails[0]['call'], call)
            self.assertEqual(fails[0]['reason'], reason)
            self.assertEqual(fails[0].get('attempt'), 1)
            self.assertEqual(fails[0]['port_id'], F.PORT_ID)
            self.assertNotIn(reason.encode(), b' '.join(reply))
            h.lost()

    def test_exactly_one_report_per_failure_never_under_mail(self):
        """ 6.3 / 6.13 point 4 (spec 621689c74, SECURITY>BBS-55): ONLY report('pop3', ...); never report('mail', ...)
            - the login guard maps pop3 to the group itself, a second report would count twice """
        h = self.w.session()
        for n in (1, 2):
            F.user_pass(h, F.USER, WRONG)
            self.assertEqual(len(self.w.sec.reports_of('login_fail')), n)
        self.assertEqual(self.w.sec.reports_of(service='mail'), [])
        self.assertEqual([c for c in self.w.sec.calls_of('report') if c[1][0] != 'pop3'], [])
        self.assertEqual([r.get('attempt') for r in self.w.sec.reports_of('login_fail')], [1, 2])

    def test_no_report_under_mail_on_success(self):
        """ 6.3 (SECURITY>BBS-55): login_ok only under 'pop3' too """
        F.user_pass(self.w.session())
        self.assertEqual(self.w.sec.reports_of(service='mail'), [])

    def test_three_failures_close(self):
        """ item 4, 3.2.5: after 3 failures in one session the server closes it """
        h = self.w.session()
        for i in range(F.LOGIN_ATTEMPTS):
            self.assertEqual(F.user_pass(h, F.USER, WRONG), [F.LOGIN_FAILED])
            if i < F.LOGIN_ATTEMPTS - 1:
                self.assertFalse(h.closed, i)
        self.assertTrue(h.closed)

    def test_refused_when_banned_in_userdb(self):
        """ 3.2.3.5 / 6.7: a call with a BBS ban (UserDB blocked) never logs in; same text """
        self.w.userdb.db[F.USER].blocked = True
        h = self.w.session()
        reply = F.user_pass(h)
        self.assertEqual(reply, [F.LOGIN_FAILED])
        self.assertNeverTransaction(h, reply)

    def test_refused_when_call_locked_by_bbs(self):
        """ 3.2.3.5 / 6.3: the BBS call lock (bbs_user_login, provider bbs_call) is checked too """
        import cli  # noqa: F401
        from bbs import bbs_user_login
        bbs_user_login.reset()
        self.addCleanup(bbs_user_login.reset)
        for _ in range(bbs_user_login.LOCK_FAILS + 1):
            bbs_user_login.note_fail(F.USER)
        self.assertTrue(bbs_user_login.is_locked(F.USER))
        h = self.w.session()
        reply = F.user_pass(h)
        self.assertEqual(reply, [F.LOGIN_FAILED])
        self.assertNeverTransaction(h, reply)

    def test_own_station_call_no_trusted_path(self):
        """ 3.2.7: the own station call logs in like everybody, also from localhost - no password, no login """
        self.w.userdb.add(F.OWN_CALL, None, access=True)
        h = self.w.session(ip=F.LOCAL_IP)
        reply = F.user_pass(h, F.OWN_CALL, '')
        self.assertNeverTransaction(h, reply)
        h2 = self.w.session(ip=F.LOCAL_IP)
        reply = F.user_pass(h2, F.OWN_CALL, 'beliebig-123')
        self.assertEqual(reply, [F.LOGIN_FAILED])

    def test_never_creates_userdb_entry(self):
        """ 3.2: an unknown call is looked up, never added (FakeUserDB asserts add_new=False) """
        F.user_pass(self.w.session(), 'MD9UNK', WRONG)
        self.assertNotIn('MD9UNK', self.w.userdb.db)
        self.assertTrue(all(add_new is False for _c, add_new in self.w.userdb.calls))


@unittest.skipUnless(F.SESSION_BUILT, F.SKIP_TEXT)
class LoginTimingTest(F.WorldCase):
    world_kw = {'iterations': None}         # the real PBKDF2 iterations of telnet_auth: the dummy hash costs the same

    def setUp(self):
        super().setUp()
        self.w.userdb.add('MD3OFF', 'passwort-off', access=False)
        self.w.userdb.add('MD4NPW', None)

    def _time(self, call, pw):
        best = None
        for _ in range(2):
            h = self.w.session()
            h.cmd('USER ' + call)
            t0 = time.perf_counter()
            h.cmd('PASS ' + pw)
            h.tick(F.PASS_DELAY + 0.05)
            dt = time.perf_counter() - t0
            best = dt if best is None else min(best, dt)
            h.lost()
        return best

    def test_nearly_same_time(self):
        """ item 2, 3.2.3: all four refusals cost nearly the same (dummy hash when there is no entry / no pw) """
        times = {name: self._time(call, pw) for name, call, pw in (
            ('password', F.USER, WRONG), ('unknown', 'MD9UNK', WRONG), ('no_access', 'MD3OFF', 'passwort-off'),
            ('no_password', 'MD4NPW', 'irgendwas1'))}
        slowest = max(times.values())
        for name, dt in times.items():
            self.assertGreater(dt, slowest / 3.0, (name, times))


@unittest.skipUnless(F.SESSION_BUILT, F.SKIP_TEXT)
class WaitTest(F.WorldCase):
    def setUp(self):
        super().setUp()
        self.mails(1)

    def _login_during_wait(self):
        with contextlib.ExitStack() as stack:
            verify = F.patch_verify(stack)
            h = self.w.session()
            before = len(self.w.sec.reports)
            reply = F.user_pass(h)
            new_reports = [r for r in self.w.sec.reports[before:] if r['kind'] in ('login_fail', 'login_ok')]
        return h, reply, verify, new_reports

    def test_wait_per_call(self):
        """ items 3/4, 6.3: login_wait('mail', call) > 0 -> password NOT checked, NOT reported, same -ERR at once """
        self.w.sec.fixed_wait[('mail', F.USER)] = 60.0
        h, reply, verify, reports = self._login_during_wait()
        self.assertEqual(reply, [F.LOGIN_FAILED])
        self.assertNeverTransaction(h, reply)
        verify.assert_not_called()
        self.assertEqual(reports, [])
        self.assertIn(('mail', F.USER), [(c[1][0], c[1][1]) for c in self.w.sec.calls_of('login_wait')])

    def test_wait_per_address(self):
        """ items 3/4/29, 6.3: login_wait_ip('pop3', ip) > 0 -> not checked, not reported """
        self.w.sec.fixed_wait_ip[('pop3', F.LOCAL_IP)] = 60.0
        h, reply, verify, reports = self._login_during_wait()
        self.assertEqual(reply, [F.LOGIN_FAILED])
        self.assertNeverTransaction(h, reply)
        verify.assert_not_called()
        self.assertEqual(reports, [])
        self.assertIn(('pop3', F.LOCAL_IP), [(c[1][0], c[1][1]) for c in self.w.sec.calls_of('login_wait_ip')])

    def test_no_wait_checks_password(self):
        """ item 3 Gegenprobe: without a wait the password is checked """
        h, reply, verify, reports = self._login_during_wait()
        self.assertEqual(reply[-1][:3], b'+OK')
        self.assertTrue(verify.called)
        self.assertEqual([r['kind'] for r in reports], ['login_ok'])

    def test_wait_answer_is_not_slower(self):
        """ 6.3: the server does not sleep in its thread during a wait (answer with the same 1 s delay of 3.2) """
        self.w.sec.fixed_wait[('mail', F.USER)] = 60.0
        with mock.patch('time.sleep', side_effect=AssertionError('sleep in the session')):
            h = self.w.session()
            h.cmd('USER ' + F.USER)
            h.cmd('PASS ' + F.USER_PW)
            self.assertEqual(h.tick(F.PASS_DELAY + 0.05), [F.LOGIN_FAILED])


@unittest.skipUnless(F.SESSION_BUILT, F.SKIP_TEXT)
class PassDelayTest(F.WorldCase):
    def _delay(self):
        h = self.w.session()
        h.cmd('USER ' + F.USER)
        with mock.patch('time.sleep', side_effect=AssertionError('sleep in the session')):
            self.assertEqual(h.cmd('PASS ' + F.USER_PW), [])
            self.assertEqual(h.tick(F.PASS_DELAY - 0.1), [])
            reply = h.tick(0.15)
        self.assertEqual(len(reply), 1)
        return reply

    def test_fixed_delay_success(self):
        """ item 36, 3.2.3 (Security 275 S2): every PASS answer after 1 s, a timer - never a sleep """
        self.mails(1)
        self.assertEqual(self._delay()[0][:3], b'+OK')

    def test_fixed_delay_failure(self):
        """ item 36: also a refusal """
        self.w.userdb.db[F.USER].mail_access = False
        self.assertEqual(self._delay(), [F.LOGIN_FAILED])


@unittest.skipUnless(F.SESSION_BUILT, F.SKIP_TEXT)
class PassDelayNoSecurityTest(PassDelayTest):
    """ item 36: the 1 s delay also with the security system off (6.12) """
    world_kw = {'sec_active': False}


@unittest.skipUnless(F.SESSION_BUILT, F.SKIP_TEXT)
class PassDelayWithoutSecurityObjectTest(PassDelayTest):
    """ item 36: and without any security object (get_security missing, 6.12) """
    world_kw = {'with_security': False}


@unittest.skipUnless(F.SESSION_BUILT, F.SKIP_TEXT)
class LockTest(F.WorldCase):
    def setUp(self):
        super().setUp()
        self.mails(2)

    def test_second_session_in_use(self):
        """ item 5, 3.6: second login of the call -> '-ERR [IN-USE] mailbox in use' and closed; first undisturbed """
        h1 = self.login()
        h2 = self.w.session()
        reply = F.user_pass(h2)
        self.assertEqual(reply, [F.IN_USE])
        self.assertTrue(h2.closed)
        self.assertEqual(h1.cmd('STAT')[0].split()[:2], [b'+OK', b'2'])
        self.assertEqual(h1.state, 'TRANSACTION')

    def test_in_use_is_no_event(self):
        """ 6.5: -ERR [IN-USE] (correct password) is not a login_fail """
        self.login()
        before = len(self.w.sec.reports_of('login_fail'))
        F.user_pass(self.w.session())
        self.assertEqual(len(self.w.sec.reports_of('login_fail')), before)

    def test_in_use_only_after_password(self):
        """ 3.6: the password is checked before - a wrong one gets the normal refusal """
        self.login()
        self.assertEqual(F.user_pass(self.w.session(), F.USER, WRONG), [F.LOGIN_FAILED])

    def test_other_call_not_locked(self):
        """ 3.6: one lock per call """
        self.mails(1, to_call=F.USER2, start=5000)
        self.login()
        h = self.w.session()
        self.assertEqual(F.user_pass(h, F.USER2, F.USER2_PW)[-1][:3], b'+OK')

    def test_released_on_disconnect(self):
        """ item 5: lock released when the connection breaks """
        h1 = self.login()
        h1.lost()
        self.assertEqual(F.user_pass(self.w.session())[-1][:3], b'+OK')

    def test_released_on_quit(self):
        """ 3.6: lock ends with the session """
        h1 = self.login()
        h1.cmd('QUIT')
        self.assertEqual(F.user_pass(self.w.session())[-1][:3], b'+OK')

    def test_released_on_idle_timeout(self):
        """ item 5 + 5: idle timeout TRANSACTION (600 s) closes, lock released """
        h1 = self.login()
        h1.tick(self.w.cfg['idle_trans'] - 5)
        self.assertFalse(h1.closed)
        h1.tick(10)
        self.assertTrue(h1.closed)
        self.assertEqual(F.user_pass(self.w.session())[-1][:3], b'+OK')

    def test_noop_resets_idle_timer(self):
        """ 3.4: NOOP resets the idle timer """
        h1 = self.login()
        for _ in range(3):
            h1.tick(self.w.cfg['idle_trans'] - 60)
            self.assertTrue(h1.cmd('NOOP')[0].startswith(b'+OK'))
        self.assertFalse(h1.closed)

    def test_max_session_length(self):
        """ 5: max session length 2 h, also with NOOPs """
        h1 = self.login()
        for _ in range(14):
            h1.tick(550)
            if h1.closed:
                break
            h1.cmd('NOOP')
        self.assertTrue(h1.closed)


@unittest.skipUnless(F.SESSION_BUILT, F.SKIP_TEXT)
class PlainLoginTest(F.WorldCase):
    def setUp(self):
        super().setUp()
        self.mails(1)

    def test_non_local_without_allow_plain(self):
        """ item 18, 3.1 + 6.11: non-local without TLS and allow_plain off: refused before PASS """
        for ip in (F.FOREIGN_IP, '::ffff:192.0.2.1', '2001:db8::1'):
            with contextlib.ExitStack() as stack:
                verify = F.patch_verify(stack)
                h = self.w.session(ip=ip)
                self.assertEqual(h.cmd('USER ' + F.USER), [F.USE_STLS], ip)
                reply = h.cmd('PASS ' + F.USER_PW) + h.tick(F.PASS_DELAY + 0.05)
                self.assertNeverTransaction(h, reply)
                verify.assert_not_called()
                h.lost()

    def test_non_local_with_allow_plain(self):
        """ 6.11: allow_plain lets a non-local address log in without TLS """
        self.w.cfg['allow_plain'] = True
        h = self.w.session(ip=F.FOREIGN_IP)
        self.assertEqual(F.user_pass(h)[-1][:3], b'+OK')

    def test_local_forms(self):
        """ item 38, 6.11 (273 S2): 127.0.0.0/8, ::1, ::ffff:127.x count as local, the others not """
        for ip, local in F.LOCAL_FORMS:
            h = self.w.session(ip=ip)
            first, capa = F.multi(h, 'CAPA')
            self.assertEqual(b'USER' in capa, local, ip)
            self.assertEqual(h.cmd('USER ' + F.USER) == [b'+OK'], local, ip)
            h.lost()


@unittest.skipUnless(F.SESSION_BUILT, F.SKIP_TEXT)
class LogSecretTest(F.WorldCase):
    def test_no_secret_in_any_log(self):
        """ item 19, 6.9: no password, no PASS line, no hash (nor its salt/digest) in any log record of a session """
        self.mails(2)
        stored = self.w.userdb.db[F.USER].mail_pw
        secrets = [F.USER_PW, WRONG, 'PASS ', stored] + stored.split('$')[2:]
        with F.LogCapture() as cap:
            h = self.w.session()
            F.user_pass(h, F.USER, WRONG)
            F.user_pass(h, F.USER, F.USER_PW)
            h.cmd('RETR 1')
            h.cmd('DELE 1')
            h.cmd('QUIT')
            h2 = self.w.session()
            F.user_pass(h2, 'MD9UNK', F.USER_PW)
            h2.lost()
        for text in cap.texts():
            self.assertEqual(F.secrets_in(text, secrets), [], text)

    def test_login_log_line_masks_host(self):
        """ 6.9: a login log line has time, masked host, call, result - never the plain address on INFO """
        self.w.cfg['allow_plain'] = True
        self.mails(1)
        with F.LogCapture() as cap:
            F.user_pass(self.w.session(ip=F.FOREIGN_IP))
        info = [t for t, r in zip(cap.texts(), cap.records) if r.levelno <= 20]
        self.assertTrue(any(F.USER in t for t in info), info)
        self.assertFalse(any(F.FOREIGN_IP in t for t in info), info)


@unittest.skipUnless(F.SESSION_BUILT, F.SKIP_TEXT)
class DbOffTest(F.WorldCase):
    def test_login_with_db_off(self):
        """ item 20, 5: greeting still +OK; login '-ERR [SYS/TEMP] mailbox not available', not a failed login """
        self.mails(1)
        self.w.db.fail_all = True
        h = self.w.session()
        self.assertEqual(h.greeting, [F.GREETING])
        for _ in range(F.LOGIN_ATTEMPTS + 1):
            self.assertEqual(F.user_pass(h), [F.NOT_AVAILABLE])
        self.assertEqual(self.w.sec.reports_of('login_fail'), [])
        self.assertNotEqual(h.state, 'TRANSACTION')

    def test_read_with_db_off(self):
        """ item 20, 5: in TRANSACTION a failed read answers -ERR [SYS/TEMP] (or ends only this session) """
        self.mails(2)
        h = self.login()
        self.w.db.fail_all = True
        with F.LogCapture():
            reply = h.cmd('RETR 1')
        self.assertTrue(h.closed or (reply and reply[0].startswith(F.SYS_TEMP)), reply)
        self.assertFalse(any(line.startswith(b'+OK') for line in reply), reply)

    def test_exception_ends_only_this_session(self):
        """ item 20, 5: an exception in the maildrop ends only this session, one ERROR log line, never the server """
        self.mails(1)
        self.mails(1, to_call=F.USER2, start=6000)
        h = self.login()
        self.w.db.fail_methods = {name for name in dir(self.w.db._real) if name.startswith('bbs_')}
        with F.LogCapture() as cap:
            h.cmd('RETR 1')
            h.cmd('RETR 1')
        errors = [r for r in cap.records if r.levelno >= 40]
        self.assertLessEqual(len(errors), 2, cap.texts())
        self.w.db.fail_methods = set()
        h2 = self.w.session()
        self.assertEqual(F.user_pass(h2, F.USER2, F.USER2_PW)[-1][:3], b'+OK')


if __name__ == '__main__':
    unittest.main()
