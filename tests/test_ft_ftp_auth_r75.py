"""PRIO 145 (doc/protokolle/ftp_ipoax25.md §3): the one-time code login of the FTP server over radio -
RFC 6238 vectors, drift, every code only once, the brake, who may log in, one answer for every refusal."""
import json
import os
import shutil
import stat
import tempfile
import unittest
from unittest import mock

from ax25.ax25_ft.ftp import ftp_auth as A

RFC_SECRET = b'12345678901234567890'        # RFC 6238 Appendix B, SHA-1
SECRET = bytes(range(1, 21))


class Clock:
    def __init__(self, t):
        self.t = float(t)

    def __call__(self):
        return self.t


class TestRfc(unittest.TestCase):
    def test_rfc6238_vectors(self):
        for t, code in ((59, '94287082'), (1111111109, '07081804'), (1111111111, '14050471'),
                        (1234567890, '89005924'), (2000000000, '69279037'), (20000000000, '65353130')):
            with self.subTest(t=t):
                self.assertEqual(A.hotp(RFC_SECRET, A.step_of(t), 8), code)

    def test_six_digits_are_the_tail(self):
        self.assertEqual(A.hotp(RFC_SECRET, A.step_of(59)), '287082')

    def test_secret_text_and_line(self):
        self.assertEqual(A.secret_text(RFC_SECRET), 'GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ')
        line = A.otpauth_line(RFC_SECRET, 'MD1ABC')
        self.assertTrue(line.startswith('otpauth://totp/PoPT:MD1ABC?secret=GEZDG'))
        self.assertIn('digits=6', line)
        self.assertIn('period=30', line)


class Base(unittest.TestCase):
    T0 = 1_800_000_000

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='popt_ftp_auth_')
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.steps = os.path.join(self.tmp, 'steps.json')
        p = mock.patch.object(A, 'STEPS_FILE', self.steps)     # every CodeAuth of the test writes there
        p.start()
        self.addCleanup(p.stop)
        self.clock = Clock(self.T0)
        self.mono = Clock(1000)
        self.secrets = {'MD1ABC': SECRET}
        self.refused = {}
        self.auth = A.CodeAuth(secret_of=self.secrets.get, refused=lambda c: self.refused.get(c, False),
                               clock=self.clock, mono=self.mono)
        self.clock.t += 120         # past the start floor

    def code(self, delta_steps=0, secret=SECRET):
        return A.hotp(secret, A.step_of(self.clock.t) + delta_steps)


class TestLogin(Base):
    def test_right_code(self):
        self.assertEqual(self.auth.check('MD1ABC', self.code()), ('MD1ABC', ''))

    def test_ssid_and_case_give_the_base_call(self):
        self.assertEqual(self.auth.check('md1abc-7', self.code()), ('MD1ABC', ''))

    def test_drift_one_step(self):
        self.assertEqual(self.auth.check('MD1ABC', self.code(-1))[0], 'MD1ABC')
        self.clock.t += 90
        self.assertEqual(self.auth.check('MD1ABC', self.code(1))[0], 'MD1ABC')

    def test_two_steps_off_refused(self):
        self.assertEqual(self.auth.check('MD1ABC', self.code(-2)), ('', A.R_CODE))
        self.assertEqual(self.auth.check('MD1ABC', self.code(2)), ('', A.R_CODE))

    def test_wrong_secret(self):
        self.assertEqual(self.auth.check('MD1ABC', self.code(secret=RFC_SECRET)), ('', A.R_CODE))

    def test_no_secret(self):
        self.assertEqual(self.auth.check('MD2DEF', '123456'), ('', A.R_SECRET))

    def test_bad_call(self):
        self.assertEqual(self.auth.check('../x', self.code()), ('', A.R_CALL))
        self.assertEqual(self.auth.check('', self.code()), ('', A.R_CALL))

    def test_a_password_is_never_looked_up(self):
        asked = []
        for pw in ('geheim123', '12345', '1234567', ' 12 34 ', '12345a'):
            auth = A.CodeAuth(secret_of=lambda c: asked.append(c) or SECRET, refused=lambda c: False,
                              clock=self.clock, mono=self.mono)       # a fresh one each: no brake between
            with self.subTest(pw=pw):
                self.assertEqual(auth.check('MD1ABC', pw), ('', A.R_FORM))
        self.assertEqual(asked, [], 'no secret read for a text that is no code')


class TestReplay(Base):
    def test_same_code_only_once(self):
        code = self.code()
        self.assertEqual(self.auth.check('MD1ABC', code)[0], 'MD1ABC')
        self.assertEqual(self.auth.check('MD1ABC', code), ('', A.R_REUSE))

    def test_older_step_after_a_newer_one(self):
        self.assertEqual(self.auth.check('MD1ABC', self.code(0))[0], 'MD1ABC')
        self.assertEqual(self.auth.check('MD1ABC', self.code(-1)), ('', A.R_REUSE))

    def test_next_step_works(self):
        self.assertEqual(self.auth.check('MD1ABC', self.code())[0], 'MD1ABC')
        self.clock.t += 30
        self.assertEqual(self.auth.check('MD1ABC', self.code())[0], 'MD1ABC')

    def test_a_code_from_before_the_start_is_not_taken(self):
        clock = Clock(self.T0)
        auth = A.CodeAuth(secret_of=self.secrets.get, refused=lambda c: False, clock=clock, mono=self.mono)
        self.assertEqual(auth.check('MD1ABC', A.hotp(SECRET, A.step_of(clock.t))), ('', A.R_REUSE))
        clock.t += 60
        self.assertEqual(auth.check('MD1ABC', A.hotp(SECRET, A.step_of(clock.t)))[0], 'MD1ABC', 'counter check')

    def test_refused_who_still_uses_the_code(self):
        self.refused['MD1ABC'] = True
        code = self.code()
        self.assertEqual(self.auth.check('MD1ABC', code), ('', A.R_WHO))
        self.refused['MD1ABC'] = False
        self.assertEqual(self.auth.check('MD1ABC', code), ('', A.R_REUSE))


class TestChallenge(Base):
    """ F2: the PoPT challenge PoPT-H1 """
    NONCE = '0123456789abcdef0123456789abcdef'

    def answer(self, call='MD1ABC', nonce=NONCE, ip='192.0.2.2', secret=SECRET):
        return A.h1_answer(secret, nonce, call, ip)

    def test_right_answer(self):
        self.assertEqual(self.auth.check_h1('MD1ABC-7', self.NONCE, self.answer(), '192.0.2.9', '192.0.2.2'),
                         ('MD1ABC', ''))

    def test_answer_is_bound_to_nonce_call_server(self):
        for wrong in (self.answer(nonce='f' * 32), self.answer(call='MD2DEF'), self.answer(ip='192.0.2.3'),
                      self.answer(secret=b'other-secret-0123456')):
            self.assertEqual(self.auth.check_h1('MD1ABC', self.NONCE, wrong, wrong[-6:], '192.0.2.2'),
                             ('', A.R_CODE))     # every try from another sender: no brake

    def test_form_and_no_nonce(self):
        self.assertEqual(self.auth.check_h1('MD1ABC', '', self.answer(), '', '192.0.2.2'), ('', A.R_FORM))
        self.assertEqual(self.auth.check_h1('MD1ABC', self.NONCE, 'H1:XYZ', '', '192.0.2.2'), ('', A.R_FORM))

    def test_fails_brake_as_codes(self):
        for _ in range(A.BRAKE_FAILS):
            self.auth.check_h1('MD1ABC', self.NONCE, 'H1:' + '0' * 32, '192.0.2.66', '192.0.2.2')
        self.assertEqual(self.auth.check_h1('MD1ABC', self.NONCE, self.answer(), '192.0.2.66', '192.0.2.2'),
                         ('', A.R_BRAKE))

    def test_who_rule_holds(self):
        auth = A.CodeAuth(secret_of=self.secrets.get, refused=lambda c: True, clock=self.clock, mono=self.mono)
        self.assertEqual(auth.check_h1('MD1ABC', self.NONCE, self.answer(), '', '192.0.2.2'), ('', A.R_WHO))

    def test_no_step_is_stored(self):
        self.auth.check_h1('MD1ABC', self.NONCE, self.answer(), '', '192.0.2.2')
        self.assertFalse(os.path.exists(self.steps))

    def test_nonce_of_a_line(self):
        self.assertEqual(A.h1_nonce_of(f'331 Code ... PoPT-H1 {self.NONCE}'), self.NONCE)
        self.assertEqual(A.h1_nonce_of('331 Password required'), '')
        self.assertEqual(A.h1_nonce_of('331 PoPT-H1 xyz'), '')
        self.assertEqual(len(A.new_nonce()), 32)


class TestPlain(Base):
    """ F1: the telnet password in plain text (the switch is the session's) """

    def make(self, ok_pw='geheim-pw', refused=False):
        self.asked = []

        def plain_ok(base, pw):
            self.asked.append(base)
            return pw == ok_pw
        return A.CodeAuth(secret_of=self.secrets.get, refused=lambda c: refused, clock=self.clock, mono=self.mono,
                          plain_ok=plain_ok)

    def test_right_password(self):
        self.assertEqual(self.make().check_plain('MD1ABC-3', 'geheim-pw', '192.0.2.9'), ('MD1ABC', ''))
        self.assertEqual(self.asked, ['MD1ABC'], 'the base call')

    def test_wrong_and_brake(self):
        auth = self.make()
        for _ in range(A.BRAKE_FAILS):
            self.assertEqual(auth.check_plain('MD1ABC', 'falsch-pw', '192.0.2.66'), ('', A.R_PLAIN))
        self.assertEqual(auth.check_plain('MD1ABC', 'geheim-pw', '192.0.2.66'), ('', A.R_BRAKE))

    def test_fallback_counts_nothing(self):
        auth = self.make()
        for _ in range(A.BRAKE_FAILS + 2):
            auth.check_plain('MD1ABC', 'falsch-pw', '192.0.2.66', count_fail=False)
        self.assertEqual(auth.check_plain('MD1ABC', 'geheim-pw', '192.0.2.66')[0], 'MD1ABC')

    def test_form_and_who(self):
        self.assertEqual(self.make().check_plain('MD1ABC', 'kurz', ''), ('', A.R_FORM))
        self.assertEqual(self.asked, [], 'a too short password is not looked up')
        self.assertEqual(self.make().check_plain('MD1ABC', 'x' * 129, ''), ('', A.R_FORM))
        self.assertEqual(self.make(refused=True).check_plain('MD1ABC', 'geheim-pw', ''), ('', A.R_WHO))

    def test_checker_error_refuses(self):
        def boom(base, pw):
            raise RuntimeError('db')
        auth = A.CodeAuth(secret_of=self.secrets.get, refused=lambda c: False, clock=self.clock, mono=self.mono,
                          plain_ok=boom)
        self.assertEqual(auth.check_plain('MD1ABC', 'geheim-pw', ''), ('', A.R_PLAIN))

    def test_default_checker_without_user_db_refuses(self):
        with mock.patch('UserDB.UserDBmain.get_user_db', side_effect=RuntimeError('none')):
            self.assertFalse(A._user_db_telnet_password('MD1ABC', 'geheim-pw'))

    def test_default_checker_uses_the_block_check_of_every_way(self):
        """ USERDB>FILETRANSFER-7 / SECURITY>USERDB-44: ftp_code.is_blocked (global block list too; a failing check
            counts as blocked) """
        from types import SimpleNamespace
        from ax25.ax25_ports.telnet import telnet_auth
        entry = SimpleNamespace(blocked=False, telnet_access=telnet_auth.TN_ACCESS_PASSWORD,
                                telnet_pw_hash=telnet_auth.hash_password('geheim-pw', iterations=1000))
        db = SimpleNamespace(get_entry=lambda base, add_new=False: entry if base == 'MD1ABC' else None)
        with mock.patch('UserDB.UserDBmain.get_user_db', return_value=db):
            with mock.patch('UserDB.ftp_code.is_blocked', return_value=False):
                self.assertTrue(A._user_db_telnet_password('MD1ABC', 'geheim-pw'))
            with mock.patch('UserDB.ftp_code.is_blocked', return_value=True) as blocked:
                self.assertFalse(A._user_db_telnet_password('MD1ABC', 'geheim-pw'))
            blocked.assert_called_once_with(db, 'MD1ABC')
            with mock.patch('UserDB.rights_manager.blocked_reason', side_effect=RuntimeError('list')):
                self.assertFalse(A._user_db_telnet_password('MD1ABC', 'geheim-pw'), 'a broken check: blocked')


class TestStore(Base):
    """ PLAN-PROTOKOLL M3: the used steps outlive a restart """

    def test_used_step_survives_a_restart(self):
        code = self.code()
        self.assertEqual(self.auth.check('MD1ABC', code)[0], 'MD1ABC')
        with open(self.steps, encoding='utf-8') as fh:
            self.assertEqual(json.load(fh), {'MD1ABC': A.step_of(self.clock.t)})
        self.assertEqual(stat.S_IMODE(os.stat(self.steps).st_mode), 0o600)
        again = A.CodeAuth(secret_of=self.secrets.get, refused=lambda c: False, clock=self.clock, mono=self.mono)
        again._floor = 0            # only the file decides here (the start floor is its own rule)
        self.assertEqual(again.check('MD1ABC', code), ('', A.R_REUSE))

    def test_counter_check_without_the_file(self):
        code = self.code()
        self.auth.check('MD1ABC', code)
        os.unlink(self.steps)
        again = A.CodeAuth(secret_of=self.secrets.get, refused=lambda c: False, clock=self.clock, mono=self.mono)
        again._floor = 0
        self.assertEqual(again.check('MD1ABC', code)[0], 'MD1ABC', 'without the file the code would count again')

    def test_store_not_writable_refuses(self):
        auth = A.CodeAuth(secret_of=self.secrets.get, refused=lambda c: False, clock=self.clock, mono=self.mono,
                          steps_file=os.path.join(self.tmp, 'no', 'such', 'dir', 'steps.json'))
        self.clock.t += 60
        self.assertEqual(auth.check('MD1ABC', self.code()), ('', A.R_STORE))

    def test_broken_file_is_no_store(self):
        with open(self.steps, 'w', encoding='utf-8') as fh:
            fh.write('{broken')
        self.assertEqual(A.load_steps(self.steps), {})
        with open(self.steps, 'w', encoding='utf-8') as fh:
            json.dump({'MD1ABC': 5, '../x': 9, 'MD2DEF': True, 'MD3GHI': 'x'}, fh)
        self.assertEqual(A.load_steps(self.steps), {'MD1ABC': 5})


class TestBrake(Base):
    def test_three_wrong_brake_also_the_right_code(self):
        for _ in range(A.BRAKE_FAILS):
            self.auth.check('MD1ABC', '000000' if self.code() != '000000' else '111111')
        self.assertEqual(self.auth.check('MD1ABC', self.code()), ('', A.R_BRAKE))
        self.mono.t += A.BRAKE_S + 1
        self.assertEqual(self.auth.check('MD1ABC', self.code())[0], 'MD1ABC')

    def test_brake_is_per_call(self):
        self.secrets['MD2DEF'] = SECRET
        for _ in range(A.BRAKE_FAILS):
            self.auth.check('MD2DEF', 'nope')
        self.assertEqual(self.auth.check('MD1ABC', self.code())[0], 'MD1ABC')

    def test_brake_is_per_sender(self):
        """ S2: a listener cannot lock the user out from another address with 3 wrong codes """
        for _ in range(A.BRAKE_FAILS):
            self.auth.check('MD1ABC', 'nope', '192.0.2.66')
        self.assertEqual(self.auth.check('MD1ABC', self.code(), '192.0.2.66'), ('', A.R_BRAKE))
        self.assertEqual(self.auth.check('MD1ABC', self.code(), '192.0.2.7')[0], 'MD1ABC')

    def test_many_senders_brake_the_call(self):
        for n in range(A.CALL_FAILS):
            self.auth.check('MD1ABC', 'nope', f'192.0.2.{10 + n}')
        self.assertEqual(self.auth.check('MD1ABC', self.code(), '192.0.2.7'), ('', A.R_BRAKE))
        self.mono.t += A.CALL_WINDOW_S + 1
        self.assertEqual(self.auth.check('MD1ABC', self.code(), '192.0.2.7')[0], 'MD1ABC')

    def test_old_fails_are_forgotten(self):
        for _ in range(A.BRAKE_FAILS - 1):
            self.auth.check('MD1ABC', 'nope')
        self.mono.t += A.BRAKE_S + 1
        self.auth.check('MD1ABC', 'nope')
        self.assertEqual(self.auth.check('MD1ABC', self.code())[0], 'MD1ABC')


class TestLarge(Base):
    """ PRIO 147 / K5: an inflated store (10 000 calls) and many logins """
    ABC = 'ABCDEFGHIJKLMNOPQRSTUVWXYZ'

    def calls(self, count):
        return [f'MD{n % 10}{self.ABC[n // 260 % 26]}{self.ABC[n // 10 % 26]}{self.ABC[n % 26]}' for n in range(count)]

    def test_big_store_loads_quickly(self):
        import time
        with open(self.steps, 'w', encoding='utf-8') as fh:
            json.dump({c: 1 for c in self.calls(10000)}, fh)
        t0 = time.monotonic()
        steps = A.load_steps(self.steps)
        self.assertLess(time.monotonic() - t0, 2.0)
        self.assertGreater(len(steps), 5000)
        self.assertLess(os.path.getsize(self.steps), 400 * 1024)

    def test_many_logins(self):
        import time
        for call in self.calls(300):
            self.secrets[call] = SECRET
        t0 = time.monotonic()
        ok = 0
        for call in list(self.secrets):
            ok += bool(self.auth.check(call, self.code())[0])
            self.auth.check(call, 'nope')
        self.assertEqual(ok, len(self.secrets))
        self.assertLess(time.monotonic() - t0, 20.0)
        self.assertEqual(self.auth.check('MD1ABC', self.code()), ('', A.R_REUSE), 'still one code per call')
        self.assertEqual(len(A.load_steps(self.steps)), len(self.secrets))


class TestWho(Base):
    def test_who_error_refuses(self):
        def boom(_c):
            raise RuntimeError('rights')
        auth = A.CodeAuth(secret_of=self.secrets.get, refused=boom, clock=self.clock, mono=self.mono)
        self.clock.t += 60          # past the start floor of the new one
        self.assertEqual(auth.check('MD1ABC', self.code()), ('', A.R_WHO))

    def test_without_a_rule_refused(self):
        auth = A.CodeAuth(secret_of=self.secrets.get, clock=self.clock, mono=self.mono)
        auth._refused = None
        self.clock.t += 60
        self.assertEqual(auth.check('MD1ABC', self.code()), ('', A.R_WHO))

    def test_only_a_plain_false_lets_in(self):
        for value in (None, 0, '', 'no'):
            with self.subTest(value=value):
                self.clock.t += 30
                self.refused['MD1ABC'] = value
                self.assertEqual(self.auth.check('MD1ABC', self.code())[1], A.R_WHO)


if __name__ == '__main__':
    unittest.main()
