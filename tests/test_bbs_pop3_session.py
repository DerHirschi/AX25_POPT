"""POP3 state machine without sockets (KOORDINATION>BBS-126, doc/protokolle/bbs_pop3.md 3, 4, 5).
Own tests of DEV-BBS, besides the chapter-10 tests of DEV-Testwache. Invented calls, RFC 5737 addresses."""
import unittest

from bbs.mail_server import pop3_session as ps
from pop3_fakes import FAKE_IP, NET_IP, FakeAuth, FakeDB, FakeSec, context, row


def login(session, call=b'MD1XYZ', pw=b'geheim-beispiel'):
    session.handle(b'USER ' + call)
    return session.handle(b'PASS ' + pw)


class TestGreetingCapa(unittest.TestCase):
    def test_greeting_and_capa(self):
        s = ps.Pop3Session(context(), FAKE_IP)
        self.assertEqual(s.greeting(), b'+OK PoPT POP3 ready\r\n')
        capa = s.handle(b'CAPA').data.decode()
        for word in ('USER', 'UIDL', 'TOP', 'RESP-CODES', 'AUTH-RESP-CODE', 'PIPELINING', 'IMPLEMENTATION PoPT',
                     'EXPIRE NEVER', 'LOGIN-DELAY 0'):
            self.assertIn(word + '\r\n', capa)
        self.assertNotIn('STLS', capa)
        self.assertTrue(capa.endswith('\r\n.\r\n'))
        self.assertNotIn('APOP', capa)

    def test_stls_in_capa_only_with_tls(self):
        s = ps.Pop3Session(context(tls_ready=True), FAKE_IP)
        self.assertIn(b'STLS\r\n', s.handle(b'CAPA').data)
        s.tls_started()
        self.assertNotIn(b'STLS', s.handle(b'CAPA').data)

    def test_no_user_from_network_without_plain(self):
        s = ps.Pop3Session(context(), NET_IP)
        self.assertNotIn(b'USER\r\n', s.handle(b'CAPA').data)
        self.assertEqual(s.handle(b'USER MD1XYZ').data, b'-ERR [AUTH] use STLS first\r\n')
        self.assertEqual(s.handle(b'PASS geheim-beispiel').data, b'-ERR [AUTH] use STLS first\r\n')
        self.assertEqual(s.state, ps.AUTHORIZATION)

    def test_network_with_allow_plain_or_tls(self):
        s = ps.Pop3Session(context(cfg={'allow_plain': True}), NET_IP)
        self.assertTrue(login(s).data.startswith(b'+OK'))
        s = ps.Pop3Session(context(tls_ready=True), NET_IP)
        s.tls_started()
        self.assertTrue(login(s).data.startswith(b'+OK'))


class TestLogin(unittest.TestCase):
    def test_ok(self):
        ctx = context()
        s = ps.Pop3Session(ctx, FAKE_IP)
        self.assertEqual(s.handle(b'USER md1xyz-5').data, b'+OK\r\n')
        reply = s.handle(b'PASS geheim-beispiel')
        self.assertEqual(reply.data, b'+OK 2 messages\r\n')
        self.assertEqual(reply.delay, 1.0)                 # spec 6.4: every PASS answer 1 s
        self.assertEqual(s.state, ps.TRANSACTION)
        self.assertEqual(s.call, 'MD1XYZ')
        self.assertEqual(ctx.sec.kinds('login_ok'), [('login_ok', FAKE_IP, 'MD1XYZ')])

    def test_refusals_same_text_and_delay(self):
        auth = FakeAuth({'MD1XYZ': ('geheim-beispiel', True), 'MD1NOA': ('geheim-beispiel', False)})
        for call, pw, reason in ((b'MD1XYZ', b'falsch-beispiel', 'password'), (b'MD9UNK', b'x', 'unknown'),
                                 (b'MD1NOA', b'geheim-beispiel', 'no_access')):
            ctx = context(auth=auth)
            s = ps.Pop3Session(ctx, FAKE_IP)
            reply = login(s, call, pw)
            self.assertEqual(reply.data, b'-ERR [AUTH] login failed\r\n', call)
            self.assertEqual(reply.delay, ps.PASS_DELAY)
            self.assertFalse(reply.close)
            self.assertEqual(ctx.sec.kinds('login_fail')[0][3], reason)

    def test_user_always_ok(self):
        s = ps.Pop3Session(context(), FAKE_IP)
        self.assertEqual(s.handle(b'USER MD9UNK').data, b'+OK\r\n')

    def test_wait_password_not_checked(self):
        for wait in (5.0, object()):
            ctx = context(sec=FakeSec(wait=wait))
            s = ps.Pop3Session(ctx, FAKE_IP)
            reply = login(s)
            self.assertEqual(reply.data, b'-ERR [AUTH] login failed\r\n')
            self.assertEqual(ctx.auth.checked, [])                 # never asked during a wait
            self.assertEqual(ctx.sec.kinds('login_fail'), [])      # nothing reported

    def test_three_fails_close(self):
        ctx = context()
        s = ps.Pop3Session(ctx, FAKE_IP)
        self.assertFalse(login(s, pw=b'falsch-1').close)
        self.assertFalse(login(s, pw=b'falsch-2').close)
        reply = login(s, pw=b'falsch-3')
        self.assertTrue(reply.close)
        self.assertEqual([c[4] for c in ctx.sec.kinds('login_fail')], [1, 2, 3])

    def test_pass_without_user(self):
        s = ps.Pop3Session(context(), FAKE_IP)
        self.assertTrue(s.handle(b'PASS x').data.startswith(b'-ERR'))

    def test_garbage_user_reported(self):
        ctx = context()
        s = ps.Pop3Session(ctx, FAKE_IP)
        self.assertEqual(s.handle(b'USER ' + b'A' * 30).data, b'+OK\r\n')
        self.assertEqual(s.handle(b'PASS x').data, b'-ERR [AUTH] login failed\r\n')
        self.assertEqual(ctx.sec.kinds('report')[0][2], 'decode_error')
        self.assertEqual(ctx.auth.checked, [])

    def test_end_before_pass_and_no_login(self):
        ctx = context()
        s = ps.Pop3Session(ctx, FAKE_IP)
        s.handle(b'USER MD1XYZ')
        s.end('closed')
        self.assertEqual(ctx.sec.kinds('report')[-1][2:], ('decode_error', {'reason': 'no_pass'}))
        ctx = context()
        s = ps.Pop3Session(ctx, FAKE_IP)
        s.end('timeout')
        self.assertEqual(ctx.sec.kinds('report')[-1][2:], ('tcp_connect', {'reason': 'no_login'}))

    def test_one_report_per_connection(self):
        """ review L2: invalid and valid USER alternating, then the end - one decode_error in all """
        ctx = context()
        s = ps.Pop3Session(ctx, FAKE_IP)
        for _ in range(10):
            s.handle(b'USER MD1/XYZ')
            s.handle(b'USER MD1XYZ')
        s.end('closed')
        self.assertEqual([r[2:] for r in ctx.sec.kinds('report')], [('decode_error', {'reason': 'bad_user'})])

    def test_errors_before_login_never_reset(self):
        """ BBS-133: CAPA (or USER, NOOP) between the errors does not reset the count before the login """
        s = ps.Pop3Session(context(), FAKE_IP)
        for _ in range(4):
            self.assertFalse(s.handle(b'XYZZY').close)
            self.assertTrue(s.handle(b'CAPA').data.startswith(b'+OK'))
        self.assertTrue(s.handle(b'XYZZY').close)

    def test_login_resets_errors(self):
        """ BBS-137: in AUTHORIZATION only the successful login resets the count; after it 'in a row' again """
        s = ps.Pop3Session(context(), FAKE_IP)
        for _ in range(4):
            s.handle(b'XYZZY')
        login(s)
        self.assertEqual(s.state, ps.TRANSACTION)
        for _ in range(4):
            self.assertFalse(s.handle(b'XYZZY').close)
        self.assertTrue(s.handle(b'XYZZY').close)

    def test_login_fail_always_reported(self):
        """ BBS-133 (a): the one report per connection never covers login_fail """
        ctx = context()
        s = ps.Pop3Session(ctx, FAKE_IP)
        s.handle(b'USER MD1/XYZ')
        s.handle(b'PASS x')
        s.handle(b'USER MD1XYZ')
        s.handle(b'PASS falsch-beispiel')
        s.end('closed')
        kinds = [r[2] for r in ctx.sec.kinds('report')]
        self.assertEqual(kinds, ['decode_error'])
        self.assertEqual(len(ctx.sec.kinds('login_fail')), 2)

    def test_auth_deadline_reports(self):
        """ BBS-138: after the deadline a USER (with or without PASS) gives no_pass, no USER no_login """
        for lines, want in (([b'USER MD1XYZ'], ('decode_error', {'reason': 'no_pass'})),
                            ([b'CAPA', b'NOOP'], ('tcp_connect', {'reason': 'no_login'}))):
            ctx = context()
            s = ps.Pop3Session(ctx, FAKE_IP)
            for line in lines:
                s.handle(line)
            s.end('auth_deadline')
            self.assertEqual([r[2:] for r in ctx.sec.kinds('report')], [want], lines)
        ctx = context()
        s = ps.Pop3Session(ctx, FAKE_IP)
        s.handle(b'USER MD1XYZ')
        s.pass_seen = True                  # a PASS came (its answer waits on the delay)
        s.end('auth_deadline')
        self.assertEqual(ctx.sec.kinds('report')[-1][2:], ('decode_error', {'reason': 'no_pass'}))

    def test_every_end_same_rule(self):
        """ BBS-138: the same rule for every end the client makes; ends by the server report nothing """
        no_pass, no_login = ('decode_error', {'reason': 'no_pass'}), ('tcp_connect', {'reason': 'no_login'})
        for reason in ('timeout', 'auth_deadline', 'closed', 'done', 'long_lines', ''):
            for lines, want in (([b'USER MD1XYZ'], no_pass), ([b'USER MD1XYZ', b'PASS falsch-beispiel'], no_pass),
                                ([b'CAPA'], no_login), ([], no_login)):
                ctx = context()
                s = ps.Pop3Session(ctx, FAKE_IP)
                for line in lines:
                    s.handle(line)
                s.end(reason)
                self.assertEqual([r[2:] for r in ctx.sec.kinds('report')], [want], (reason, lines))
        for reason in ps.NO_REPORT:
            ctx = context()
            s = ps.Pop3Session(ctx, FAKE_IP)
            s.handle(b'USER MD1XYZ')
            s.end(reason)
            self.assertEqual(ctx.sec.kinds('report'), [], reason)
        ctx = context()
        s = ps.Pop3Session(ctx, FAKE_IP)
        login(s)
        s.end('closed')
        self.assertEqual(ctx.sec.kinds('report'), [])     # a login is no scanner

    def test_in_use(self):
        ctx = context()
        first = ps.Pop3Session(ctx, FAKE_IP)
        login(first)
        second = ps.Pop3Session(ctx, FAKE_IP)
        reply = login(second)
        self.assertEqual(reply.data, b'-ERR [IN-USE] mailbox in use\r\n')
        self.assertTrue(reply.close)
        self.assertTrue(first.handle(b'STAT').data.startswith(b'+OK 2 '))     # the first goes on
        first.end('timeout')
        third = ps.Pop3Session(ctx, FAKE_IP)
        self.assertTrue(login(third).data.startswith(b'+OK'))               # lock free after the end

    def test_db_off_not_counted(self):
        db = FakeDB([row(1, '1_X')])
        db.off = True
        ctx = context(db=db)
        s = ps.Pop3Session(ctx, FAKE_IP)
        reply = login(s)
        self.assertEqual(reply.data, b'-ERR [SYS/TEMP] mailbox not available\r\n')
        self.assertEqual(ctx.sec.kinds('login_fail'), [])
        self.assertEqual(ctx.locks.calls(), [])


class TestTransaction(unittest.TestCase):
    def setUp(self):
        self.ctx = context()
        self.s = ps.Pop3Session(self.ctx, FAKE_IP)
        login(self.s)

    def test_stat_list_sizes_equal_rendering(self):
        sizes = [len(self.s.drop.message(n)) for n in (1, 2)]
        self.assertEqual(self.s.handle(b'STAT').data, f'+OK 2 {sum(sizes)}\r\n'.encode())
        self.assertEqual(self.s.handle(b'LIST').data, f'+OK\r\n1 {sizes[0]}\r\n2 {sizes[1]}\r\n.\r\n'.encode())
        self.assertEqual(self.s.handle(b'LIST 2').data, f'+OK 2 {sizes[1]}\r\n'.encode())
        self.assertEqual(self.s.handle(b'LIST 3').data, b'-ERR no such message\r\n')

    def test_uidl(self):
        self.assertEqual(self.s.handle(b'UIDL').data, b'+OK\r\n1 4711_MD2BBS\r\n2 4712_MD2BBS\r\n.\r\n')

    def test_retr_dot_stuffing_and_read(self):
        data = self.s.handle(b'RETR 2').data
        head, _sep, body = data.partition(b'\r\n')
        self.assertTrue(head.endswith(b' octets'))
        self.assertIn(b'\r\n..\r\n...x\r\nende\r\n.\r\n', body)
        self.assertEqual(self.ctx.db.new[2], 0)
        self.assertNotIn(b'\n', body.replace(b'\r\n', b''))      # CRLF only

    def test_top_does_not_mark_read(self):
        data = self.s.handle(b'TOP 1 0').data
        self.assertTrue(data.startswith(b'+OK\r\n'))
        self.assertIn(b'Subject: Test\r\n', data)
        self.assertTrue(data.endswith(b'\r\n\r\n.\r\n'))
        self.assertEqual(self.ctx.db.new[1], 1)
        self.assertTrue(self.s.handle(b'TOP 1 10001').data.startswith(b'-ERR'))

    def test_dele_rset_quit(self):
        self.s.handle(b'RETR 1')
        self.assertEqual(self.s.handle(b'DELE 1').data, b'+OK message 1 deleted\r\n')
        self.assertTrue(self.s.handle(b'RETR 1').data.startswith(b'-ERR'))
        self.assertTrue(self.s.handle(b'STAT').data.startswith(b'+OK 1 '))
        self.s.handle(b'RSET')
        self.assertEqual(self.ctx.db.new[1], 0)                 # read mark stays
        self.assertTrue(self.s.handle(b'STAT').data.startswith(b'+OK 2 '))
        self.s.handle(b'DELE 2')
        reply = self.s.handle(b'QUIT')
        self.assertEqual(reply.data, b'+OK 1 deleted\r\n')
        self.assertTrue(reply.close)
        self.assertEqual(self.ctx.db.flags[2], 'DL')
        self.assertEqual(self.ctx.db.flags[1], 'IN')
        self.assertEqual(self.ctx.sec.kinds('audit')[0][1:3], ('dele', 'MD1XYZ'))
        self.assertEqual(self.ctx.locks.calls(), [])

    def test_no_update_without_quit(self):
        """ Gegenprobe: DELE without QUIT (timeout, lost connection) changes nothing """
        self.s.handle(b'DELE 1')
        self.s.end('timeout')
        self.assertEqual(self.ctx.db.updates, [])
        self.assertEqual(self.ctx.db.flags[1], 'IN')

    def test_update_fails_nothing_changed(self):
        self.ctx.db.fail_update = True
        self.s.handle(b'DELE 1')
        reply = self.s.handle(b'QUIT')
        self.assertEqual(reply.data, b'-ERR [SYS/TEMP] not all mails could be removed\r\n')
        self.assertEqual(self.ctx.db.flags[1], 'IN')

    def test_trashed_meanwhile(self):
        self.ctx.db.flags[1] = 'DL'
        self.assertEqual(self.s.handle(b'RETR 1').data, b'-ERR [SYS/TEMP] message no longer available\r\n')
        self.s.handle(b'DELE 1')
        self.assertEqual(self.s.handle(b'QUIT').data, b'+OK 0 deleted\r\n')

    def test_errors_in_a_row_close(self):
        for _ in range(4):
            self.assertFalse(self.s.handle(b'XYZZY').close)
        self.assertTrue(self.s.handle(b'XYZZY').close)

    def test_error_counter_reset(self):
        for _ in range(4):
            self.s.handle(b'XYZZY')
        self.s.handle(b'NOOP')
        self.assertFalse(self.s.handle(b'XYZZY').close)

    def test_non_ascii_command(self):
        self.assertTrue(self.s.handle(b'STAT \xc3\xa4').data.startswith(b'-ERR'))

    def test_exception_ends_session_only(self):
        self.s.drop.message = None          # broken maildrop
        reply = self.s.handle(b'RETR 1')
        self.assertTrue(reply.close)
        self.assertEqual(self.s.state, ps.CLOSED)
        self.assertEqual(self.ctx.locks.calls(), [])

    def test_max_msgs_answer(self):
        db = FakeDB([row(n, f'{n}_X') for n in range(1, 16)])
        s = ps.Pop3Session(context(db=db, cfg={'max_msgs': 10}), FAKE_IP)
        self.assertEqual(login(s).data, b'+OK 10 messages (15 in the mailbox, the rest later)\r\n')
        self.assertEqual(s.drop.rows[0][0], 1)                  # oldest first

    def test_dele_mode_read(self):
        db = FakeDB([row(1, '1_X'), row(2, '2_X')])
        ctx = context(db=db, cfg={'dele_mode': 'read'})
        s = ps.Pop3Session(ctx, FAKE_IP)
        login(s)
        s.handle(b'DELE 1')
        s.handle(b'QUIT')
        self.assertEqual(db.flags[1], 'IN')                     # stays in the BOX list
        s = ps.Pop3Session(ctx, FAKE_IP)
        self.assertEqual(login(s).data, b'+OK 1 message\r\n')    # not in the next snapshot


class TestStls(unittest.TestCase):
    def test_stls_rules(self):
        s = ps.Pop3Session(context(tls_ready=True), FAKE_IP)
        reply = s.handle(b'STLS')
        self.assertTrue(reply.starttls)
        s.tls_started()
        self.assertTrue(s.handle(b'STLS').data.startswith(b'-ERR'))           # a second STLS
        s = ps.Pop3Session(context(tls_ready=True), FAKE_IP)
        s.handle(b'USER MD1XYZ')
        self.assertFalse(s.handle(b'STLS').starttls)                          # only before USER
        s = ps.Pop3Session(context(), FAKE_IP)
        self.assertEqual(s.handle(b'STLS').data, b'-ERR STLS not available\r\n')

    def test_tls_resets_user(self):
        s = ps.Pop3Session(context(tls_ready=True), NET_IP)
        s.tls_started()
        self.assertEqual(s.user, '')


if __name__ == '__main__':
    unittest.main()


class TestAuthDeadline(unittest.TestCase):
    """ review L3: AUTHORIZATION ends 5 min after the connection's start, also when a USER comes every 59 s """

    def conn(self, **cfg):
        from bbs.mail_server import pop3_conn
        self.now = [1000.0]
        self.sent, self.closed = [], []
        ctx = context(cfg=cfg)
        c = pop3_conn.Pop3Conn(ctx, FAKE_IP, send=self.sent.append, close=lambda: self.closed.append(True),
                               call_later=lambda delay, fnc, *a: fnc(*a), clock=lambda: self.now[0])
        c.start()
        return c, ctx

    def test_user_every_59_s(self):
        from bbs.mail_server import pop3_conn
        c, ctx = self.conn()
        while self.now[0] - 1000.0 < pop3_conn.AUTH_MAX - 59:
            self.now[0] += 59
            c.feed(b'USER MD1XYZ\r\n')
            c.tick(self.now[0])
        self.assertFalse(self.closed)
        self.now[0] += 59
        c.tick(self.now[0])
        self.assertTrue(self.closed)
        self.assertEqual(self.sent[-1], pop3_conn.E_TIMEOUT)
        self.assertEqual([r[2:] for r in ctx.sec.kinds('report')], [('decode_error', {'reason': 'no_pass'})])

    def test_never_below_idle(self):
        from bbs.mail_server import pop3_conn
        c, _ctx = self.conn(idle_auth=600)
        self.now[0] += pop3_conn.AUTH_MAX + 1
        c.feed(b'CAPA\r\n')
        c.tick(self.now[0])
        self.assertFalse(self.closed)       # the idle timeout set by the sysop is never cut short
        self.now[0] += 600
        c.tick(self.now[0])
        self.assertTrue(self.closed)

    def test_stls_does_not_restart(self):
        """ BBS-133 (b): the deadline runs from the connect, STLS does not start it again; (c) one report """
        from bbs.mail_server import pop3_conn
        c, ctx = self.conn()
        self.now[0] += pop3_conn.AUTH_MAX - 30
        c.tls_ready()                       # as after a handshake
        self.now[0] += 31
        c.feed(b'CAPA\r\n')
        c.tick(self.now[0])
        self.assertTrue(self.closed)
        self.assertEqual(len(ctx.sec.kinds('report')), 1)

    def test_limits_while_waiting_for_tls(self):
        """ L4b (BBS-136): after '+OK Begin TLS' a handshake that never ends still meets the limits; the close
        sends no plain text into the handshake """
        from bbs.mail_server import pop3_conn
        c, ctx = self.conn()
        c.tls_wait, c.tls_since = True, self.now[0] + 1e6     # as after '+OK Begin TLS' (own limit far)
        sent = len(self.sent)
        self.now[0] += 59
        c.tick(self.now[0])
        self.assertFalse(self.closed)       # within idle_auth: the handshake may still come
        self.now[0] += 2
        c.tick(self.now[0])
        self.assertTrue(self.closed)
        self.assertEqual(len(self.sent), sent)
        self.assertEqual(len(ctx.sec.kinds('report')), 1)
        c, _ctx = self.conn(idle_auth=600)
        c.tls_wait, c.tls_since = True, self.now[0]
        self.now[0] += pop3_conn.TLS_WAIT_MAX - 1
        c.tick(self.now[0])
        self.assertFalse(self.closed)
        self.now[0] += 2
        c.tick(self.now[0])
        self.assertTrue(self.closed)        # TLS_WAIT_MAX, long before idle_auth 600

    def test_logged_in_not_affected(self):
        from bbs.mail_server import pop3_conn
        c, _ctx = self.conn()
        c.feed(b'USER MD1XYZ\r\nPASS geheim-beispiel\r\n')
        self.assertEqual(c.state, ps.TRANSACTION)
        self.now[0] += pop3_conn.AUTH_MAX + 10
        c.feed(b'NOOP\r\n')
        c.tick(self.now[0])
        self.assertFalse(self.closed)
