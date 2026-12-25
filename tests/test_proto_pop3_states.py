"""
POP3 server of the PoPT BBS (spec pop3_spec 621689c74): greeting, CAPA, states and the commands of 3.4.
Pop3Session without a socket, fake maildrop world (tests/pop3_spec_fakes.py). Skipped until DEV-BBS builds R57.
"""
import unittest

from tests import pop3_spec_fakes as F


@unittest.skipUnless(F.SESSION_BUILT, F.SKIP_TEXT)
class GreetingCapaTest(F.WorldCase):
    def capa(self, h):
        first, body = F.multi(h, 'CAPA')
        self.assertEqual(first[:3], b'+OK')
        return body

    def test_greeting(self):
        """ item 1, 3.1: greeting '+OK PoPT POP3 ready', no APOP timestamp (6.10) """
        h = self.w.session()
        self.assertEqual(h.greeting, [F.GREETING])
        self.assertNotIn(b'<', h.greeting[0])
        self.assertEqual(h.state, 'AUTHORIZATION')

    def test_capa_authorization_local(self):
        """ item 1, 3.1: CAPA lines, USER (local), no STLS without TLS, IMPLEMENTATION without version """
        h = self.w.session()
        capa = self.capa(h)
        for line in F.CAPA_ALWAYS:
            self.assertIn(line, capa)
        self.assertIn(b'USER', capa)
        self.assertNotIn(b'STLS', capa)
        self.assertFalse(any(line.startswith(b'APOP') or line.startswith(b'SASL') for line in capa), capa)
        impl = [line for line in capa if line.startswith(b'IMPLEMENTATION')]
        self.assertEqual(impl, [b'IMPLEMENTATION PoPT'])

    def test_capa_transaction(self):
        """ item 1, 4: CAPA also in TRANSACTION, with the fixed lines; STLS never there (only AUTHORIZATION) """
        self.mails(1)
        h = self.login()
        capa = self.capa(h)
        for line in F.CAPA_ALWAYS:
            self.assertIn(line, capa)
        self.assertNotIn(b'STLS', capa)

    def test_capa_no_user_when_plain_not_allowed(self):
        """ item 1 / 18, 3.1 + 6.11: non-local address without allow_plain: no USER in CAPA """
        h = self.w.session(ip=F.FOREIGN_IP)
        self.assertNotIn(b'USER', self.capa(h))

    def test_capa_keyword_case_insensitive(self):
        """ 2.2: keyword case-insensitive """
        h = self.w.session()
        first, _body = F.multi(h, 'capa')
        self.assertTrue(first.startswith(b'+OK'))


@unittest.skipUnless(F.SESSION_BUILT, F.SKIP_TEXT)
class StateTest(F.WorldCase):
    def test_transaction_commands_refused_before_login(self):
        """ 3.4, 4: wrong state (RETR etc. before login) -> -ERR, no message content """
        self.mails(1)
        h = self.w.session()
        for cmd in ('STAT', 'LIST', 'UIDL', 'RETR 1', 'TOP 1 0', 'DELE 1', 'RSET', 'NOOP'):
            reply = h.cmd(cmd)
            self.assertEqual(len(reply), 1, (cmd, reply))
            self.assertTrue(reply[0].startswith(b'-ERR'), (cmd, reply))
            if h.closed:
                break
        self.assertNotEqual(h.state, 'TRANSACTION')

    def test_unknown_command(self):
        """ 3.4: unknown command -> '-ERR unknown command' """
        h = self.w.session()
        self.assertEqual(h.cmd('XYZZY'), [F.UNKNOWN_CMD])
        self.mails(1)
        h2 = self.login(call=F.USER)
        self.assertEqual(h2.cmd('FOO 1'), [F.UNKNOWN_CMD])

    def test_five_errors_in_a_row_end_session(self):
        """ 3.4 / item 16: 5 errors in a row end the session """
        h = self.w.session()
        for _ in range(F.ERRORS_END - 1):
            h.cmd('XYZZY')
        self.assertFalse(h.closed)
        h.cmd('XYZZY')
        self.assertTrue(h.closed)

    # KOORDINATION>TESTWACHE-71 (BBS-133, security line): in AUTHORIZATION only a successful login resets the error
    # count - CAPA or another good command before it does not; in TRANSACTION it stays 'in a row'
    def test_errors_in_authorization_count_across_good_commands(self):
        """ 3.4: AUTHORIZATION - CAPA between the errors does not reset: ERRORS_END errors in all end it """
        h = self.w.session()
        for i in range(F.ERRORS_END - 1):
            h.cmd('XYZZY')
            self.assertTrue(h.cmd('CAPA')[0].startswith(b'+OK'))
            self.assertFalse(h.closed, f'closed after {i + 1} errors')
        h.cmd('XYZZY')
        self.assertTrue(h.closed)

    def test_errors_in_authorization_below_limit_stay(self):
        """ Gegenprobe AUTHORIZATION: ERRORS_END - 1 errors with CAPA between - still open """
        h = self.w.session()
        for _ in range(F.ERRORS_END - 1):
            h.cmd('XYZZY')
            h.cmd('CAPA')
        self.assertFalse(h.closed)
        self.assertTrue(h.cmd('CAPA')[0].startswith(b'+OK'))

    def test_errors_in_transaction_not_in_a_row_do_not_end(self):
        """ 3.4: TRANSACTION - 'in a row': a good command between resets the count """
        self.mails(1)
        h = self.login()
        for _ in range(3):
            for _ in range(F.ERRORS_END - 1):
                h.cmd('XYZZY')
            self.assertTrue(h.cmd('NOOP')[0].startswith(b'+OK'))
        self.assertFalse(h.closed)
        self.assertEqual(h.state, 'TRANSACTION')

    def test_errors_in_transaction_in_a_row_end(self):
        """ Gegenprobe TRANSACTION: ERRORS_END errors in a row end it """
        self.mails(1)
        h = self.login()
        for _ in range(F.ERRORS_END):
            h.cmd('XYZZY')
        self.assertTrue(h.closed)

    def test_quit_in_authorization(self):
        """ 3.5: QUIT in AUTHORIZATION: just +OK and close """
        h = self.w.session()
        reply = h.cmd('QUIT')
        self.assertEqual(len(reply), 1)
        self.assertTrue(reply[0].startswith(b'+OK'))
        self.assertTrue(h.closed)

    def test_pass_without_user(self):
        """ 3.2: PASS before USER -> -ERR, never TRANSACTION """
        self.mails(1)
        h = self.w.session()
        reply = h.cmd('PASS ' + F.USER_PW) + h.tick(F.PASS_DELAY + 0.05)
        self.assertTrue(reply and reply[0].startswith(b'-ERR'), reply)
        self.assertNeverTransaction(h, reply)

    def test_user_twice_in_transaction_refused(self):
        """ 4: USER/PASS/STLS only in AUTHORIZATION """
        self.mails(1)
        h = self.login()
        for cmd in ('USER ' + F.USER2, 'STLS'):
            reply = h.cmd(cmd)
            self.assertTrue(reply[0].startswith(b'-ERR'), (cmd, reply))
        reply = h.cmd('PASS x') + h.tick(F.PASS_DELAY + 0.05)
        self.assertTrue(reply[0].startswith(b'-ERR'), reply)
        self.assertEqual(h.state, 'TRANSACTION')


@unittest.skipUnless(F.SESSION_BUILT, F.SKIP_TEXT)
class TransactionCommandTest(F.WorldCase):
    def setUp(self):
        super().setUp()
        self.bids = self.mails(3)
        self.h = self.login()

    def test_login_answer_counts_messages(self):
        """ 3.2: '+OK 3 messages' """
        h2 = self.w.session()
        self.h.lost()
        self.assertEqual(F.user_pass(h2)[-1], b'+OK 3 messages')

    def test_stat(self):
        """ 3.4: STAT '+OK n size' """
        reply = self.h.cmd('STAT')
        self.assertEqual(len(reply), 1)
        parts = reply[0].split()
        self.assertEqual(parts[0], b'+OK')
        self.assertEqual(parts[1], b'3')
        self.assertGreater(int(parts[2]), 0)

    def test_list_all_and_one(self):
        """ 3.4: LIST [n]; numbers 1..n by MSGID ascending (3.3) """
        _first, body = F.multi(self.h, 'LIST')
        self.assertEqual([line.split()[0] for line in body], [b'1', b'2', b'3'])
        one = self.h.cmd('LIST 2')
        self.assertEqual(one[0].split()[:2], [b'+OK', b'2'])
        self.assertEqual(one[0].split()[2], body[1].split()[1])

    def test_list_bad_numbers(self):
        """ 3.4 / RFC 1939: no such message -> -ERR """
        for arg in ('0', '4', '-1', 'x', '99999999999999999999'):
            self.assertTrue(self.h.cmd('LIST ' + arg)[0].startswith(b'-ERR'), arg)
            self.h.cmd('NOOP')       # not 5 errors in a row

    def test_uidl(self):
        """ 3.3 / 3.4: UIDL = BID """
        _first, body = F.multi(self.h, 'UIDL')
        self.assertEqual([line.split()[1].decode() for line in body], self.bids)
        self.assertEqual(self.h.cmd('UIDL 3')[0], b'+OK 3 ' + self.bids[2].encode())

    def test_noop_rset(self):
        """ 3.4: NOOP / RSET +OK """
        self.assertTrue(self.h.cmd('NOOP')[0].startswith(b'+OK'))
        self.assertTrue(self.h.cmd('RSET')[0].startswith(b'+OK'))

    def test_dele_hides_message_in_session(self):
        """ 3.4: DELE marks; STAT without marked; LIST/RETR of it -> -ERR (RFC 1939) """
        self.assertTrue(self.h.cmd('DELE 2')[0].startswith(b'+OK'))
        self.assertEqual(self.h.cmd('STAT')[0].split()[1], b'2')
        self.assertTrue(self.h.cmd('LIST 2')[0].startswith(b'-ERR'))
        self.assertTrue(self.h.cmd('RETR 2')[0].startswith(b'-ERR'))
        self.assertTrue(self.h.cmd('DELE 2')[0].startswith(b'-ERR'))
        _first, body = F.multi(self.h, 'LIST')
        self.assertEqual([line.split()[0] for line in body], [b'1', b'3'])

    def test_top_limits(self):
        """ 3.4: TOP n k, k <= 10000 """
        first, _body = F.multi(self.h, 'TOP 1 0')
        self.assertTrue(first.startswith(b'+OK'))
        self.assertTrue(self.h.cmd(f'TOP 1 {F.TOP_MAX_K + 1}')[0].startswith(b'-ERR'))
        self.assertTrue(self.h.cmd('TOP 1')[0].startswith(b'-ERR'))

    def test_quit_answer(self):
        """ 3.5: '+OK n deleted' and closed """
        self.h.cmd('DELE 1')
        reply = self.h.cmd('QUIT')
        self.assertEqual(reply[0].split()[:3], [b'+OK', b'1', b'deleted'])
        self.assertTrue(self.h.closed)

    def test_pipelining_in_order(self):
        """ 3.4 PIPELINING: commands in one packet answered in order """
        reply = self.h.feed(b'NOOP\r\nSTAT\r\nUIDL 1\r\n')
        self.assertTrue(reply[0].startswith(b'+OK'))
        self.assertEqual(reply[1].split()[1], b'3')
        self.assertEqual(reply[2], b'+OK 1 ' + self.bids[0].encode())

    def test_bare_lf_accepted(self):
        """ 2.2: a bare LF is accepted as line end """
        self.assertTrue(self.h.feed(b'NOOP\n')[0].startswith(b'+OK'))

    def test_line_in_pieces(self):
        """ 2.2: a command line may arrive in several TCP pieces """
        self.assertEqual(self.h.feed(b'ST'), [])
        self.assertTrue(self.h.feed(b'AT\r\n')[0].startswith(b'+OK 3 '))


if __name__ == '__main__':
    unittest.main()
