import cli  # noqa: F401
"""DEV-Telnet T1: telnet codec, credentials, login dialog, access log (no PoPT start, no sockets)."""
import os
import shutil
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from ax25.ax25_ports.telnet import telnet_auth as auth
from ax25.ax25_ports.telnet.access_log import TelnetAccessLog, format_entry
from ax25.ax25_ports.telnet.telnet_login import LoginMachine, CALL, PASSWORD, AUTH_WAIT, DONE, CLOSED, \
    normalize_call, simple_call_check
from ax25.ax25_ports.telnet.telnet_proto import TelnetDecoder, LineEditor, encode_output, IAC, WILL, WONT, DO, \
    DONT, SB, SE, OPT_ECHO, OPT_SGA, NOP


class TestTelnetDecoder(unittest.TestCase):
    def test_raw_client_passes_through(self):
        dec = TelnetDecoder()
        self.assertEqual(dec.feed(b'MD2SAW\r\n'), (b'MD2SAW\r\n', b''))
        self.assertFalse(dec.seen_iac)

    def test_options_refused_once(self):
        dec = TelnetDecoder()
        data, answer = dec.feed(bytes((IAC, DO, 24, IAC, WILL, 31)) + b'A')
        self.assertEqual(data, b'A')
        self.assertEqual(answer, bytes((IAC, WONT, 24, IAC, DONT, 31)))
        # same request again: no answer (no negotiation loop)
        self.assertEqual(dec.feed(bytes((IAC, DO, 24)))[1], b'')
        self.assertTrue(dec.seen_iac)

    def test_offered_echo_accepted(self):
        dec = TelnetDecoder()
        dec.offer(OPT_ECHO, True)
        self.assertEqual(dec.feed(bytes((IAC, DO, OPT_ECHO)))[1], b'')
        dec.offer(OPT_ECHO, False)
        # the client acknowledges our WONT with DONT: no answer (no negotiation loop)
        self.assertEqual(dec.feed(bytes((IAC, DONT, OPT_ECHO)))[1], b'')
        # an option never offered is refused
        self.assertEqual(dec.feed(bytes((IAC, DO, 5)))[1], bytes((IAC, WONT, 5)))

    def test_escaped_iac_and_split_sequences(self):
        dec = TelnetDecoder()
        out = b''
        for byte in bytes((IAC, IAC, 65, IAC, SB, 24, 1, 2, IAC, SE, 66, IAC, NOP, 67)):
            out += dec.feed(bytes((byte,)))[0]
        self.assertEqual(out, b'\xffABC')

    def test_long_subnegotiation_dropped_never_raises(self):
        dec = TelnetDecoder()
        data, _ = dec.feed(bytes((IAC, SB)) + b'x' * 2000 + b'Z')
        self.assertEqual(data, b'')                      # dropped up to its IAC SE (hardening)
        data, _ = dec.feed(bytes((IAC, IAC, IAC, SE)) + b'Z')
        self.assertEqual(data, b'Z')
        dec.feed(bytes(range(256)) * 4)       # garbage: no exception


class TestLineEditor(unittest.TestCase):
    def test_line_ends(self):
        ed = LineEditor()
        self.assertEqual(ed.feed(b'a\r\nb\r\x00c\nd\r'), [b'a', b'b', b'c', b'd'])
        # LF of a CR LF in the next chunk does not make an empty line
        self.assertEqual(ed.feed(b'\nE\r'), [b'E'])
        self.assertEqual(ed.feed(b'\n\n'), [b''])

    def test_backspace_and_limit(self):
        ed = LineEditor(max_len=5)
        self.assertEqual(ed.feed(b'abx\x08c\x7fd\r'), [b'abd'])
        self.assertEqual(ed.feed(b'1234567'), [])          # cut at 5, the rest dropped up to the line end
        self.assertEqual(ed.pending, b'12345')
        self.assertEqual(ed.feed(b'89\rok\r'), [b'12345', b'ok'])

    def test_encode_output(self):
        self.assertEqual(encode_output(b'a\rb\r\nc\nd\xff'), b'a\r\nb\r\nc\r\nd\xff\xff')
        self.assertEqual(encode_output(b''), b'')


class TestCredentials(unittest.TestCase):
    def test_hash_and_verify(self):
        stored = auth.hash_password('geheim123', iterations=2000)
        self.assertTrue(stored.startswith('pbkdf2_sha256$2000$'))
        self.assertTrue(auth.verify_password('geheim123', stored))
        self.assertFalse(auth.verify_password('geheim124', stored))
        self.assertNotEqual(stored, auth.hash_password('geheim123', iterations=2000))   # salt

    def test_invalid_entries(self):
        for stored in (None, '', 'geheim', 'md5$1$x$y', 'pbkdf2_sha256$x$AA==$AA==',
                       'pbkdf2_sha256$10$AA==$' + 'A' * 44):
            self.assertFalse(auth.verify_password('geheim', stored), stored)
        self.assertFalse(auth.verify_password(None, auth.hash_password('x' * 8, iterations=2000)))

    def test_rules(self):
        self.assertEqual(auth.check_password_rules('abcdef'), '')
        self.assertEqual(auth.check_password_rules(''), 'tn_pw_empty')
        self.assertEqual(auth.check_password_rules('abc'), 'tn_pw_short')
        self.assertEqual(auth.check_password_rules('abc\tdef'), 'tn_pw_ctrl')
        self.assertEqual(auth.check_password_rules(' abcdef'), 'tn_pw_space')
        self.assertEqual(auth.normalize_access('call'), 'call')
        self.assertEqual(auth.normalize_access('x'), 'off')


class TestLoginMachine(unittest.TestCase):
    def machine(self, **cfg):
        needs = cfg.pop('needs', lambda call: call != 'MD1CAL')
        return LoginMachine(cfg, needs_password=needs, decoder=TelnetDecoder())

    def test_call_check(self):
        self.assertEqual(normalize_call(' md2saw-0 '), 'MD2SAW')
        for call in ('MD2SAW', 'MD1ABC-15', 'MD1'):
            self.assertTrue(simple_call_check(call), call)
        for call in ('ABCDEF', 'MD1ABC-16', 'DL1ABCDE', 'DL-1', 'DÖ1AB', ''):
            self.assertFalse(simple_call_check(call), call)
        # E12.65: a '-' needs an SSID, the call is the one sent on air (no '-05', no '-0' left after normalize)
        for call in ('MD3USR-', 'MD3USR--1', 'MD3USR-05', 'MD3USR-00', 'MD3USR-٣', 'MD3USR-1-2', 'MD3USR-0'):
            self.assertFalse(simple_call_check(call), call)
        self.assertTrue(simple_call_check(normalize_call('md3usr-0')))

    def test_empty_ssid_refused_at_the_login(self):
        """ E12.65: 'MD3USR-' is refused like any bad call (no login_ok, a failed attempt) and every call the
            login takes can be encoded into an AX.25 frame """
        from ax25.ax25_l2.ax25dec_enc import Call
        m = self.machine()
        m.start(0)
        out = m.on_line(b'MD3USR-\r\n', 1)
        self.assertIn(b'Invalid callsign.', out)
        self.assertEqual([e[2] for e in m.pop_events()], ['bad_call'])
        self.assertIsNone(m.auth_request)
        for call in ('MD3USR', 'MD3USR-1', 'MD3USR-15', 'MD1'):
            self.assertTrue(simple_call_check(call), call)
            enc = Call(call)
            enc.enc_call()                                  # raises AX25EncodingERROR for an unsendable call
        bad = Call('MD3USR-')
        with self.assertRaises(Exception):                  # counter-check: the call of E12.65 cannot be sent
            bad.enc_call()

    def test_password_login(self):
        m = self.machine(banner='Welcome')
        self.assertEqual(m.start(0), b'Welcome\r\nCall: ')
        self.assertEqual(m.on_line(b'md2saw', 1), b'Password: ')
        self.assertEqual(m.state, PASSWORD)
        self.assertEqual(m.on_line(b'geheim', 2), b'')
        self.assertEqual((m.state, m.auth_request), (AUTH_WAIT, ('MD2SAW', 'geheim')))
        m.on_line(b'?', 2)                          # typed ahead -> queued for the CLI
        self.assertEqual(m.auth_result(True, 'password', 3), b'')
        self.assertEqual((m.state, m.call, m.queued_lines), (DONE, 'MD2SAW', [b'?']))
        self.assertEqual(m.pop_events(), [('login_ok', 'MD2SAW', 'password')])

    def test_call_only_login(self):
        m = self.machine()
        m.start(0)
        self.assertEqual(m.on_line(b'MD1CAL', 1), b'')
        self.assertEqual(m.auth_request, ('MD1CAL', None))
        m.auth_result(True, 'call')
        self.assertEqual(m.state, DONE)

    def test_failures_and_close(self):
        m = self.machine(max_attempts=3)
        m.start(0)
        self.assertIn(b'Invalid callsign', m.on_line(b'HELLO', 1))
        m.on_line(b'MD2SAW', 1)
        m.on_line(b'x', 1)
        out = m.auth_result(False, 'bad_pw')
        self.assertEqual(out, b'Login incorrect.\r\nCall: ')
        m.on_line(b'MD2SAW', 2)
        m.on_line(b'y', 2)
        out = m.auth_result(False, 'unknown')
        self.assertEqual(m.state, CLOSED)
        self.assertEqual(m.close_reason, 'attempts')
        self.assertIn(b'Too many', out)
        self.assertEqual([e[2] for e in m.pop_events()], ['bad_call', 'bad_pw', 'unknown'])
        self.assertEqual(m.on_line(b'more', 3), b'')

    def test_timeout(self):
        m = self.machine(login_timeout=10)
        m.start(100)
        self.assertEqual(m.tick(105), b'')
        self.assertIn(b'timeout', m.tick(111))
        self.assertEqual((m.state, m.close_reason), (CLOSED, 'timeout'))

    def test_echo_off(self):
        dec = TelnetDecoder()
        m = LoginMachine({'echo_off': True}, decoder=dec)
        m.start(0)
        out = m.on_line(b'MD2SAW', 0)
        self.assertTrue(out.startswith(bytes((IAC, WILL, OPT_ECHO, IAC, WILL, OPT_SGA))))
        self.assertEqual(dec.feed(bytes((IAC, DO, OPT_ECHO)))[1], b'')     # accepted, no answer
        out = m.on_line(b'pw', 0)
        self.assertEqual(out, bytes((IAC, WONT, OPT_ECHO, IAC, WONT, OPT_SGA)) + b'\r\n')     # CORE-323
        self.assertEqual(m.state, AUTH_WAIT)

    def test_empty_call_reprompts(self):
        m = self.machine()
        m.start(0)
        self.assertEqual(m.on_line(b'', 0), b'Call: ')
        self.assertEqual(m.state, CALL)
        self.assertEqual(m.attempts, 0)


class TestUserDBFields(unittest.TestCase):
    def test_client_defaults_private_and_roundtrip(self):
        from UserDB.UserDBmain import Client, UserDB
        from cfg.cfg_fnc import cleanup_obj_dict, set_obj_att_fm_dict
        entry = Client()
        self.assertEqual((entry.telnet_access, entry.telnet_pw_hash, entry.telnet_pw_set), ('', None, ''))
        private = UserDB.__new__(UserDB)
        UserDB.__init__(private)
        for key in ('telnet_access', 'telnet_pw_hash', 'telnet_pw_set'):
            self.assertIn(key, private.not_public_vars)
        self.assertEqual(auth.apply_password(entry, 'abc'), 'tn_pw_short')
        self.assertEqual(auth.apply_password(entry, 'geheim1', '18.12.26', iterations=1000), '')
        auth.set_access(entry, 'password')
        dumped = cleanup_obj_dict({'MD2SAW': entry})
        loaded = set_obj_att_fm_dict(new_obj=Client(), input_obj=dumped['MD2SAW'])
        self.assertTrue(auth.verify_password('geheim1', loaded.telnet_pw_hash))
        self.assertEqual(auth.access_state(loaded),
                         dict(mode='password', pw_set=True, pw_date='18.12.26', usable=True, blocked=False))
        loaded.blocked = True
        self.assertFalse(auth.access_state(loaded)['usable'])
        auth.clear_password(loaded)
        self.assertEqual((loaded.telnet_access, loaded.telnet_pw_hash), ('off', None))
        self.assertFalse(auth.access_state(None)['usable'])
        call_only = Client()
        auth.set_access(call_only, 'call')
        self.assertTrue(auth.access_state(call_only)['usable'])


class TestAccessLog(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix='popt_tn_')
        self.now = [time.mktime((2026, 12, 18, 12, 0, 0, 0, 0, -1))]
        self.log = TelnetAccessLog(self.dir, retention_days=30, clock=lambda: self.now[0], live_max=5)

    def tearDown(self):
        self.log.stop()
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_live_and_files(self):
        self.log.log('connect', 3, '192.0.2.1')
        self.log.log('login_ok', 3, '192.0.2.1', 'MD2SAW-2', mode='password')
        self.log.log('logout', 3, '192.0.2.1', 'MD2SAW-2', dur=12, rx=5, tx=900, by='client')
        self.assertEqual(len(self.log.recent(10)), 3)
        self.assertEqual(len(self.log.recent(10, match='MD2SAW')), 2)
        self.assertEqual(len(self.log.recent(10, match='192.0.2')), 3)
        self.assertEqual(len(self.log.recent(10, kinds=('logout',))), 1)
        for _ in range(10):
            self.log.log('connect', 3, '192.0.2.9')
        self.assertEqual(len(self.log.recent(0)), 5)                 # bounded
        self.log.stop()
        files = os.listdir(self.dir)
        self.assertEqual(files, ['access-2026-12.jsonl'])
        loaded = self.log.load(self.now[0] - 10)
        self.assertEqual(len(loaded), 13)
        self.assertIn('900', format_entry(loaded[2]))
        self.assertNotIn('192.0.2.1', format_entry(loaded[2], show_ip=False))

    def test_daily_limit_for_noise(self):
        """T5: scanners / locked IPs cannot fill the disk: per IP and day only NOISY_PER_IP_DAY entries of
        connect/rejected/login_fail, then one 'limit_log' note; logins/logouts always; new day -> again."""
        from ax25.ax25_ports.telnet import access_log
        with patch.object(access_log, 'NOISY_PER_IP_DAY', 3), patch.object(access_log, 'NOISY_PER_DAY', 5):
            for _ in range(10):
                self.log.log('rejected', 3, '192.0.2.66', reason='locked')
            self.log.log('login_ok', 3, '192.0.2.66', 'MD2SAW-2', mode='password')
            for ip in ('192.0.2.1', '192.0.2.2', '192.0.2.3'):
                self.log.log('connect', 3, ip)
            self.log.stop()
            loaded = self.log.load(self.now[0] - 10)
            kinds = [(e['ip'], e['k'], (e.get('d') or {}).get('reason')) for e in loaded]
            self.assertEqual(kinds[:5], [('192.0.2.66', 'rejected', 'locked')] * 3 +
                             [('192.0.2.66', 'rejected', 'limit_log'), ('192.0.2.66', 'login_ok', None)])
            # all IPs together: 5 + one note, then nothing
            self.assertEqual(kinds[5:], [('192.0.2.1', 'connect', None), ('192.0.2.2', 'rejected', 'limit_log')])
            self.now[0] += 86400
            self.assertIsNotNone(self.log.log('rejected', 3, '192.0.2.66', reason='locked'))

    def test_retention(self):
        old = os.path.join(self.dir, 'access-2026-10.jsonl')
        with open(old, 'w') as file:
            file.write('{}\n')
        self.log.log('connect', 1, '192.0.2.1')
        self.log.stop()
        self.assertFalse(os.path.exists(old))
        self.assertTrue(os.path.exists(os.path.join(self.dir, 'access-2026-12.jsonl')))

    def test_retention_when_writer_is_slow(self):
        # Under load stop() can time out while the writer still holds the entries: the old file
        # must be pruned anyway (flaky test_retention, KOORDINATION>TELNET-12).
        old = os.path.join(self.dir, 'access-2026-10.jsonl')
        with open(old, 'w') as file:
            file.write('{}\n')
        taken, release = threading.Event(), threading.Event()

        def busy_writer():
            self.log._q.get()       # the entry is taken, but not written yet
            taken.set()
            release.wait(5)
        self.log._writer = busy_writer
        try:
            self.log.log('connect', 1, '192.0.2.1')
            self.assertTrue(taken.wait(5))
            self.log.stop(timeout=0.05)
            self.assertFalse(os.path.exists(old))
        finally:
            release.set()


if __name__ == '__main__':
    unittest.main()
