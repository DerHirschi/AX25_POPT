"""
POP3 server of the PoPT BBS (spec pop3_spec 621689c74): line limits (2.2), idle timeouts (5), PIPELINING (3.4),
STLS (4, 6.11, RFC 2595) incl. the command injection test and the key file mode (273 S4).
Pop3Session without a socket; the TLS handshake itself is only in the integration test. Skipped until R57.
"""
import contextlib
import os
import unittest

from tests import pop3_spec_fakes as F


@unittest.skipUnless(F.SESSION_BUILT, F.SKIP_TEXT)
class LineLimitTest(F.WorldCase):
    def test_255_bytes_ok_256_too_long(self):
        """ item 16, 2.2: max 255 bytes incl. CRLF; 256 -> '-ERR [SYS/PERM] line too long' """
        h = self.w.session()
        ok = b'NOOP ' + b'a' * (F.MAX_LINE - 2 - 5)                # 255 with CRLF
        self.assertEqual(len(ok) + 2, F.MAX_LINE)
        self.assertNotEqual(h.feed(ok + F.CRLF), [F.LINE_TOO_LONG])
        long = b'NOOP ' + b'a' * (F.MAX_LINE - 1 - 5)              # 256 with CRLF
        self.assertEqual(h.feed(long + F.CRLF), [F.LINE_TOO_LONG])
        self.assertFalse(h.closed)

    def test_rest_of_long_line_dropped(self):
        """ 2.2: the rest of the line up to the next LF is dropped (no command from the tail) """
        h = self.w.session()
        reply = h.feed(b'X' * 300 + b'QUIT\r\n')
        self.assertEqual(reply, [F.LINE_TOO_LONG])
        self.assertFalse(h.closed)
        self.assertTrue(h.cmd('CAPA')[0].startswith(b'+OK'))

    def test_long_line_in_pieces(self):
        """ 2.2: a long line in several pieces counts as one line """
        h = self.w.session()
        out = []
        for _ in range(4):
            out += h.feed(b'Y' * 100)
        out += h.feed(b'\r\n')
        self.assertEqual(out, [F.LINE_TOO_LONG])

    def test_three_long_lines_end_session(self):
        """ item 16, 2.2: three long lines in a row end the session """
        h = self.w.session()
        h.feed(b'Z' * 400 + F.CRLF)
        h.feed(b'Z' * 400 + F.CRLF)
        self.assertFalse(h.closed)
        h.feed(b'Z' * 400 + F.CRLF)
        self.assertTrue(h.closed)

    def test_long_lines_not_in_a_row(self):
        """ 2.2: 'in a row' - a normal line between resets """
        h = self.w.session()
        for _ in range(3):
            h.feed(b'Z' * 400 + F.CRLF)
            h.feed(b'Z' * 400 + F.CRLF)
            h.cmd('CAPA')
        self.assertFalse(h.closed)

    def test_bare_cr_is_no_line_end(self):
        """ item 16, 2.2: a bare CR is not a line end """
        h = self.w.session()
        self.assertEqual(h.feed(b'CAPA\r'), [])
        reply = h.feed(b'NOOP\r\n')
        self.assertFalse(any(line.startswith(b'+OK') and b'Capability' in line for line in reply))
        self.assertTrue(reply and reply[0].startswith(b'-ERR'), reply)

    def test_non_ascii_in_command(self):
        """ item 16, 2.2: bytes >= 0x80 outside the PASS argument -> -ERR """
        h = self.w.session()
        self.assertTrue(h.feed('USER MD1XYZä\r\n'.encode('utf-8'))[0].startswith(b'-ERR'))
        self.assertTrue(h.feed('CÄPA\r\n'.encode('utf-8'))[0].startswith(b'-ERR'))
        self.assertFalse(h.closed)

    def test_nul_in_command(self):
        """ 2.2: commands are ASCII - a NUL never reaches a command """
        h = self.w.session()
        self.assertTrue(h.feed(b'CA\x00PA\r\n')[0].startswith(b'-ERR'))

    def test_argument_max_40(self):
        """ 2.2 (RFC 2449): argument max 40 chars """
        self.mails(1)
        h = self.login()
        self.assertTrue(h.cmd('LIST ' + '1' * 41)[0].startswith(b'-ERR'))
        self.assertFalse(h.closed)


@unittest.skipUnless(F.SESSION_BUILT, F.SKIP_TEXT)
class TimeoutTest(F.WorldCase):
    def test_idle_authorization(self):
        """ 5: idle timeout AUTHORIZATION 60 s -> close """
        h = self.w.session()
        h.tick(self.w.cfg['idle_auth'] - 2)
        self.assertFalse(h.closed)
        h.tick(5)
        self.assertTrue(h.closed)

    def test_idle_auth_config(self):
        """ 5 / 9: idle_auth from the config (range 10-600) """
        self.w.cfg['idle_auth'] = 10
        h = self.w.session()
        h.tick(12)
        self.assertTrue(h.closed)

    def test_idle_transaction_minimum(self):
        """ 5: TRANSACTION idle 600 s (RFC 1939 minimum 10 min) - open after 9 min """
        self.mails(1)
        h = self.login()
        h.tick(540)
        self.assertFalse(h.closed)

    def test_no_login_reported_as_tcp_connect(self):
        """ item 43, 3.2.6 (273 S5): no login within the AUTHORIZATION timeout -> tcp_connect reason 'no_login' """
        h = self.w.session()
        h.cmd('CAPA')
        h.tick(self.w.cfg['idle_auth'] + 5)
        self.assertTrue(h.closed)
        reps = [r for r in self.w.sec.reports_of('tcp_connect') if r.get('reason') == 'no_login']
        self.assertEqual(len(reps), 1)
        self.assertEqual(reps[0]['service'], 'pop3')
        self.assertEqual(reps[0]['ip'], F.LOCAL_IP)

    # KOORDINATION>TESTWACHE-68 (SECURITY>BBS-56): a USER line that is no call and a session without PASS are
    # reported as decode_error (reason bad_user / no_pass), not protocol_garbage; the mail-server line of the
    # security system (core/security/lines.py) carries decode_error
    GARBAGE = 'decode_error'

    def _garbage(self, reason=None):
        reps = self.w.sec.reports_of(self.GARBAGE, 'pop3')
        return [r for r in reps if reason is None or r.get('reason') == reason]

    def test_user_garbage_reported(self):
        """ item 43, 3.2.6: USER with a 255-byte line (no valid call) -> decode_error 'bad_user' for the address """
        h = self.w.session()
        line = b'USER ' + b'A' * (F.MAX_LINE - 2 - 5)
        h.feed(line + F.CRLF)
        garbage = self._garbage()
        self.assertEqual(len(garbage), 1, self.w.sec.reports)
        self.assertEqual(garbage[0].get('reason'), 'bad_user')
        self.assertEqual(garbage[0]['ip'], F.LOCAL_IP)
        self.assertEqual(self.w.sec.reports_of('protocol_garbage'), [])

    def test_user_bad_chars_reported(self):
        """ 3.2.1/3.2.6: wrong characters or empty -> decode_error 'bad_user', once per session """
        for arg in ('MD1/XYZ', '', 'MD1XYZ;DROP', 'A' * 13):
            h = self.w.session()
            h.cmd(('USER ' + arg).rstrip())
            h.lost()
        self.assertEqual(len(self._garbage('bad_user')), 4, self.w.sec.reports)
        self.assertEqual(len(self._garbage()), 4, self.w.sec.reports)      # no extra no_pass for the same session
        self.assertTrue(all(r['ip'] == F.LOCAL_IP for r in self._garbage()))

    def test_end_before_pass_reported(self):
        """ item 43, 3.2.6: a session that ends before PASS -> decode_error 'no_pass' """
        h = self.w.session()
        h.cmd('USER ' + F.USER)
        h.lost()
        garbage = self._garbage()
        self.assertEqual(len(garbage), 1, self.w.sec.reports)
        self.assertEqual(garbage[0].get('reason'), 'no_pass')
        self.assertEqual(garbage[0]['ip'], F.LOCAL_IP)

    def test_good_login_no_garbage(self):
        """ 3.2.6 Gegenprobe: a normal login and QUIT are no garbage """
        self.mails(1)
        h = self.login()
        h.cmd('QUIT')
        self.assertEqual(self.w.sec.reports_of(self.GARBAGE), [])
        self.assertEqual(self.w.sec.reports_of('protocol_garbage'), [])


@unittest.skipUnless(F.SESSION_BUILT, F.SKIP_TEXT)
class PipelineTest(F.WorldCase):
    def test_many_pipelined_answered_in_order(self):
        """ 3.4 PIPELINING: 40 commands in one packet are all answered, in order (read ahead max 16) """
        self.mails(2)
        h = self.login()
        data = b''.join(b'UIDL %d\r\n' % (1 + i % 2) for i in range(40))
        reply = h.feed(data)
        reply += h.tick(0.5)
        self.assertEqual(len(reply), 40)
        for i, line in enumerate(reply):
            self.assertTrue(line.startswith(b'+OK %d ' % (1 + i % 2)), (i, line))


class _TlsCase(F.WorldCase):
    key_mode = 0o600

    def setUp(self):
        super().setUp()
        if not F.tls_tool_available():
            self.skipTest('no openssl / cryptography for a test certificate')
        files = F.make_tls_files(self.w.tmpdir(), key_mode=self.key_mode)
        if files is None:
            self.skipTest('test certificate could not be made')
        self.cert, self.key = files
        self.w.cfg['tls_cert'], self.w.cfg['tls_key'] = self.cert, self.key

    def capa(self, h):
        return F.multi(h, 'CAPA')[1]


@unittest.skipUnless(F.SESSION_BUILT, F.SKIP_TEXT)
class StlsTest(_TlsCase):
    def test_stls_offered(self):
        """ item 1/39, 3.1: STLS in CAPA if TLS is configured (key 0600) and not active yet """
        h = self.w.session()
        self.assertIn(b'STLS', self.capa(h))

    def test_stls_then_capa(self):
        """ item 17, 4 (RFC 2595): +OK, handshake, AUTHORIZATION again; CAPA after TLS without STLS """
        h = self.w.session(ip=F.FOREIGN_IP)
        self.assertNotIn(b'USER', self.capa(h))
        reply = h.cmd('STLS')
        self.assertEqual(len(reply), 1)
        self.assertTrue(reply[0].startswith(b'+OK'))
        self.assertEqual(h.tls_requests, 1)
        h.tls_done()
        self.assertEqual(h.state, 'AUTHORIZATION')
        capa = self.capa(h)
        self.assertNotIn(b'STLS', capa)
        self.assertIn(b'USER', capa)                        # protected now, also for a non-local address

    def test_login_after_stls_non_local(self):
        """ 6.11: clients that sent STLS are always protected - login without allow_plain """
        self.mails(1)
        h = self.w.session(ip=F.FOREIGN_IP)
        h.cmd('STLS')
        h.tls_done()
        self.assertEqual(F.user_pass(h)[-1][:3], b'+OK')

    def test_second_stls(self):
        """ item 17, 4: a second STLS -> -ERR """
        h = self.w.session()
        h.cmd('STLS')
        h.tls_done()
        self.assertTrue(h.cmd('STLS')[0].startswith(b'-ERR'))
        self.assertEqual(h.tls_requests, 1)

    def test_stls_after_user(self):
        """ 4: STLS only before USER """
        h = self.w.session()
        h.cmd('USER ' + F.USER)
        self.assertTrue(h.cmd('STLS')[0].startswith(b'-ERR'))
        self.assertEqual(h.tls_requests, 0)

    def test_pipelined_input_after_stls_dropped(self):
        """ item 17, 4 (CVE-2011-0411 class): USER/PASS behind STLS in the same packet are dropped """
        self.mails(1)
        with contextlib.ExitStack() as stack:
            verify = F.patch_verify(stack)
            h = self.w.session(ip=F.FOREIGN_IP)
            reply = h.feed(b'STLS\r\nUSER ' + F.USER.encode() + b'\r\nPASS ' + F.USER_PW.encode() + b'\r\n')
            self.assertEqual(len(reply), 1, reply)
            self.assertTrue(reply[0].startswith(b'+OK'))
            after = h.tls_done() + h.tick(F.PASS_DELAY + 0.1)
            self.assertEqual(after, [])
            verify.assert_not_called()
            self.assertNotEqual(h.state, 'TRANSACTION')
            reply = h.cmd('PASS ' + F.USER_PW) + h.tick(F.PASS_DELAY + 0.1)
            self.assertTrue(reply and reply[0].startswith(b'-ERR'), reply)     # no USER was taken
            self.assertNotEqual(h.state, 'TRANSACTION')

    def test_no_check_data_after_stls(self):
        """ 6.2: check_data once per session, not again after STLS """
        h = self.w.session()
        h.cmd('STLS')
        h.tls_done()
        h.cmd('CAPA')
        self.assertEqual(len(self.w.sec.calls_of('check_data')), 1)


@unittest.skipUnless(F.SESSION_BUILT, F.SKIP_TEXT)
class KeyModeTest(_TlsCase):
    key_mode = 0o644

    def test_readable_key_no_stls(self):
        """ item 39, 6.11 (273 S4): key readable by others -> no STLS in CAPA, STLS -> -ERR (fail closed) """
        if os.name == 'nt':
            self.skipTest('file modes')
        h = self.w.session()
        self.assertNotIn(b'STLS', self.capa(h))
        self.assertTrue(h.cmd('STLS')[0].startswith(b'-ERR'))
        self.assertEqual(h.tls_requests, 0)

    def test_0600_offered_again(self):
        """ item 39: with 0600 STLS is offered (a new server/context reads the key again) """
        os.chmod(self.key, 0o600)
        self.w._ctx = None
        h = self.w.session()
        self.assertIn(b'STLS', self.capa(h))

    def test_no_key_content_in_logs(self):
        """ item 39, 6.11: certificate and key contents never in logs or error texts ('TLS key not usable') """
        with open(self.key, 'rb') as fh:
            key_lines = [line.strip().decode('ascii', 'replace') for line in fh if len(line.strip()) > 20]
        with open(self.cert, 'rb') as fh:
            cert_lines = [line.strip().decode('ascii', 'replace') for line in fh if len(line.strip()) > 20]
        with F.LogCapture() as cap:
            self.w._ctx = None
            h = self.w.session()
            h.cmd('CAPA')
            h.cmd('STLS')
        for text in cap.texts():
            self.assertEqual(F.secrets_in(text, key_lines + cert_lines), [], text)
        for line in F.split_lines(bytes(h.raw)):
            self.assertEqual(F.secrets_in(line.decode('ascii', 'replace'), key_lines), [])

    def test_hint_key_mode(self):
        """ item 30/39, 6.6: hint mail_key_mode while the key is 0644, gone at 0600 """
        hints = F.setup_hints(self.w)
        self.assertIn(('mail_key_mode', 'pop3'), [(x.get('check'), x.get('obj')) for x in hints])
        os.chmod(self.key, 0o600)
        self.w._ctx = None
        hints = F.setup_hints(self.w)
        self.assertNotIn('mail_key_mode', [x.get('check') for x in hints])


if __name__ == '__main__':
    unittest.main()
