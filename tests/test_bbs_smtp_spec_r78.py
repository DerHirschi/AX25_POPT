"""Gap audit R78 C4 (doc/protokolle/bbs_smtp.md 2.1, 2.2, 4, 13.6): what the spec says and no test held yet -
BDAT / ETRN / TURN answer 502 5.5.1, the subject is cut to 79 characters with one INFO line, a MIME tree deeper than
DEPTH_MAX is refused with 554 5.6.0, the session ends after SESSION_MAX however busy it is, and the log shows MAIL
FROM / refused recipients only through safe_text (40 characters, no control characters). Invented calls MD<n>xxx."""
import logging
import unittest

import cli  # noqa: F401
from bbs.mail_server import mail_submit as ms
from bbs.mail_server import pop3_conn
from bbs.mail_server import smtp_session as ss
from tests.test_bbs_smtp_r70 import CALL, PW, Conn, b64, code, logged_in, say, send, world


class Commands(unittest.TestCase):
    def test_bdat_etrn_turn_502_after_auth(self):
        """ 2.1 table: BDAT, ETRN, TURN, others -> 502 5.5.1 """
        ctx, _b = world()
        s = logged_in(ctx)
        for line in ('BDAT 10 LAST', 'ETRN MD1BOX', 'TURN', 'XFOO bar'):
            with self.subTest(line):
                reply = say(s, line).data
                self.assertTrue(reply.startswith(b'502 5.5.1'), reply)
        self.assertEqual(code(say(s, 'NOOP')), b'250')                  # the session goes on

    def test_before_auth_530_or_502(self):
        """ 2.1 (R78, KOORDINATION>BBS-192): before AUTH MAIL/RCPT/DATA, EXPN, HELP, BDAT -> 530 5.7.0, any other
            command (ETRN, TURN, unknown) -> 502 5.5.1 """
        ctx, _b = world()
        s = ss.SmtpSession(ctx, '127.0.0.1')
        say(s, 'EHLO client.invalid')
        for line, want in (('BDAT 10 LAST', b'530 5.7.0'), ('EXPN list', b'530 5.7.0'), ('HELP', b'530 5.7.0'),
                           ('MAIL FROM:<x>', b'530 5.7.0'), ('ETRN MD1BOX', b'502 5.5.1'), ('TURN', b'502 5.5.1'),
                           ('XFOO bar', b'502 5.5.1')):
            with self.subTest(line):
                self.assertTrue(say(s, line).data.startswith(want), line)


def mail_with(subject: str = 'Hallo', depth: int = 1) -> bytes:
    """ a text mail inside depth-1 nested multipart parts: alternative around the text, mixed outside """
    body = b'Content-Type: text/plain; charset=utf-8\r\n\r\nZeile\r\n'
    for n in range(depth - 1):
        b = f'b{n}'.encode()
        kind = b'alternative' if n == 0 else b'mixed'
        body = (b'Content-Type: multipart/' + kind + b'; boundary="' + b + b'"\r\n\r\n--' + b + b'\r\n' + body
                + b'--' + b + b'--\r\n')
    return f'Subject: {subject}\r\n'.encode() + body


class Message(unittest.TestCase):
    def test_subject_cut_to_79_with_one_info_line(self):
        """ 4 / decided 5: longer than 79 characters -> cut to 79, one INFO line """
        ctx, bbs = world()
        s = logged_in(ctx)
        subject = 'S' * 70 + '0123456789ABCDEF'
        with self.assertLogs(level='INFO') as logs:
            reply = send(s, ['MD2ABC@MD2BBS'], mail_with(subject))
        self.assertEqual(code(reply), b'250', reply)
        self.assertEqual(bbs.sent[0][4], subject[:79])
        self.assertEqual(ms.SUBJECT_MAX, 79)
        self.assertEqual(len([line for line in logs.output if 'cut to 79' in line]), 1)

    def test_subject_of_79_stays(self):
        ctx, bbs = world()
        s = logged_in(ctx)
        send(s, ['MD2ABC@MD2BBS'], mail_with('x' * 79))
        self.assertEqual(bbs.sent[0][4], 'x' * 79)

    def test_too_deep_554_5_6_0(self):
        """ 2.2 / 13 no. 5: a MIME tree deeper than DEPTH_MAX -> 554 5.6.0, nothing stored """
        self.assertEqual(ms.DEPTH_MAX, 3)
        ms.parse_message(mail_with(depth=ms.DEPTH_MAX))                 # just inside: read
        with self.assertRaises(ms.Refused) as ref:
            ms.parse_message(mail_with(depth=ms.DEPTH_MAX + 1))
        self.assertEqual((ref.exception.code, ref.exception.status), ('554', '5.6.0'))
        ctx, bbs = world()
        reply = send(logged_in(ctx), ['MD2ABC@MD2BBS'], mail_with(depth=ms.DEPTH_MAX + 1))
        self.assertTrue(reply.data.startswith(b'554 5.6.0'), reply)
        self.assertEqual(bbs.sent, [])


class SessionMax(Conn):
    def test_busy_session_ends_after_session_max(self):
        """ 13.6 no. 6: SESSION_MAX (2 h of Pop3Conn) besides idle_trans; max_conn limits the rest """
        self.assertEqual(pop3_conn.SESSION_MAX, 2 * 3600.0)
        ctx, _b = world()
        c, out, _t = self.conn(ctx)
        c.feed(b'EHLO x\r\nAUTH PLAIN ' + b64(f'\0{CALL}\0{PW}').encode() + b'\r\n')
        self.run_timers()
        self.assertEqual(c.session.state, ss.TRANSACTION)
        t0 = c.started
        step = float(ctx.cfg['idle_trans']) / 2
        now = t0
        while now < t0 + pop3_conn.SESSION_MAX - step:
            now += step
            c.last = now                        # a command a minute: never idle
            c.tick(now)
            self.assertFalse(c.closed, now - t0)
        c.last = t0 + pop3_conn.SESSION_MAX
        c.tick(t0 + pop3_conn.SESSION_MAX + 1)
        self.assertTrue(c.closed)
        self.assertEqual(out[-1], ss.E_TIMEOUT)                         # SMTP's own line, not the POP3 one


class SafeText(unittest.TestCase):
    """ 4: log and events show EHLO host, MAIL FROM and refused recipients only through safe_text """
    LONG = 'MD9EVIL' + '\x1b[31m' + 'A' * 200 + '\x07INJECTED'

    def logs_of(self, *lines):
        ctx, _b = world()
        s = logged_in(ctx)
        with self.assertLogs(level='DEBUG') as logs:
            logging.getLogger().debug('marker')
            for line in lines:
                say(s, line)
        return logs.output

    def assert_clean(self, output):
        for line in output:
            self.assertNotIn('\x1b', line)
            self.assertNotIn('INJECTED', line)
            self.assertNotIn('A' * 41, line)

    def test_mail_from_differs(self):
        out = self.logs_of(f'MAIL FROM:<MD9EVIL{"A" * 200}INJECTED@MD1BOX>')    # control characters: 501 before
        self.assertTrue([line for line in out if 'differs' in line], out)
        self.assert_clean(out)

    def test_refused_rcpt(self):
        out = self.logs_of(f'MAIL FROM:<{CALL}@MD1BOX>', f'RCPT TO:<{self.LONG}@MD2BBS>')
        self.assert_clean(out)

    def test_ehlo_host(self):
        ctx, _b = world()
        s = ss.SmtpSession(ctx, '127.0.0.1')
        with self.assertLogs(level='DEBUG') as logs:
            logging.getLogger().debug('marker')
            say(s, 'EHLO ' + self.LONG)
        self.assert_clean(logs.output)


if __name__ == '__main__':
    unittest.main()
