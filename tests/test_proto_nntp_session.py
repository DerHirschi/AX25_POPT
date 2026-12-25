"""
NNTP server (spec doc/protokolle/bbs_nntp.md, section 11, items 1-18): independent tests of DEV-Testwache on the
harness tests/nntp_spec_fakes.py - NntpConn without a socket, fake clock, FakeSecurity, the real BBS DB in memory.
Skipped until bbs.mail_server.nntp_session / nntp_conn / newsfeed exist (KOORDINATION>TESTWACHE-77).
"""
import contextlib
import time
import unittest

from tests import nntp_spec_fakes as F
from tests.nntp_spec_fakes import CODES, code

skip = unittest.skipUnless(F.SESSION_BUILT, F.SKIP_TEXT)
AMSAT = F.group_name('AMSAT')


@skip
class GreetingCapabilitiesTest(F.WorldCase):
    """ items 1, 2 (3.1) """

    def capa(self, h):
        first, body = h.block('CAPABILITIES')
        self.assertEqual(code(first), CODES['capa'], first)
        return F.capa_words(body)

    def test_greeting_201(self):
        h = self.w.session()
        self.assertEqual(code(h.greeting[0]), F.GREETING, h.greeting)
        self.assertIn(b'posting not permitted', h.greeting[0].lower())

    def test_capabilities_local_plain(self):
        words = self.capa(self.w.session())
        for word in ('VERSION', 'READER', 'OVER', 'HDR', 'AUTHINFO USER', 'LIST ACTIVE', 'LIST NEWSGROUPS',
                     'LIST OVERVIEW.FMT', 'IMPLEMENTATION'):
            self.assertIn(word, words)
        self.assertNotIn('STARTTLS', words)             # no TLS configured
        self.assertNotIn('POST', words)
        self.assertNotIn('MODE-READER', words)

    def test_no_version_number_in_implementation(self):
        h = self.w.session()
        _first, body = h.block('CAPABILITIES')
        impl = [line for line in body if line.upper().startswith(b'IMPLEMENTATION')]
        self.assertEqual(impl, [b'IMPLEMENTATION PoPT'])

    def test_no_authinfo_when_plain_not_allowed(self):
        words = self.capa(self.w.session(ip=F.FOREIGN_IP))
        self.assertNotIn('AUTHINFO USER', words)
        self.assertNotIn('AUTHINFO', words)

    def test_after_login_no_authinfo(self):
        h = self.login()
        words = self.capa(h)
        self.assertNotIn('AUTHINFO', words)
        self.assertNotIn('STARTTLS', words)
        self.assertIn('READER', words)

    def test_mode_reader_201(self):
        h = self.w.session()
        self.assertEqual(code(h.cmd('MODE READER')[0]), F.GREETING)

    def test_before_login_only_the_list_of_3_1(self):
        h = self.w.session()
        self.assertEqual(code(h.cmd('DATE')[0]), CODES['date'])
        first, _body = h.block('HELP')
        self.assertEqual(code(first), CODES['help'])
        for line in F.AFTER_LOGIN_ONLY:
            with self.subTest(line=line):
                reply = h.cmd(line)
                self.assertEqual(code(reply[0]), CODES['auth_required'], reply)
                if h.closed:                    # errors count (4): a fresh session for the next ones
                    h = self.w.session()
        self.assertEqual(self.w.sec.reports_of('login_fail'), [])

    def test_quit_205(self):
        h = self.w.session()
        self.assertEqual(code(h.cmd('QUIT')[0]), CODES['quit'])
        self.assertTrue(h.closed)


@skip
class CapabilitiesTlsTest(F._TlsCase):
    """ item 1 with TLS configured; item 16 (4) """

    def test_starttls_then_authinfo(self):
        h = self.w.session(ip=F.FOREIGN_IP)
        _first, body = h.block('CAPABILITIES')
        words = F.capa_words(body)
        self.assertIn('STARTTLS', words)
        self.assertNotIn('AUTHINFO USER', words)       # plain from a foreign address is not allowed
        self.assertEqual(code(h.cmd('STARTTLS')[0]), CODES['tls_go'])
        h.tls_done()
        _first, body = h.block('CAPABILITIES')
        words = F.capa_words(body)
        self.assertNotIn('STARTTLS', words)
        self.assertIn('AUTHINFO USER', words)
        reply = F.login(h)
        self.assertEqual(code(reply[-1]), CODES['pass_ok'], reply)

    def test_pipelined_input_after_starttls_dropped(self):
        h = self.w.session(ip=F.FOREIGN_IP)
        reply = h.feed(b'STARTTLS\r\nAUTHINFO USER ' + F.USER.encode() + b'\r\nAUTHINFO PASS ' +
                       F.USER_PW.encode() + b'\r\n')
        self.assertEqual([code(x) for x in reply], [CODES['tls_go']], reply)
        h.tls_done()
        reply = h.tick(F.PASS_DELAY + 0.5)
        self.assertEqual(reply, [], 'input buffered before the handshake was taken (command injection)')
        self.assertEqual(h.state, 'NOT AUTHENTICATED')
        self.assertEqual(self.w.sec.reports_of('login_ok'), [])

    def test_second_starttls_502(self):
        h = self.w.session(ip=F.FOREIGN_IP)
        h.cmd('STARTTLS')
        h.tls_done()
        self.assertEqual(code(h.cmd('STARTTLS')[0]), CODES['unavailable'])

    def test_no_starttls_after_login(self):
        h = self.login()
        self.assertIn(code(h.cmd('STARTTLS')[0]), (CODES['unavailable'],))


@skip
class AuthinfoTest(F.WorldCase):
    """ items 3, 4 (3.2) """

    def test_success(self):
        h = self.w.session()
        self.assertEqual(code(h.cmd('AUTHINFO USER ' + F.USER)[0]), CODES['user_ok'])
        self.assertEqual(h.cmd('AUTHINFO PASS ' + F.USER_PW), [], 'answer before the 1 s delay')
        reply = h.tick(F.PASS_DELAY + 0.05)
        self.assertEqual(code(reply[0]), CODES['pass_ok'], reply)
        self.assertEqual(h.state, 'AUTHENTICATED')
        ok = self.w.sec.reports_of('login_ok', service='nntp')
        self.assertEqual(len(ok), 1)
        self.assertEqual(self.w.sec.reports_of(service='mail'), [])

    def _refused(self, call, password, prepare=None):
        if prepare:
            prepare()
        h = self.w.session()
        h.cmd('AUTHINFO USER ' + call)
        early = h.cmd('AUTHINFO PASS ' + password)
        mid = h.tick(F.PASS_DELAY - 0.1)
        reply = h.tick(0.2)
        return early + mid, reply

    def test_every_refusal_same_text_same_time(self):
        cases = {
            'wrong password': (F.USER, 'falsch-beispiel', None),
            'unknown call': ('MD7NIX', F.USER_PW, None),
            'mail_access off': (F.USER2, F.USER2_PW, lambda: setattr(self.w.userdb.db[F.USER2], 'mail_access',
                                                                     False)),
            'no mail_pw': ('MD3NPW', 'egal-beispiel', lambda: self.w.userdb.add('MD3NPW', None)),
        }
        for name, (call, password, prepare) in cases.items():
            with self.subTest(name):
                early, reply = self._refused(call, password, prepare)
                self.assertEqual(early, [], 'a refusal came before the 1 s delay')
                self.assertEqual(reply[:1], [F.AUTH_FAILED_LINE], reply)

    def test_user_always_381(self):
        for call in (F.USER, 'MD7NIX', 'NOT-A-CALL-77'):
            with self.subTest(call=call):
                h = self.w.session()
                self.assertEqual(code(h.cmd('AUTHINFO USER ' + call)[0]), CODES['user_ok'])

    def test_pass_before_user_482(self):
        h = self.w.session()
        self.assertEqual(code(h.cmd('AUTHINFO PASS ' + F.USER_PW)[0]), CODES['out_of_sequence'])

    def test_plain_foreign_483_before_user(self):
        h = self.w.session(ip=F.FOREIGN_IP)
        self.assertEqual(code(h.cmd('AUTHINFO USER ' + F.USER)[0]), CODES['encryption_required'])
        self.assertEqual(self.w.sec.reports_of('login_fail'), [])

    def test_plain_foreign_allowed(self):
        self.w.cfg['allow_plain'] = True
        h = self.w.session(ip=F.FOREIGN_IP)
        reply = F.login(h)
        self.assertEqual(code(reply[-1]), CODES['pass_ok'], reply)

    def test_second_login_502(self):
        h = self.login()
        self.assertEqual(code(h.cmd('AUTHINFO USER ' + F.USER)[0]), CODES['unavailable'])

    def test_three_failures_end(self):
        h = self.w.session()
        for _ in range(F.LOGIN_ATTEMPTS):
            self.assertFalse(h.closed)
            F.login(h, password='falsch-beispiel')
        self.assertTrue(h.closed)
        self.assertEqual(len(self.w.sec.reports_of('login_fail', service='nntp')), F.LOGIN_ATTEMPTS)

    def test_wait_per_call_shared_mail(self):
        self.w.sec.fixed_wait[('mail', F.USER)] = 30.0
        h = self.w.session()
        with contextlib.ExitStack() as stack:
            verify = F.P.patch_verify(stack)
            reply = F.login(h)                          # the right password during the wait
            self.assertEqual(verify.call_count, 0, 'password checked during a wait')
        self.assertEqual(reply[:1], [F.AUTH_FAILED_LINE], reply)
        waits = self.w.sec.calls_of('login_wait')
        self.assertTrue(waits and all(c[1][0] in ('nntp', 'mail') for c in waits), waits)

    def test_wait_per_address_nntp(self):
        self.w.sec.fixed_wait_ip[('nntp', F.LOCAL_IP)] = 30.0
        h = self.w.session()
        reply = F.login(h)
        self.assertEqual(reply[:1], [F.AUTH_FAILED_LINE], reply)
        self.assertTrue(any(c[1][0] == 'nntp' for c in self.w.sec.calls_of('login_wait_ip')))

    def test_pop3_failures_count_for_nntp(self):
        # one counter per call over 'mail': failures reported by POP3 make NNTP wait too
        for _ in range(30):
            if self.w.sec.login_wait('nntp', F.USER) > 0.0:
                break
            self.w.sec.report('pop3', F.FOREIGN_IP2, 'login_fail', call=F.USER, reason='password')
        self.assertGreater(self.w.sec.login_wait('nntp', F.USER), 0.0)
        h = self.w.session()
        self.assertEqual(F.login(h)[:1], [F.AUTH_FAILED_LINE])


@skip
class SessionsPerCallTest(F.WorldCase):
    """ item 12c (3.2, 280 S5) """

    def test_fourth_login_of_one_call(self):
        ips = ['127.0.0.1', '127.0.0.2', '127.0.0.3', '127.0.0.4']
        hs = [self.login(ip=ip) for ip in ips[:3]]
        h4 = self.w.session(ip=ips[3])
        reply = F.login(h4)
        self.assertEqual(code(reply[-1]), CODES['too_many'], reply)
        self.assertTrue(h4.closed)
        self.assertTrue(all(not h.closed and h.state == 'AUTHENTICATED' for h in hs))
        self.assertEqual([r for r in self.w.sec.reports_of('login_fail') if r.get('call') == F.USER], [])

    def test_another_call_not_held_back(self):
        for ip in ('127.0.0.1', '127.0.0.2', '127.0.0.3'):
            self.login(ip=ip)
        self.login(ip='127.0.0.4', call=F.USER2, password=F.USER2_PW)


@skip
class ScannerReportsTest(F.WorldCase):
    """ item 5 (3.2 point 6, BBS-138) """

    def test_bad_user(self):
        h = self.w.session()
        h.cmd('AUTHINFO USER NOT-A-CALL-77')
        h.cmd('QUIT')
        self.assertEqual(self.scanner_reports(), [('decode_error', 'bad_user')])

    def test_no_pass_after_user_quit(self):
        h = self.w.session()
        h.cmd('AUTHINFO USER ' + F.USER)
        h.cmd('QUIT')
        self.assertEqual(self.scanner_reports(), [('decode_error', 'no_pass')])

    def test_no_pass_after_wrong_pass(self):
        h = self.w.session()
        F.login(h, password='falsch-beispiel')
        h.lost()
        self.assertEqual(self.scanner_reports(), [('decode_error', 'no_pass')])
        self.assertEqual(len(self.w.sec.reports_of('login_fail')), 1)       # beside it

    def test_no_login_without_user(self):
        h = self.w.session()
        h.cmd('CAPABILITIES')
        h.lost()
        self.assertEqual(self.scanner_reports(), [('tcp_connect', 'no_login')])

    def test_timeout_without_user(self):
        h = self.w.session()
        h.tick(self.w.cfg['idle_auth'] + 2)
        self.assertTrue(h.closed)
        self.assertEqual(self.scanner_reports(), [('tcp_connect', 'no_login')])

    def test_one_per_connection(self):
        h = self.w.session()
        h.cmd('AUTHINFO USER NOT-A-CALL-77')
        h.cmd('AUTHINFO USER ' + F.USER)
        F.login(h, password='falsch-beispiel')
        h.cmd('AUTHINFO USER NOT-A-CALL-78')
        h.lost()
        self.assertEqual(len(self.scanner_reports()), 1, self.scanner_reports())

    def test_none_after_login(self):
        h = self.login()
        h.cmd('QUIT')
        self.assertEqual(self.scanner_reports(), [])

    def test_none_on_ban(self):
        h = self.w.session()
        h.cmd('AUTHINFO USER ' + F.USER)
        self.w.sec.ban(F.LOCAL_IP)
        h.cmd('CAPABILITIES')
        h.tick(1)
        self.assertTrue(h.closed, 'a ban during the session does not end it')
        self.assertEqual(self.scanner_reports(), [])


@skip
class DeadlinesTest(F.WorldCase):
    """ item 5: AUTH_MAX from the connect, STARTTLS does not restart it; TLS_WAIT_MAX """

    def _busy(self, h, line, until, step=60.0):
        t = 0.0
        while not h.closed and t <= until:
            h.cmd(line)
            h.tick(step)
            t += step
        return t

    def test_auth_max_capabilities_every_minute(self):
        h = self.w.session()
        t = self._busy(h, 'CAPABILITIES', F.AUTH_MAX_MIN + 180)
        self.assertTrue(h.closed, 'still not authenticated after AUTH_MAX')
        self.assertLessEqual(t, F.AUTH_MAX_MIN + 61)
        self.assertEqual(self.scanner_reports(), [('tcp_connect', 'no_login')])

    def test_auth_max_user_every_minute_is_no_pass(self):
        h = self.w.session()
        t = self._busy(h, 'AUTHINFO USER ' + F.USER, F.AUTH_MAX_MIN + 180)
        self.assertTrue(h.closed)
        self.assertLessEqual(t, F.AUTH_MAX_MIN + 61)
        self.assertEqual(self.scanner_reports(), [('decode_error', 'no_pass')])

    def test_auth_max_at_least_idle_auth(self):
        self.w.cfg['idle_auth'] = 600
        h = self.w.session()
        t = self._busy(h, 'CAPABILITIES', 900, step=100.0)
        self.assertTrue(h.closed)
        self.assertGreater(t, 500)                      # not the 5 min: max(5 min, idle_auth)
        self.assertLessEqual(t, 700)

    def test_login_in_time_not_cut(self):
        # counter-case: a login in time is no deadline problem
        h = self.w.session()
        self._busy(h, 'CAPABILITIES', F.AUTH_MAX_MIN - 120)
        self.assertEqual(code(F.login(h)[-1]), CODES['pass_ok'])
        h.tick(F.AUTH_MAX_MIN)
        self.assertFalse(h.closed)


@skip
class TlsDeadlinesTest(F._TlsCase):

    def test_starttls_does_not_restart_auth_max(self):
        h = self.w.session(ip=F.FOREIGN_IP)
        t = 0.0
        while t < F.AUTH_MAX_MIN - 120:
            h.cmd('CAPABILITIES')
            h.tick(60)
            t += 60
        self.assertEqual(code(h.cmd('STARTTLS')[0]), CODES['tls_go'])
        h.tls_done()
        while not h.closed and t <= F.AUTH_MAX_MIN + 180:
            h.cmd('CAPABILITIES')
            h.tick(60)
            t += 60
        self.assertTrue(h.closed, 'STARTTLS restarted the login deadline')
        self.assertLessEqual(t, F.AUTH_MAX_MIN + 61)

    def test_tls_wait_max_alone(self):
        # only TLS_WAIT_MAX may end it: idle_auth 600 s, AUTH_MAX far beyond (as POP3 TESTWACHE-76)
        self.w.cfg['idle_auth'] = 600
        h = self.w.session(ip=F.FOREIGN_IP)
        self.assertEqual(code(h.cmd('STARTTLS')[0]), CODES['tls_go'])
        h.tick(F.TLS_WAIT_MAX - 1)
        self.assertFalse(h.closed, 'closed before TLS_WAIT_MAX')
        reply = h.tick(2)
        self.assertTrue(h.closed, 'a connection waiting for TLS outlives TLS_WAIT_MAX')
        self.assertEqual(reply, [], 'a plain answer after +382 (5: close without a plain answer)')
        self.assertEqual(float(getattr(F.conn_module(), 'TLS_WAIT_MAX')), F.TLS_WAIT_MAX)


@skip
class ErrorCountTest(F.WorldCase):
    """ item 6 (4, BBS-137, 280 K3) """

    def test_before_login_five_errors_end(self):
        h = self.w.session()
        for _ in range(F.ERRORS_END - 1):
            h.cmd('FOOBAR')
        self.assertFalse(h.closed)
        h.cmd('FOOBAR')
        self.assertTrue(h.closed)

    def test_before_login_harmless_commands_do_not_reset(self):
        h = self.w.session()
        for _ in range(F.ERRORS_END - 1):
            h.cmd('FOOBAR')
            h.cmd('CAPABILITIES')
            h.cmd('DATE')
            h.cmd('MODE READER')
            h.cmd('AUTHINFO USER ' + F.USER)        # 381 neither counts nor resets
        self.assertFalse(h.closed)
        h.cmd('FOOBAR')
        self.assertTrue(h.closed, 'a harmless command reset the error count before the login')

    def test_harmless_commands_do_not_count(self):
        h = self.w.session()
        for _ in range(3 * F.ERRORS_END):
            h.cmd('CAPABILITIES')
            h.cmd('DATE')
            h.cmd('AUTHINFO USER ' + F.USER)
        self.assertFalse(h.closed)

    def test_login_resets(self):
        h = self.w.session()
        for _ in range(F.ERRORS_END - 1):
            h.cmd('FOOBAR')
        self.assertEqual(code(F.login(h)[-1]), CODES['pass_ok'])
        for _ in range(F.ERRORS_END - 1):
            h.cmd('FOOBAR')
        self.assertFalse(h.closed)

    def test_after_login_every_2xx_resets(self):
        self.bulletins(1)
        h = self.login()
        for _ in range(3):
            for _ in range(F.ERRORS_END - 1):
                h.cmd('FOOBAR')
            self.assertEqual(code(h.cmd('GROUP ' + AMSAT)[0]), CODES['group'])
        self.assertFalse(h.closed)
        for _ in range(F.ERRORS_END):
            h.cmd('FOOBAR')
        self.assertTrue(h.closed)


@skip
class GroupsTest(F.WorldCase):
    """ items 7, 8 (3.3, 3.4) """

    def groups(self, h):
        first, body = h.block('LIST ACTIVE')
        self.assertEqual(code(first), CODES['list'], first)
        return F.active_groups(body)

    def test_only_visible_bulletins(self):
        F.add_bulletin(self.w.db, '1_MD2BBS', rubric='AMSAT')
        F.add_bulletin(self.w.db, '2_MD2BBS', rubric='TRASH', flag='DL')
        F.add_bulletin(self.w.db, '3_MD2BBS', rubric='HELD', flag='H')
        F.P.add_pn(self.w.db, '4_MD2BBS', to_call='PNONLY')               # a PN: never a group
        F.add_bulletin(self.w.db, '5_MD2BBS', rubric='TOOLONGRUB')        # outside [A-Z0-9]{1,8}
        F.add_bulletin(self.w.db, '6_MD2BBS', rubric='AM-SAT')
        groups = self.groups(self.login())
        self.assertEqual(sorted(groups), [AMSAT])
        self.assertEqual(groups[AMSAT][2], b'n')

    def test_name_prefix_and_hide(self):
        F.add_bulletin(self.w.db, '1_MD2BBS', rubric='AMSAT')
        F.add_bulletin(self.w.db, '2_MD2BBS', rubric='SYSOP')
        self.w.cfg['group_prefix'] = 'box'
        self.w.cfg['hide_rubrics'] = ['SYSOP']
        self.assertEqual(sorted(self.groups(self.login())), ['box.amsat'])

    def test_one_group_per_rubric_whatever_distributor(self):
        F.add_bulletin(self.w.db, '1_MD2BBS', rubric='AMSAT', dist='WW')
        F.add_bulletin(self.w.db, '2_MD2BBS', rubric='AMSAT', dist='EU')
        F.add_bulletin(self.w.db, '3_MD2BBS', rubric='AMSAT', dist='DL')
        self.assertEqual(sorted(self.groups(self.login())), [AMSAT])

    def test_at_most_500(self):
        for i in range(F.GROUPS_MAX + 3):
            F.add_bulletin(self.w.db, f'{i}_MD2BBS', rubric=f'R{i:04d}')
        self.assertEqual(len(self.groups(self.login())), F.GROUPS_MAX)

    def test_new_group_after_the_cache(self):
        F.add_bulletin(self.w.db, '1_MD2BBS', rubric='AMSAT')
        h = self.login()
        self.groups(h)
        F.add_bulletin(self.w.db, '2_MD2BBS', rubric='DXNEWS')
        h.tick(F.GROUP_CACHE_S + 1)
        self.assertIn(F.group_name('DXNEWS'), self.groups(h))

    def test_list_newsgroups(self):
        F.add_bulletin(self.w.db, '1_MD2BBS', rubric='AMSAT')
        first, body = self.login().block('LIST NEWSGROUPS')
        self.assertEqual(code(first), CODES['list'])
        self.assertEqual(len(body), 1)
        name, _tab, desc = body[0].replace(b'\t', b' ').partition(b' ')
        self.assertEqual(name, AMSAT.encode())
        self.assertIn(b'AMSAT', desc)
        self.assertIn(F.OWN_CALL.encode(), desc)

    def test_numbers_are_msgid(self):
        rows = self.bulletins(3)
        F.P.add_pn(self.w.db, '9_MD2BBS')               # a PN in between: a gap
        rows += self.bulletins(1, start=4800)
        h = self.login()
        reply = h.cmd('GROUP ' + AMSAT)[0].split()
        ids = [m for _b, m in rows]
        self.assertEqual(reply, [b'211', str(len(ids)).encode(), str(min(ids)).encode(), str(max(ids)).encode(),
                                 AMSAT.encode()])
        _first, body = h.block('LISTGROUP ' + AMSAT)
        self.assertEqual([int(x) for x in body], ids)

    def test_numbers_stable_over_sessions_and_restart(self):
        rows = self.bulletins(3)
        a = self.login().cmd('GROUP ' + AMSAT)[0]
        b = self.login(ip='127.0.0.2').cmd('GROUP ' + AMSAT)[0]
        self.w.restart()
        c = self.login().cmd('GROUP ' + AMSAT)[0]
        self.assertEqual(a, b)
        self.assertEqual(a, c)
        h = self.login(ip='127.0.0.3')
        h.cmd('GROUP ' + AMSAT)
        first = h.cmd(f'STAT {rows[1][1]}')[0]
        self.assertEqual(first.split()[:3], [b'223', str(rows[1][1]).encode(),
                                             F.message_id(rows[1][0]).encode()])

    def test_empty_group(self):
        rows = self.bulletins(2)
        h = self.login()
        h.cmd('GROUP ' + AMSAT)
        for bid, _m in rows:
            F.set_flag(self.w.db, bid, 'DL')
        high = max(m for _b, m in rows)
        reply = h.cmd('GROUP ' + AMSAT)[0].split()
        self.assertEqual(reply[:4], [b'211', b'0', str(high + 1).encode(), str(high).encode()])

    def test_unknown_group_411(self):
        self.bulletins(1)
        self.assertEqual(code(self.login().cmd('GROUP bbs.gibtsnicht')[0]), CODES['no_group'])


@skip
class ArticleTest(F.WorldCase):
    """ items 9, 10, 13 (2.3, 3.4, 3.5) """

    def setUp(self):
        super().setUp()
        self.rows = self.bulletins(3)
        self.h = self.login()
        self.assertEqual(code(self.h.cmd('GROUP ' + AMSAT)[0]), CODES['group'])

    def test_by_number_and_msgid(self):
        bid, n = self.rows[0]
        mid = F.message_id(bid)
        for cmd, want in (('ARTICLE', 'article'), ('HEAD', 'head'), ('BODY', 'body')):
            for arg in (str(n), mid):
                with self.subTest(cmd=cmd, arg=arg):
                    first, _body = self.h.block(f'{cmd} {arg}')
                    self.assertEqual(code(first), CODES[want], first)
                    self.assertIn(mid.encode(), first)
        self.assertEqual(code(self.h.cmd(f'STAT {n}')[0]), CODES['stat'])
        self.assertEqual(code(self.h.cmd(f'STAT {mid}')[0]), CODES['stat'])

    def test_trashed_between_group_and_article(self):
        bid, n = self.rows[1]
        F.set_flag(self.w.db, bid, 'DL')
        self.assertEqual(code(self.h.cmd(f'ARTICLE {n}')[0]), CODES['no_number'])
        self.assertEqual(code(self.h.cmd(f'ARTICLE {F.message_id(bid)}')[0]), CODES['no_msgid'])
        self.assertFalse(self.h.closed)
        self.assertEqual(code(self.h.cmd(f'STAT {self.rows[0][1]}')[0]), CODES['stat'])

    def test_held_between(self):
        bid, n = self.rows[2]
        F.set_flag(self.w.db, bid, 'H')
        self.assertEqual(code(self.h.cmd(f'HEAD {n}')[0]), CODES['no_number'])

    def test_pn_bid_430(self):
        F.P.add_pn(self.w.db, '5000_MD2BBS')
        pn_id = F.P.pn_row(self.w.db, '5000_MD2BBS')['MSGID']
        self.assertEqual(code(self.h.cmd('ARTICLE ' + F.message_id('5000_MD2BBS'))[0]), CODES['no_msgid'])
        self.assertEqual(code(self.h.cmd(f'ARTICLE {pn_id}')[0]), CODES['no_number'])

    def test_next_last(self):
        self.assertEqual(code(self.h.cmd(f'STAT {self.rows[0][1]}')[0]), CODES['stat'])
        nxt = self.h.cmd('NEXT')[0].split()
        self.assertEqual(nxt[:2], [b'223', str(self.rows[1][1]).encode()])
        last = self.h.cmd('LAST')[0].split()
        self.assertEqual(last[:2], [b'223', str(self.rows[0][1]).encode()])

    def test_envelope_headers(self):
        bid, n = self.rows[0]
        _first, lines = self.h.block(f'HEAD {n}')
        headers, _body = F.split_message(lines + [b''])
        self.assertEqual(F.header_values(headers, 'Newsgroups'), [AMSAT.encode()])
        self.assertEqual(F.header_values(headers, 'Path'), [f'{F.OWN_CALL}!not-for-mail'.encode()])
        self.assertEqual(F.header_values(headers, 'Message-ID'), [F.message_id(bid).encode()])
        self.assertEqual(F.header_values(headers, 'Distribution'), [b'ww'])
        self.assertEqual(F.header_values(headers, 'X-BBS-Rubric'), [b'AMSAT'])
        for absent in ('To', 'Reply-To', 'Return-Path'):
            self.assertEqual(F.header_values(headers, absent), [], absent)

    def test_distribution_only_for_a_word(self):
        F.add_bulletin(self.w.db, '6000_MD2BBS', rubric='AMSAT', dist='#NRW')
        m = F.P.pn_row(self.w.db, '6000_MD2BBS')['MSGID']
        _first, lines = self.h.block(f'HEAD {m}')
        headers, _b = F.split_message(lines + [b''])
        self.assertEqual(F.header_values(headers, 'Distribution'), [])
        self.assertEqual(F.header_values(headers, 'X-BBS-Dist'), [b'#NRW'])

    def test_wire_crlf_and_dot_stuffing(self):
        F.add_bulletin(self.w.db, '6001_MD2BBS', msg=b'.punkt\r..zwei\rnormal\r.\r')
        m = F.P.pn_row(self.w.db, '6001_MD2BBS')['MSGID']
        start = len(self.h.raw)
        _first, body = self.h.block(f'BODY {m}')
        self.assertTrue(F.all_crlf(bytes(self.h.raw[start:])))
        self.assertIn(b'.punkt', body)
        self.assertIn(b'..zwei', body)
        self.assertIn(b'.', body)                     # a line of one dot in the text, stuffed and unstuffed

    def test_header_injection(self):
        F.add_bulletin(self.w.db, '6002_MD2BBS', subject=b'Hallo\r\nX-Evil: 1\r\nNewsgroups: alt.evil')
        m = F.P.pn_row(self.w.db, '6002_MD2BBS')['MSGID']
        _first, lines = self.h.block(f'HEAD {m}')
        headers, _b = F.split_message(lines + [b''])
        self.assertEqual(F.header_values(headers, 'X-Evil'), [])
        self.assertEqual(F.header_values(headers, 'Newsgroups'), [AMSAT.encode()])

    def test_lines_header_is_the_rendering(self):
        _b, n = self.rows[0]
        _f, lines = self.h.block(f'ARTICLE {n}')
        headers, body = F.split_message(lines)
        self.assertEqual(F.header_values(headers, 'Lines'), [str(len(body)).encode()])

    def test_reading_changes_nothing(self):
        before = F.all_rows(self.w.db)
        for _b, n in self.rows:
            for cmd in ('ARTICLE', 'HEAD', 'BODY', 'STAT'):
                self.h.cmd(f'{cmd} {n}')
            self.h.cmd(f'OVER {n}')
        self.h.cmd('QUIT')
        self.assertEqual(F.all_rows(self.w.db), before)
        self.assertEqual(F.P.trash_log(self.w.db), [])


@skip
class OverviewTest(F.WorldCase):
    """ item 11 (3.6, 280 N2) """

    def test_overview_fmt(self):
        first, body = self.login().block('LIST OVERVIEW.FMT')
        self.assertEqual(code(first), CODES['list'])
        self.assertEqual(body, F.OVERVIEW_FMT)

    def test_over_fields(self):
        F.add_bulletin(self.w.db, '7000_MD2BBS', subject=b'Mit\tTab\rund Zeile', msg=b'eins\rzwei\rdrei\r')
        row = F.P.pn_row(self.w.db, '7000_MD2BBS')
        h = self.login()
        h.cmd('GROUP ' + AMSAT)
        for cmd in ('OVER', 'XOVER'):
            with self.subTest(cmd=cmd):
                first, body = h.block(f'{cmd} {row["MSGID"]}')
                self.assertEqual(code(first), CODES['over'], first)
                self.assertEqual(len(body), 1)
                f = F.over_fields(body[0])
                self.assertEqual(len(f), 9, f)              # number + 8 fields: no TAB inside a value
                self.assertEqual(int(f[0]), row['MSGID'])
                self.assertNotIn(b'\r', body[0])
                self.assertEqual(f[4], F.message_id('7000_MD2BBS').encode())
                self.assertEqual(f[5], b'')                 # References always empty
                self.assertEqual(int(f[6]), row['size'])     # :bytes from the row
                self.assertEqual(int(f[7]), 3)               # :lines of the stored text
                self.assertIn(f'{F.OWN_CALL} {AMSAT}:{row["MSGID"]}'.encode(), f[8])

    def test_over_by_msgid(self):
        rows = self.bulletins(1)
        h = self.login()
        first, body = h.block('OVER ' + F.message_id(rows[0][0]))
        self.assertEqual(code(first), CODES['over'])
        self.assertEqual(len(body), 1)

    def test_max_over_cut_at_the_start(self):
        rows = self.bulletins(130)
        self.w.cfg['max_over'] = 100
        h = self.login()
        h.cmd('GROUP ' + AMSAT)
        for cmd in ('OVER 1-', 'HDR Subject 1-', 'LISTGROUP ' + AMSAT):
            with self.subTest(cmd=cmd):
                _first, body = h.block(cmd)
                self.assertEqual(len(body), 100)
                self.assertEqual(int(body[-1].split()[0].split(b'\t')[0]), rows[-1][1])   # the newest kept

    def test_hdr(self):
        rows = self.bulletins(2)
        h = self.login()
        h.cmd('GROUP ' + AMSAT)
        first, body = h.block('HDR Subject 1-')
        self.assertEqual(code(first), CODES['hdr'])
        self.assertEqual(len(body), 2)
        for field in (':bytes', ':lines', 'Message-ID'):
            first, body = h.block(f'HDR {field} {rows[0][1]}')
            self.assertEqual(code(first), CODES['hdr'], field)
            self.assertEqual(len(body), 1, field)
        self.assertEqual(code(h.cmd(f'HDR X-BBS-Path {rows[0][1]}')[0]), CODES['not_in_overview'])

    def test_over_never_renders(self):
        # Gegenprobe N2: OVER 1- over 1000 articles calls the renderer never, reads no attachment, in time
        conn = self.w.db._real.db.conn
        rows = [(f'{8000 + i}_MD2BBS', 'MD2ABC', F.SENDER_BBS, 'AMSAT', 'WW', 5000, b'Test', b'', b'x\r' * 50,
                 '[]', '2026-12-25 09:58:00', '2026-12-25 09:58:00', 1, 'IN', 'B') for i in range(1000)]
        conn.executemany('INSERT INTO pms_in_msg (' + ', '.join(F.P._PMS_COLS[1:]) + ') VALUES (' +
                         ','.join('?' * (len(F.P._PMS_COLS) - 1)) + ')', rows)
        conn.commit()
        h = self.login()
        h.cmd('GROUP ' + AMSAT)
        with contextlib.ExitStack() as stack:
            render = F.patch_render(stack)
            attach = F.patch_attachment_read(stack)
            t0 = time.perf_counter()
            _first, body = h.block('OVER 1-')
            h.block('HDR Subject 1-')
            spent = time.perf_counter() - t0
        self.assertEqual(len(body), 1000)
        self.assertEqual(render.call_count, 0, 'OVER/HDR rendered an article')
        self.assertEqual(attach.call_count, 0)
        self.assertLess(spent, 10.0)


@skip
class WildmatTest(F.WorldCase):
    """ item 12 (6.3, 280 S1); RFC 3977 4.2: the rightmost matching element of a list decides """

    def setUp(self):
        super().setUp()
        for i, rubric in enumerate(('AMSAT', 'TEST', 'TESTX', 'DXNEWS')):
            F.add_bulletin(self.w.db, f'{i}_MD2BBS', rubric=rubric)
        self.h = self.login()

    def names(self, pattern):
        first, body = self.h.block('LIST ACTIVE ' + pattern)
        self.assertEqual(code(first), CODES['list'], first)
        return sorted(F.active_groups(body))

    def test_patterns(self):
        all4 = sorted(F.group_name(r) for r in ('AMSAT', 'TEST', 'TESTX', 'DXNEWS'))
        self.assertEqual(self.names('bbs.*'), all4)
        self.assertEqual(self.names('bbs.*,!bbs.test*'), [F.group_name('AMSAT'), F.group_name('DXNEWS')])
        self.assertEqual(self.names('!bbs.test*,bbs.*'), all4)     # rightmost match wins
        self.assertEqual(self.names('bbs.?msat'), [F.group_name('AMSAT')])
        self.assertEqual(self.names('bbs.test'), [F.group_name('TEST')])

    def test_bracket_and_backslash_literal(self):
        self.assertEqual(self.names('bbs.[a]msat'), [])
        self.assertEqual(self.names('bbs.[a-z]*'), [])
        self.assertEqual(self.names('bbs.\\amsat'), [])

    def test_pathological_in_time(self):
        t0 = time.perf_counter()
        self.assertEqual(self.names('*a*a*a*a*a*a*a*b'), [])
        self.assertLess(time.perf_counter() - t0, 2.0)

    def test_limits_501(self):
        for pattern in ('*' * (F.WILDMAT_STARS + 1), 'a' * (F.WILDMAT_MAX + 1),
                        ','.join(['bbs.a'] * (F.WILDMAT_ITEMS + 1))):
            with self.subTest(pattern=pattern[:20]):
                self.assertEqual(code(self.h.cmd('LIST ACTIVE ' + pattern)[0]), CODES['syntax'])
                if self.h.closed:
                    self.h = self.login()


@skip
class MsgidArgumentTest(F.WorldCase):
    """ item 12b (5, 280 S2) """

    def setUp(self):
        super().setUp()
        F.add_bulletin(self.w.db, '47%_MD2BBS')
        F.add_bulletin(self.w.db, '4711_MD2BBS')
        self.h = self.login()

    def test_bad_msgids_501(self):
        for arg in ('<' + 'a' * (F.MSGID_MAX - 2) + '>', '<a\x01b@x>', '<a>b@x>', '<ab@x'):
            with self.subTest(arg=arg[:20]):
                self.assertEqual(code(self.h.cmd('STAT ' + arg)[0]), CODES['syntax'])
                if self.h.closed:
                    self.h = self.login()

    def test_250_bytes_ok(self):
        arg = '<' + 'a' * (F.MSGID_MAX - 4) + '@x>'
        self.assertEqual(len(arg), F.MSGID_MAX)
        self.assertEqual(code(self.h.cmd('STAT ' + arg)[0]), CODES['no_msgid'])

    def test_percent_underscore_literal(self):
        self.assertEqual(code(self.h.cmd('STAT ' + F.message_id('47%_MD2BBS'))[0]), CODES['stat'])
        self.assertEqual(code(self.h.cmd('STAT ' + F.message_id('4%'))[0]), CODES['no_msgid'])
        self.assertEqual(code(self.h.cmd('STAT ' + F.message_id('4711_MD2BB_'))[0]), CODES['no_msgid'])
        self.assertEqual(code(self.h.cmd('STAT ' + F.message_id('%'))[0]), CODES['no_msgid'])


@skip
class RenderBudgetTest(F.WorldCase):
    """ item 12a (3.6, 280 N2) """

    def test_budget_and_refill(self):
        self.w.cfg['render_budget'] = 4 * 1024 * 1024
        big = b'x' * 70 + b'\r'
        rows = self.bulletins(6, msg=big * 15000)          # ~1 MiB each
        h = self.login()
        h.cmd('GROUP ' + AMSAT)
        answers = [code(h.cmd(f'ARTICLE {n}')[0]) for _b, n in rows]
        self.assertIn(CODES['temp'], answers)
        self.assertEqual(answers[0], CODES['article'])
        self.assertFalse(h.closed)
        for _ in range(F.ERRORS_END):                       # 403 is no error of the client
            h.cmd(f'ARTICLE {rows[-1][1]}')
        self.assertFalse(h.closed)
        h.tick(61)
        self.assertEqual(code(h.cmd(f'ARTICLE {rows[-1][1]}')[0]), CODES['article'])
        self.assertEqual([r for r in self.w.sec.reports if r['kind'] not in ('login_ok', 'tcp_connect')], [])


@skip
class PostingAndFeedTest(F.WorldCase):
    """ item 14 (6.3) """

    def test_post_440_not_counted(self):
        h = self.login()
        for _ in range(F.ERRORS_END + 2):
            self.assertEqual(code(h.cmd('POST')[0]), CODES['no_post'])
        self.assertFalse(h.closed)

    def test_feed_commands_500_counted(self):
        for line in ('IHAVE <a@b>', 'MODE STREAM', 'TAKETHIS <a@b>', 'CHECK <a@b>'):
            with self.subTest(line=line):
                h = self.login()
                for i in range(F.ERRORS_END):
                    self.assertEqual(code(h.cmd(line)[0]), CODES['unknown'])
                self.assertTrue(h.closed)


@skip
class LineLimitsTest(F.WorldCase):
    """ item 15 (2.2) """

    def test_513_bytes(self):
        h = self.w.session()
        reply = h.feed(b'DATE ' + b'x' * (F.MAX_LINE - 6) + b'\r\n')      # 513 bytes with CRLF
        self.assertEqual(code(reply[0]), CODES['syntax'], reply)
        self.assertFalse(h.closed)
        self.assertEqual(code(h.cmd('DATE')[0]), CODES['date'])

    def test_512_bytes_ok(self):
        h = self.w.session()
        reply = h.feed(b'DATE' + b' ' * (F.MAX_LINE - 6) + b'\r\n')
        self.assertNotIn(b'too long', reply[0] if reply else b'')

    def test_bare_lf_ok_bare_cr_not(self):
        h = self.w.session()
        self.assertEqual(code(h.feed(b'DATE\n')[0]), CODES['date'])
        self.assertEqual(h.feed(b'DATE\r'), [])

    def test_non_ascii(self):
        h = self.w.session()
        self.assertEqual(code(h.cmd('GRÜßE'.encode('utf-8'))[0]), CODES['syntax'])

    def test_non_ascii_in_password_ok(self):
        self.w.userdb.add('MD4UML', 'pässwört-beispiel')
        h = self.w.session()
        reply = F.login(h, 'MD4UML', 'pässwört-beispiel')
        self.assertEqual(code(reply[-1]), CODES['pass_ok'], reply)

    def test_three_long_lines_end(self):
        h = self.w.session()
        for _ in range(F.LONG_LINES_END):
            h.feed(b'x' * (F.MAX_LINE + 10) + b'\r\n')
        self.assertTrue(h.closed)


@skip
class LogsTest(F.WorldCase):
    """ item 17 """

    def test_no_secret_in_logs(self):
        self.bulletins(1)
        with F.LogCapture() as cap:
            h = self.w.session()
            F.login(h, password='falsch-beispiel')
            F.login(h)
            h.cmd('GROUP ' + AMSAT)
            h.cmd('QUIT')
        text = '\n'.join(cap.texts())
        self.assertEqual(F.secrets_in(text, [F.USER_PW, 'falsch-beispiel', 'AUTHINFO PASS',
                                             self.w.userdb.db[F.USER].mail_pw]), [])


@skip
class DbOffTest(F.WorldCase):
    """ item 18 (5) """

    def test_db_off_403(self):
        self.bulletins(1)
        h = self.login()
        self.w.db.fail_all = True
        with F.LogCapture():
            for line in ('LIST ACTIVE', 'GROUP ' + AMSAT, 'ARTICLE 1', 'OVER 1-'):
                with self.subTest(line=line):
                    self.assertEqual(code(h.cmd(line)[0]), CODES['temp'])
        self.assertFalse(h.closed)
        for _ in range(F.ERRORS_END):
            h.cmd('GROUP ' + AMSAT)
        self.assertFalse(h.closed, '403 counted as an error of the client')

    def test_db_off_greeting(self):
        self.w.db.fail_all = True
        self.assertEqual(code(self.w.session().greeting[0]), F.GREETING)

    def test_newsfeed_exception_ends_only_this_session(self):
        rows = self.bulletins(1)
        other = self.login(ip='127.0.0.2')
        h = self.login()
        h.cmd('GROUP ' + AMSAT)
        with contextlib.ExitStack() as stack, F.LogCapture() as cap:
            F.break_newsfeed(stack)
            h.cmd(f'ARTICLE {rows[0][1]}')
        self.assertTrue(h.closed)
        self.assertFalse(other.closed)
        self.assertEqual(code(other.cmd('DATE')[0]), CODES['date'])
        self.assertEqual(len([r for r in cap.records if r.levelname == 'ERROR']), 1)


if __name__ == '__main__':
    unittest.main()
