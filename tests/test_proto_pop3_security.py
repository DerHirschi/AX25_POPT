"""
POP3 server of the PoPT BBS (spec pop3_spec 621689c74), section 6: binding to the PoPT security system (items
26-44). FakeSecurity has the real API names (tests/pop3_spec_fakes.py); the brake per call maps pop3 to the group
'mail' like the login guard (6.13 point 4, SECURITY>BBS-55). Real-socket parts on 127.0.0.1:10095/10096.
DEV-Security parts (6.13) once with the real engine, skipped until they are built. Skipped until R57.
"""
import contextlib
import os
import shutil
import socket
import tempfile
import time
import unittest

from tests import pop3_spec_fakes as F

WRONG = 'falsches-passwort'


def _mail_group_built() -> bool:
    try:
        from core.security.lines import GROUPS
        return 'mail' in GROUPS
    except Exception:
        return False


@unittest.skipUnless(F.SESSION_BUILT, F.SKIP_TEXT)
class FirstLineTest(F.WorldCase):
    def test_check_data_once_text(self):
        """ item 27, 6.2: check_data('pop3', ip, first line, expect='text') once per session, on the first line """
        h = self.w.session()
        h.cmd('CAPA')
        h.cmd('NOOP')
        h.cmd('CAPA')
        calls = self.w.sec.calls_of('check_data')
        self.assertEqual(len(calls), 1)
        args, kwargs = calls[0][1], calls[0][2]
        self.assertEqual(args[0], 'pop3')
        self.assertEqual(args[1], F.LOCAL_IP)
        self.assertTrue(bytes(args[2]).startswith(b'CAPA'))
        self.assertLessEqual(len(args[2]), F.MAX_LINE)
        self.assertEqual(kwargs.get('expect'), 'text')

    def test_http_first_line_closes(self):
        """ item 27: an HTTP first line closes the session (protocol_probe, ban by default) """
        h = self.w.session(ip=F.FOREIGN_IP)
        h.feed(b'GET / HTTP/1.1\r\nHost: x\r\n\r\n')
        self.assertTrue(h.closed)
        self.assertEqual(len(self.w.sec.reports_of('protocol_probe')), 1)

    def test_tls_first_bytes_close(self):
        """ item 27: a TLS ClientHello on the plain port closes the session """
        h = self.w.session(ip=F.FOREIGN_IP)
        h.feed(b'\x16\x03\x01\x00\xa5\x01\x00\x00\xa1\x03\x03' + b'\x00' * 40 + b'\n')
        self.assertTrue(h.closed)

    def test_check_data_true_goes_on(self):
        """ 6.2: modes off/warn: check_data True -> the session goes on """
        self.w.sec.check_data_result = True
        h = self.w.session(ip=F.FOREIGN_IP)
        reply = h.feed(b'GET / HTTP/1.1\r\n')
        self.assertFalse(h.closed)
        self.assertTrue(reply[0].startswith(b'-ERR'))

    def test_counts_traffic(self):
        """ 6.2: sec.count('pop3', ip, rx=..., tx=...) per line / response (rule flood) """
        h = self.w.session()
        h.cmd('CAPA')
        h.cmd('NOOP')
        counts = [c for c in self.w.sec.counts if c[0] == 'pop3']
        self.assertGreaterEqual(sum(1 for c in counts if c[2] > 0), 2)
        self.assertGreaterEqual(sum(1 for c in counts if c[3] > 0), 2)
        self.assertTrue(all(c[1] == F.LOCAL_IP for c in counts))


@unittest.skipUnless(F.SESSION_BUILT, F.SKIP_TEXT)
class BanDuringSessionTest(F.WorldCase):
    def setUp(self):
        super().setUp()
        self.bids = self.mails(2)

    def test_ban_ends_session_at_next_line(self):
        """ item 28, 6.2: a ban during a session (allow/allow_tx False) ends it at the next line; nothing sent """
        h = self.login()
        h.cmd('DELE 1')
        self.w.sec.ban(F.LOCAL_IP)
        start = len(h.raw)
        h.cmd('STAT')
        self.assertTrue(h.closed)
        self.assertNotIn(b'+OK', bytes(h.raw[start:]))
        self.assertEqual(F.pn_row(self.w.db, self.bids[0])['flag'], 'IN')        # no UPDATE

    def test_ban_during_pass_delay(self):
        """ 6.2: before every send allow_tx - a ban while the PASS answer waits: nothing sent, closed """
        h = self.w.session()
        h.cmd('USER ' + F.USER)
        h.cmd('PASS ' + F.USER_PW)
        self.w.sec.ban(F.LOCAL_IP)
        start = len(h.raw)
        h.tick(F.PASS_DELAY + 0.1)
        self.assertNotIn(b'+OK', bytes(h.raw[start:]))
        self.assertTrue(h.closed)

    def test_ban_in_authorization(self):
        """ item 28: also in AUTHORIZATION """
        h = self.w.session()
        self.w.sec.ban(F.LOCAL_IP)
        h.cmd('CAPA')
        self.assertTrue(h.closed)

    def test_allow_and_allow_tx_asked(self):
        """ 6.2: allow('pop3', ip) after receive, allow_tx('pop3', ip) before send """
        h = self.w.session()
        h.cmd('CAPA')
        names = self.w.sec.names_called()
        self.assertIn('allow', names)
        self.assertIn('allow_tx', names)
        for name in ('allow', 'allow_tx'):
            for c in self.w.sec.calls_of(name):
                self.assertEqual(c[1][:2], ('pop3', F.LOCAL_IP))


@unittest.skipUnless(F.SESSION_BUILT, F.SKIP_TEXT)
class FailClosedTest(F.WorldCase):
    """ item 37, 6.12 (B-0318, 273 M3 / 275 M2): a raising stub never lets anyone into TRANSACTION """
    def setUp(self):
        super().setUp()
        self.mails(1)

    def _login_with_raising(self, name, after_greeting=True):
        with F.LogCapture():
            if not after_greeting:
                self.w.sec.raise_on.add(name)
            h = self.w.session()
            if after_greeting:
                self.w.sec.raise_on.add(name)
            reply = F.user_pass(h) if not h.closed else []
        return h, reply

    def test_check_data_raises(self):
        """ item 37: check_data raises -> connection closed (before the login) """
        h, reply = self._login_with_raising('check_data')
        self.assertTrue(h.closed)
        self.assertNeverTransaction(h, reply)

    def test_allow_raises(self):
        """ item 37: allow raises -> closed """
        h, reply = self._login_with_raising('allow')
        self.assertTrue(h.closed)
        self.assertNeverTransaction(h, reply)

    def test_allow_tx_raises(self):
        """ item 37: allow_tx raises -> closed (also for the greeting) """
        for after in (True, False):
            h, reply = self._login_with_raising('allow_tx', after_greeting=after)
            self.assertTrue(h.closed, after)
            self.assertNeverTransaction(h, reply)
            self.w.sec.raise_on.clear()
        h = self.w.session(start=False)
        self.w.sec.raise_on.add('allow_tx')
        with F.LogCapture():
            lines = h.start()
        self.assertNotIn(F.GREETING, lines)

    def test_login_wait_raises(self):
        """ item 37 / 32: login_wait raises -> the same '-ERR [AUTH] login failed', never TRANSACTION """
        h, reply = self._login_with_raising('login_wait')
        self.assertEqual(reply, [F.LOGIN_FAILED])
        self.assertNeverTransaction(h, reply)

    def test_login_wait_ip_raises(self):
        """ item 32 Gegenprobe / 37: an exception in login_wait_ip refuses the login """
        h, reply = self._login_with_raising('login_wait_ip')
        self.assertEqual(reply, [F.LOGIN_FAILED])
        self.assertNeverTransaction(h, reply)

    def test_userdb_raises(self):
        """ item 37: the UserDB raises -> same -ERR """
        self.w.userdb.fail = True
        with F.LogCapture():
            h = self.w.session()
            reply = F.user_pass(h)
        self.assertEqual(reply, [F.LOGIN_FAILED])
        self.assertNeverTransaction(h, reply)

    def test_verify_raises(self):
        """ item 37: verify_password raises -> same -ERR """
        with contextlib.ExitStack() as stack, F.LogCapture():
            F.patch_verify(stack, side_effect=RuntimeError('hash down'))
            h = self.w.session()
            reply = F.user_pass(h)
        self.assertEqual(reply, [F.LOGIN_FAILED])
        self.assertNeverTransaction(h, reply)

    def test_report_raises_no_transaction_leak(self):
        """ 6.12: even a raising report on the failure path never ends in TRANSACTION """
        with F.LogCapture():
            h = self.w.session()
            self.w.sec.raise_on.add('report')
            reply = F.user_pass(h, F.USER, WRONG)
        self.assertNeverTransaction(h, reply)

    def test_errors_logged_throttled(self):
        """ 6.12: each such error is logged, throttled (not one line per attempt) """
        with F.LogCapture() as cap:
            for _ in range(5):
                self.w.sec.raise_on.add('login_wait')
                h = self.w.session()
                F.user_pass(h)
                h.lost()
        errors = [r for r in cap.records if r.levelno >= 40]
        self.assertGreaterEqual(len(errors), 1)
        self.assertLessEqual(len(errors), 2, cap.texts())


@unittest.skipUnless(F.SESSION_BUILT, F.SKIP_TEXT)
class SharedBrakeTest(F.WorldCase):
    """ item 35 adapted to spec 621689c74 (SECURITY>BBS-55): the server reports ONLY under 'pop3'; the login guard
        (FakeSecurity like the real one) maps pop3 -> 'mail', so login_wait('mail', call) rises """
    def setUp(self):
        super().setUp()
        self.mails(1)
        self.w.sec.logins.free = 2          # the real guard: a wait after the 2nd failure (30 s)
        self.w.sec.ip_logins.free = 2

    def _fail(self, n, ip=F.LOCAL_IP, call=F.USER):
        done = 0
        while done < n:
            h = self.w.session(ip=ip)
            for _ in range(min(F.LOGIN_ATTEMPTS, n - done)):
                F.user_pass(h, call, WRONG)
                done += 1
            h.lost()

    def test_pop3_failures_raise_mail_wait(self):
        """ item 35: failures at pop3 raise login_wait('mail', call) - with ONE report per failure, none for 'mail' """
        self._fail(2)
        self.assertEqual(len(self.w.sec.reports_of('login_fail', 'pop3')), 2)
        self.assertEqual(self.w.sec.reports_of(service='mail'), [])
        self.assertGreater(self.w.sec.login_wait('mail', F.USER), 0)

    def test_same_call_waits_at_next_server(self):
        """ item 35: the same call waits at the next mail server (second fake service 'nntp' asks the group) """
        self._fail(2)
        self.assertGreater(self.w.sec.login_wait('nntp', F.USER), 0)     # FakeSecurity maps nntp -> mail too

    def test_pop3_asks_group_wait(self):
        """ 6.3: the server asks login_wait('mail', call) - a wait raised by NNTP failures blocks POP3 """
        for _ in range(4):
            self.w.sec.report('nntp', F.FOREIGN_IP2, 'login_fail', call=F.USER, attempt=1, reason='password')
        h = self.w.session()
        reply = F.user_pass(h)
        self.assertEqual(reply, [F.LOGIN_FAILED])
        self.assertNeverTransaction(h, reply)
        self.assertIn('mail', [c[1][0] for c in self.w.sec.calls_of('login_wait')])

    def test_brake_per_call_holds_for_protected_address(self):
        """ 6.3 / 6.11 (275 S1): the brake per call holds for addresses of the protection list (local TLS proxy) """
        self.w.sec.protect.add(F.LOCAL_IP)
        self._fail(2)
        h = self.w.session()
        self.assertEqual(F.user_pass(h), [F.LOGIN_FAILED])

    def test_per_address_wait_per_service(self):
        """ item 35: per address the waits stay per service: nntp failures of an IP do not slow pop3 """
        self.w.cfg['allow_plain'] = True
        for i in range(6):
            self.w.sec.report('nntp', F.FOREIGN_IP, 'login_fail', call=f'MD{i}AAA', attempt=1, reason='password')
        h = self.w.session(ip=F.FOREIGN_IP)
        self.assertEqual(F.user_pass(h)[-1][:3], b'+OK')
        self.assertIn('pop3', [c[1][0] for c in self.w.sec.calls_of('login_wait_ip')])
        self.assertNotIn('mail', [c[1][0] for c in self.w.sec.calls_of('login_wait_ip')])

    def test_throttle_per_address_many_calls(self):
        """ item 29, 6.3: many calls from one IP -> login_wait_ip rises; also a good password then waits """
        self.w.cfg['allow_plain'] = True
        for i in range(3):
            h = self.w.session(ip=F.FOREIGN_IP)
            F.user_pass(h, f'MD{i}UNK', WRONG)
            h.lost()
        self.assertGreater(self.w.sec.login_wait_ip('pop3', F.FOREIGN_IP), 0)
        h = self.w.session(ip=F.FOREIGN_IP)
        self.assertEqual(F.user_pass(h, F.USER2, F.USER2_PW), [F.LOGIN_FAILED])

    def test_protection_list_never_waits(self):
        """ item 29: the protection list never waits (per address) """
        self.w.sec.protect.add(F.LOCAL_IP)
        for i in range(4):
            h = self.w.session()
            F.user_pass(h, f'MD{i}UNK', WRONG)
            h.lost()
        h = self.w.session()
        self.assertEqual(F.user_pass(h, F.USER2, F.USER2_PW)[-1][:3], b'+OK')

    def test_login_ok_resets(self):
        """ 6.3: login_ok reported with the call """
        h = self.w.session()
        F.user_pass(h)
        self.assertEqual([r['call'] for r in self.w.sec.reports_of('login_ok', 'pop3')], [F.USER])


@unittest.skipUnless(F.SESSION_BUILT, F.SKIP_TEXT)
class OwnFailLockTest(F.WorldCase):
    """ item 32, 6.12: without a running security system the own FailLock (5 in 10 min per IP and per call) """
    world_kw = {'sec_active': False}

    def setUp(self):
        super().setUp()
        self.mails(1)
        # the brake of the (switched off) fake must not be what refuses here
        self.w.sec.logins.free = 1000
        self.w.sec.ip_logins.free = 1000

    def _fails(self, n, ip=F.LOCAL_IP, call=F.USER):
        done = 0
        while done < n:
            h = self.w.session(ip=ip)
            for _ in range(min(F.LOGIN_ATTEMPTS, n - done)):
                F.user_pass(h, call, WRONG)
                done += 1
            h.lost()

    def test_ip_locked_after_five(self):
        """ item 32: 5 failures of one IP lock that IP - a good login (other call) is refused """
        for i in range(5):
            h = self.w.session()
            F.user_pass(h, f'MD{i}UNK', WRONG)
            h.lost()
        h = self.w.session()
        self.assertEqual(F.user_pass(h, F.USER2, F.USER2_PW), [F.LOGIN_FAILED])

    def test_call_locked_over_many_addresses(self):
        """ item 32 (275 S3): 5 failures of one call from 5 addresses lock the call """
        self.w.cfg['allow_plain'] = True
        for i in range(5):
            self._fails(1, ip=f'192.0.2.{10 + i}')
        h = self.w.session(ip='192.0.2.99')
        self.assertEqual(F.user_pass(h), [F.LOGIN_FAILED])

    def test_lock_ends_after_10_min(self):
        """ 6.12: the own lock lasts 10 min """
        self._fails(5)
        self.w.advance(10 * 60 + 5)
        h = self.w.session()
        self.assertEqual(F.user_pass(h)[-1][:3], b'+OK')

    def test_without_security_object(self):
        """ 6.12: get_security() missing - the FailLock locks too """
        self.w.with_security = False
        self.w._ctx = None
        self._fails(5)
        h = self.w.session()
        self.assertEqual(F.user_pass(h), [F.LOGIN_FAILED])


@unittest.skipUnless(F.SESSION_BUILT, F.SKIP_TEXT)
class OwnFailLockActiveTest(F.WorldCase):
    """ item 32: with an active security system the own lock only counts, it never locks (no double bans) """
    def setUp(self):
        super().setUp()
        self.mails(1)
        self.w.sec.logins.free = 1000
        self.w.sec.ip_logins.free = 1000

    def test_never_locks(self):
        for i in range(2):
            h = self.w.session()
            for _ in range(3):
                F.user_pass(h, F.USER, WRONG)
            h.lost()
        h = self.w.session()
        self.assertEqual(F.user_pass(h)[-1][:3], b'+OK')


@unittest.skipUnless(F.SESSION_BUILT, F.SKIP_TEXT)
class SetupHintTest(F.WorldCase):
    def checks(self):
        return [(x.get('check'), x.get('obj'), x.get('severity')) for x in F.setup_hints(self.w)]

    def test_register_check_name(self):
        """ 6.6: sec.register_check('mail_servers', fnc) """
        F.setup_hints(self.w)
        self.assertIn('mail_servers', self.w.sec.checks)

    def test_hint_texts_are_dicts_of_setup_check(self):
        """ 6.6: fnc returns setup_check.hint(...) dicts (check, obj, text, text_key sec_hint_mail_*) """
        self.w.cfg.update(bind='0.0.0.0', allow_plain=True)
        for hint in F.setup_hints(self.w):
            for key in ('check', 'obj', 'text', 'text_key', 'severity'):
                self.assertIn(key, hint)
            if hint['check'].startswith('mail_'):
                self.assertTrue(hint['text_key'].startswith('sec_hint_mail_'), hint)

    def test_default_no_hint(self):
        """ item 30: 127.0.0.1, no plain, rule on -> no mail_* hint """
        self.assertEqual([c for c in self.checks() if c[0] in F.HINT_CHECKS], [])

    def test_mail_plain(self):
        """ item 30, 6.6: outside localhost with allow_plain and without TLS -> mail_plain warn; goes away """
        self.w.cfg.update(bind='192.0.2.1', allow_plain=True)
        self.assertIn(('mail_plain', 'pop3', 'warn'), self.checks())
        self.w.cfg.update(allow_plain=False)
        self.w._ctx = None
        self.assertNotIn('mail_plain', [c[0] for c in self.checks()])

    def test_mail_open(self):
        """ item 30, 6.6: on all addresses without whitelist -> mail_open; with whitelist gone """
        for bind in ('0.0.0.0', '::'):
            self.w.cfg.update(bind=bind)
            self.w._ctx = None
            self.assertIn(('mail_open', 'pop3', 'warn'), self.checks(), bind)
        F.set_whitelist(self.w, 'pop3', ['192.0.2.5'])
        self.w._ctx = None
        self.assertNotIn('mail_open', [c[0] for c in self.checks()])

    def test_mail_no_rule(self):
        """ item 30, 6.6: rule login_fail for pop3 off -> mail_no_rule """
        F.set_rule_off(self.w, 'login_fail', 'pop3')
        self.assertIn(('mail_no_rule', 'pop3', 'warn'), self.checks())


@unittest.skipUnless(F.FACADE_BUILT, F.SKIP_TEXT)
class AuditTest(F.WorldCase):
    """ items 31 / 44, 6.8: audit of setup actions with 'by', never a value; also with the security system off """
    def _audits(self, action):
        return [a for a in self.w.sec.audits if a['action'] == action]

    def _check_no_values(self, secrets):
        flat = repr(self.w.sec.audits)
        for s in secrets:
            self.assertNotIn(s, flat)

    def test_mail_pw_set_clear(self):
        """ item 44: mail_pw_set / mail_pw_clear with user and by, never the password or hash """
        F.facade_call(self.w, 'bbs.mailsrv_set_pw', call=F.USER2, password='neues-pw-123')
        F.facade_call(self.w, 'bbs.mailsrv_set_pw', call=F.USER2, password='')
        set_ = self._audits('mail_pw_set')
        clear = self._audits('mail_pw_clear')
        self.assertEqual(len(set_), 1)
        self.assertEqual(len(clear), 1)
        for a in set_ + clear:
            self.assertEqual(a['service'], 'pop3')
            self.assertEqual(a.get('user'), F.USER2)
            self.assertTrue(a.get('by'))
        self._check_no_values(['neues-pw-123', self.w.userdb.db[F.USER2].mail_pw or 'pbkdf2'])

    def test_mail_access(self):
        """ item 44: mail_access_set / mail_access_clear """
        F.facade_call(self.w, 'bbs.mailsrv_set_access', call=F.USER2, on=False)
        F.facade_call(self.w, 'bbs.mailsrv_set_access', call=F.USER2, on=True)
        self.assertEqual(len(self._audits('mail_access_clear')), 1)
        self.assertEqual(len(self._audits('mail_access_set')), 1)
        self.assertEqual(self._audits('mail_access_set')[0].get('user'), F.USER2)

    def test_allow_plain_and_cfg_set(self):
        """ item 44 / 31: allow_plain on/off has its own entry; cfg_set with key names only """
        old = (getattr(self.w, 'cfg', None) or F.pop3_cfg()).get('port')
        new_port = F.free_port()
        while new_port == old:          # free_port may give the configured port: then nothing changes (flake)
            new_port = F.free_port()
        F.facade_call(self.w, 'bbs.mailsrv_apply', changes={'allow_plain': True, 'port': new_port})
        F.facade_call(self.w, 'bbs.mailsrv_apply', changes={'allow_plain': False})
        plain = self._audits('allow_plain')
        self.assertEqual([a.get('on') for a in plain], [True, False])
        cfg = self._audits('cfg_set')
        self.assertTrue(cfg)
        self.assertIn('port', str(cfg[0].get('keys')))
        self.assertNotIn(str(new_port), repr(cfg))

    def test_audit_with_security_off(self):
        """ item 31: written also with the security system off """
        self.w.sec.active = False
        F.facade_call(self.w, 'bbs.mailsrv_set_pw', call=F.USER2, password='neues-pw-123')
        self.assertEqual(len(self._audits('mail_pw_set')), 1)

    def test_password_rules(self):
        """ 6.9: min 8, max 64 chars """
        for bad in ('kurz', 'x' * 65):
            res = F.facade_call(self.w, 'bbs.mailsrv_set_pw', call=F.USER2, password=bad)
            self.assertFalse(res.get('ok', res) is True, bad)
        self.assertEqual(self._audits('mail_pw_set'), [])


@unittest.skipUnless(F.FACADE_BUILT, F.SKIP_TEXT)
class MailPwCommandTest(F.WorldCase):
    """ item 40, 6.9 (N160 a, 273 M2): MAILPW never on radio / AXIP / NET/ROM / Telnet without TLS """
    NEW = 'neues-mail-pw-9'

    def test_refused_on_unprotected_ways(self):
        for kind in ('radio', 'axip', 'netrom', 'telnet'):
            before = self.w.userdb.db[F.USER].mail_pw
            with F.LogCapture() as cap:
                text = F.run_mailpw(self.w, kind, [self.NEW, self.NEW])
            self.assertTrue(F.MAILPW_HINT_DE in text or F.MAILPW_HINT_KEY in text, (kind, text))
            self.assertEqual(self.w.userdb.db[F.USER].mail_pw, before, kind)
            for t in cap.texts():
                self.assertNotIn(self.NEW, t)

    def test_accepted_at_console(self):
        """ item 40: accepted at the local console after a password login; two equal inputs """
        before = self.w.userdb.db[F.USER].mail_pw
        with F.LogCapture() as cap:
            F.run_mailpw(self.w, 'console', [self.NEW, self.NEW])
        self.assertNotEqual(self.w.userdb.db[F.USER].mail_pw, before)
        self.assertNotIn(self.NEW, self.w.userdb.db[F.USER].mail_pw)
        for t in cap.texts():
            self.assertNotIn(self.NEW, t)

    def test_needs_two_equal_inputs(self):
        before = self.w.userdb.db[F.USER].mail_pw
        F.run_mailpw(self.w, 'console', [self.NEW, self.NEW + 'x'])
        self.assertEqual(self.w.userdb.db[F.USER].mail_pw, before)

    def test_needs_password_login(self):
        """ 6.9: only after a successful login with password in the same session """
        before = self.w.userdb.db[F.USER].mail_pw
        F.run_mailpw(self.w, 'console', [self.NEW, self.NEW], logged_in_with_password=False)
        self.assertEqual(self.w.userdb.db[F.USER].mail_pw, before)


@unittest.skipUnless(F.SERVER_BUILT, F.SKIP_TEXT)
class LocalOnlyTest(unittest.TestCase):
    """ item 41, 6.15 (273 M1): allow_plain, bind, tls_*, on, port are local fields """
    PATH = 'bbs_mail_servers.pop3.allow_plain'

    def test_remote_write_refused(self):
        from cfg import schema
        for field in ('allow_plain', 'bind', 'tls_cert', 'tls_key', 'on', 'port'):
            self.assertTrue(schema.remote_write_refused('bbs_mail_servers.pop3.' + field), field)

    def test_import_without_local_keeps_value(self):
        """ item 41: an import without --local keeps the local values """
        import cli  # noqa: F401
        from cfg import cfg_transfer as T
        from cfg.popt_config import Main_CFG
        section = [name for name, keys in T.SECTIONS.items() if 'bbs_mail_servers' in keys]
        self.assertEqual(len(section), 1, 'bbs_mail_servers in one cfg_transfer section')
        section = section[0]
        here = os.getcwd()
        tmp = tempfile.mkdtemp(prefix='popt_pop3_cfg_')
        try:
            os.chdir(tmp)
            os.makedirs(os.path.join('data', 'userdata'))
            src = Main_CFG()
            src._config['bbs_mail_servers']['pop3'].update(allow_plain=True, bind='0.0.0.0', on=True)
            doc = T.loads_export(T.dumps_export(T.build_export(src, sections=[section])))
            dst = Main_CFG()
            T.apply_import(dst, doc, modes={section: T.MODE_MERGE}, sections=[section], backup=False)
            pop3 = dst._config['bbs_mail_servers']['pop3']
            self.assertIs(pop3['allow_plain'], False)
            self.assertEqual(pop3['bind'], '127.0.0.1')
            self.assertIs(pop3['on'], False)
        finally:
            os.chdir(here)
            shutil.rmtree(tmp, ignore_errors=True)

    def test_defaults(self):
        """ section 9 / I2: off by default, 127.0.0.1, port 0, dele_mode trash """
        from cfg import default_config
        found = [getattr(default_config, n)() for n in dir(default_config)
                 if 'mail_serv' in n.lower() and callable(getattr(default_config, n))]
        self.assertTrue(found, 'a getNew_* for bbs_mail_servers in cfg/default_config.py')
        pop3 = found[0]['pop3'] if 'pop3' in found[0] else found[0]
        self.assertEqual((pop3['on'], pop3['bind'], pop3['port'], pop3['allow_plain'], pop3['dele_mode']),
                         (False, '127.0.0.1', 0, False, 'trash'))


def _connect(port, timeout=3.0):
    sock = socket.create_connection((F.LOCAL_IP, port), timeout=timeout)
    sock.settimeout(timeout)
    return sock


def _read_some(sock, timeout=3.0) -> bytes:
    sock.settimeout(timeout)
    data = b''
    end = time.time() + timeout
    while time.time() < end:
        try:
            chunk = sock.recv(4096)
        except socket.timeout:
            break
        if not chunk:
            break
        data += chunk
        if data.endswith(F.CRLF):
            break
    return data


@unittest.skipUnless(F.SERVER_BUILT, F.SKIP_TEXT)
class ListenerSecurityTest(F.WorldCase):
    """ items 26 / 27 with a real listener on 127.0.0.1 (own free port) """
    world_kw = {'real_time': True}

    def setUp(self):
        super().setUp()
        self.srv, self.port = F.start_server_free(self.w)       # own free port (TESTWACHE-70)
        self.addCleanup(self._stop)

    def _stop(self):
        with contextlib.suppress(Exception):
            F.server_stop(self.srv)

    def test_register_unregister(self):
        """ item 26, 6.1: register_service('pop3', 'tcp', -1, (bind, port)) at start, unregister at stop """
        self.assertEqual(self.w.sec.services.get(('pop3', -1)),
                         {'proto': 'tcp', 'local': (F.LOCAL_IP, self.port)})
        F.server_stop(self.srv)
        self.assertNotIn(('pop3', -1), self.w.sec.services)
        self.assertEqual(self.w.sec.service_log[-1][:3], ('unregister', 'pop3', -1))

    def test_port_change_reregisters(self):
        """ item 26 / 49: port change -> unregister, register with the new address """
        new = F.free_port()
        F.server_apply(self.srv, port=new)
        self.assertEqual(self.w.sec.services.get(('pop3', -1))['local'], (F.LOCAL_IP, new))
        kinds = [e[0] for e in self.w.sec.service_log]
        self.assertEqual(kinds[-2:], ['unregister', 'register'])

    def test_accept_false_closes_before_greeting(self):
        """ item 27, 6.2: accept False -> closed before the greeting """
        self.w.sec.ban(F.LOCAL_IP)
        sock = _connect(self.port)
        try:
            self.assertEqual(_read_some(sock, 2.0), b'')
        finally:
            sock.close()
        self.assertIn('accept', self.w.sec.names_called())

    def test_accept_raises_closes(self):
        """ item 37: accept raises -> connection closed, listener lives on """
        self.w.sec.raise_on.add('accept')
        with F.LogCapture():
            sock = _connect(self.port)
            try:
                self.assertNotIn(F.GREETING, _read_some(sock, 2.0))
            finally:
                sock.close()
            self.w.sec.raise_on.clear()
            sock = _connect(self.port)
            try:
                self.assertTrue(_read_some(sock).startswith(F.GREETING))
            finally:
                sock.close()

    def test_accept_args(self):
        """ 6.2: accept('pop3', ip) with port_id -1 """
        sock = _connect(self.port)
        try:
            self.assertTrue(_read_some(sock).startswith(F.GREETING))
        finally:
            sock.close()
        call = self.w.sec.calls_of('accept')[0]
        self.assertEqual(call[1][:2], ('pop3', F.LOCAL_IP))
        self.assertEqual(call[2].get('port_id', -1), -1)


@unittest.skipUnless(_mail_group_built(), 'DEV-Security part of 6.13 not built yet (group mail)')
class RealEngineTest(unittest.TestCase):
    """ items 26 / 35 / 6.13 with the REAL engine (like test_telnet_security_matrix) - DEV-Security's part """
    def setUp(self):
        from core.security.config import getNew_security_cfg
        from core.security.engine import SecurityEngine
        self.dir = tempfile.mkdtemp(prefix='popt_pop3_sec_')
        self.addCleanup(shutil.rmtree, self.dir, True)
        cfg = getNew_security_cfg()
        cfg['protect_private'] = False
        self.cfg = cfg
        self.eng = SecurityEngine(cfg, self.dir + '/sec')
        self.eng.protect.replace([])

    def test_known_services(self):
        """ 6.13 point 1: pop3, nntp, smtp in KNOWN_SERVICES """
        from core.security.rules import KNOWN_SERVICES
        for svc in F.MAIL_SERVICES:
            self.assertIn(svc, KNOWN_SERVICES)

    def test_line_group_mail(self):
        """ item 26, 6.13 point 2: the registered pop3 line is in group 'mail' """
        from core.security.lines import line_rows
        snap = {'status': {'running': True, 'enabled': True},
                'services': [{'service': 'pop3', 'port_id': -1, 'proto': 'tcp', 'local': '127.0.0.1:10094'}]}
        rows = [r for r in line_rows(snap, self.cfg) if r['service'] == 'pop3']
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['group'], 'mail')

    def test_login_fail_rule_default(self):
        """ 6.13 point 3 / 6.3: login_fail per_service ban 3 / 3600 s for pop3, nntp, smtp """
        from core.security.rules import RULE_DEFS
        per = RULE_DEFS['login_fail']['per_service']
        for svc in F.MAIL_SERVICES:
            self.assertEqual((per[svc]['count'], per[svc]['window'], per[svc]['mode']), (3, 3600, 'ban'), svc)

    def test_guard_maps_to_mail(self):
        """ 6.13 point 4 (SECURITY>BBS-55): report('pop3', ..., call) alone raises login_wait('mail', call) and the
            wait of nntp/smtp for that call; per address pop3 only """
        from core.security.login_guard import FREE
        for _ in range(FREE + 1):
            self.eng.report('pop3', F.FOREIGN_IP, 'login_fail', call=F.USER, attempt=1, reason='password')
        self.assertGreater(self.eng.login_wait('mail', F.USER), 0)
        self.assertGreater(self.eng.login_wait('nntp', F.USER), 0)
        self.assertGreater(self.eng.login_wait('smtp', F.USER), 0)
        self.assertEqual(self.eng.login_wait('telnet', F.USER), 0)


if __name__ == '__main__':
    unittest.main()
