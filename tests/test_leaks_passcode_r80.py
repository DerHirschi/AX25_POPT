"""
KOORDINATION 29.12. (from SECURITY>CORE-174): an APRS-IS passcode is a secret in every spelling - the config
key (passcode, is_passcode), 'passcode: N', 'passcode=N', quoted, 'pass N' / 'Passcode N' (an APRS-IS login
line, a Dire Wolf log line). leaks.secret_text / error_text give '***' for its value; the rest stays.
Made-up calls MD<n>xxx and numbers; documentation addresses only.
"""
import cli  # noqa: F401  (import order)
import unittest

from core.ui_port import leaks

R = leaks.REDACTED


class SecretText(unittest.TestCase):
    CASES = (
        ('passcode: 12345', 'passcode: ' + R),
        ('passcode=12345', 'passcode=' + R),
        ('Passcode = 12345', 'Passcode = ' + R),
        ("{'passcode': '12345'}", "{'passcode': " + R + '}'),
        ('"passcode": "12345"', '"passcode": ' + R),
        ('is_passcode=-1', 'is_passcode=' + R),
        ('Passcode 12345', 'Passcode ' + R),
        ('user MD1ABC-10 pass 12345 vers PoPT 2.1', 'user MD1ABC-10 pass ' + R + ' vers PoPT 2.1'),
        ('user MD1ABC pass -1 vers x', 'user MD1ABC pass ' + R + ' vers x'),
        ('pass=12345', 'pass=' + R),
        # a Dire Wolf log line: its IGLOGIN with the passcode
        ('Dire Wolf: IGLOGIN MD1ABC-10 12345 ... [ig] # logresp MD1ABC-10 verified, passcode 12345',
         'Dire Wolf: IGLOGIN MD1ABC-10 ' + R + ' ... [ig] # logresp MD1ABC-10 verified, passcode ' + R),
        ('IGLOGIN MD1ABC-10 12345', 'IGLOGIN MD1ABC-10 ' + R),
        ('[ig] user MD1ABC-10 pass 12345 vers DIREWOLF 1.7', '[ig] user MD1ABC-10 pass ' + R + ' vers DIREWOLF 1.7'),
    )
    KEPT = (
        'passive mode on port 2',           # no number after the word
        'bypass 12345',                     # part of another word
        'pass-through 3',
        'the passcode is wrong',            # no value
        'compass 270',
    )

    def test_masked(self):
        for text, want in self.CASES:
            with self.subTest(text):
                self.assertEqual(leaks.secret_text(text), want)
                self.assertNotIn('12345', leaks.error_text(ValueError(text), plain=True))

    def test_kept(self):
        for text in self.KEPT:
            with self.subTest(text):
                self.assertEqual(leaks.secret_text(text), text)

    def test_error_text(self):
        self.assertEqual(leaks.error_text(ValueError('login failed: passcode=12345 at 192.0.2.7'), plain=True),
                         'ValueError: login failed: passcode=' + R + ' at 192.0.2.7')


class SecretKey(unittest.TestCase):
    def test_keys(self):
        for key in ('passcode', 'is_passcode', 'aprs_passcode', 'Passcode', 'ais_pass', 'pass'):
            with self.subTest(key):
                self.assertTrue(leaks.SECRET_KEY.search(key))
        for key in ('passive', 'compass', 'bypass'):
            with self.subTest(key):
                self.assertFalse(leaks.SECRET_KEY.search(key))

    def test_redact_dict(self):
        out = leaks.redact({'call': 'MD1ABC', 'is_passcode': '12345', 'passcode': -1})
        self.assertEqual(out['call'], 'MD1ABC')
        self.assertNotIn('12345', str(out))
        self.assertEqual(out['is_passcode'], R)


if __name__ == '__main__':
    unittest.main()
