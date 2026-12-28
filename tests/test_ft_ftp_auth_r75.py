"""PRIO 145 (doc/protokolle/ftp_ipoax25.md §3): the one-time code login of the FTP server over radio -
RFC 6238 vectors, drift, every code only once, the brake, who may log in, one answer for every refusal."""
import unittest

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

    def test_old_fails_are_forgotten(self):
        for _ in range(A.BRAKE_FAILS - 1):
            self.auth.check('MD1ABC', 'nope')
        self.mono.t += A.BRAKE_S + 1
        self.auth.check('MD1ABC', 'nope')
        self.assertEqual(self.auth.check('MD1ABC', self.code())[0], 'MD1ABC')


class TestLarge(Base):
    """ PRIO 147: many calls in the replay store and the brake (inflated forms) """

    def test_many_calls(self):
        import time
        abc = 'ABCDEFGHIJKLMNOPQRSTUVWXYZ'
        for n in range(2000):          # MD<n>xxx: valid call forms
            self.secrets[f'MD{n % 10}{abc[n // 260 % 26]}{abc[n // 10 % 26]}{abc[n % 26]}'] = SECRET
        t0 = time.monotonic()
        ok = 0
        for call in list(self.secrets):
            ok += bool(self.auth.check(call, self.code())[0])
            self.auth.check(call, 'nope')
        self.assertEqual(ok, len(self.secrets))
        self.assertLess(time.monotonic() - t0, 10.0)
        self.assertEqual(self.auth.check('MD1ABC', self.code()), ('', A.R_REUSE), 'still one code per call')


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
