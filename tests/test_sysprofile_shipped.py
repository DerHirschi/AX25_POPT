import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""
PRIO 62 SP2 a): the first shipped system profiles (cfg/sysprofile). Only what was observed in the test
network or is PoPT's own behaviour (KOORDINATION>CLI R37). Checks the values the login code will read
(SP2 b) and that the detection of DEV-UserDB finds the profile in the sample lines
(tests/sysprofile_samples, calls MD<n>xxx only).
"""
import os
import unittest

from cli.cli_main import login_pw as lp
from core.sysprofile import loader as L
from UserDB.sysprofile_detect import DetectInput, detect

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SAMPLES = os.path.join(ROOT, 'tests', 'sysprofile_samples')


def sample_lines(name):
    with open(os.path.join(SAMPLES, name), encoding='utf-8') as f:
        return [ln.rstrip('\n') for ln in f if ln.strip() and not ln.startswith(('#', '>>>'))]


class ShippedCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.store = L.ProfileStore(L.SHIPPED_DIR, os.devnull)
        cls.profiles = cls.store.profiles()


class TestBpq(ShippedCase):

    def test_values(self):
        p = self.store.by_id('bpq')
        self.assertEqual((p.family, p.role, p.prompt_style), ('BPQ', 'NODE', 'brace'))
        self.assertEqual(p.get('prompt', 'reply_prefix'), 'alias_brace')
        login = dict(p.section('login'))
        self.assertEqual(login, {'style': 'bpq_password', 'cmd': 'PASSWORD', 'answer_form': 'cmd_chars',
                                 'prompt_end': '}', 'fill_ok': 'no', 'fake_answers_ok': 'no',
                                 'leading_zero': 'yes', 'md5': 'no', 'ok_text': 'Ok'})
        self.assertEqual(p.get('commands', 'quit'), 'BYE')
        self.assertFalse(p.has_versions)

    def test_same_as_the_code(self):
        # SP2 b) replaces the constants by these values: they must agree today
        p = self.store.by_id('bpq')
        self.assertEqual(p.get('login', 'cmd'), lp.BPQ_LOGIN_CMD)
        lines = sample_lines('bpq-4.09.txt')
        self.assertTrue(lp.is_bpq_prompt(lines[1], 'MD4BPQ'))
        self.assertTrue(lp.is_login_ok(lines[2], 'MD4BPQ'))
        self.assertTrue(lines[2].endswith('} ' + p.get('login', 'ok_text')))

    def test_detected(self):
        lines = tuple(sample_lines('bpq-4.09.txt'))
        res = detect(self.profiles, DetectInput(banner_lines=lines, prompt_style='brace'))
        self.assertEqual((res.profile_id, res.version), ('bpq', '4.09a'))
        self.assertEqual(set(res.reasons), {'banner', 'prompt'})


class TestPopt(ShippedCase):

    def test_values(self):
        p = self.store.by_id('popt')
        self.assertEqual((p.family, p.role), ('POPT', 'NODE'))
        self.assertEqual(p.get('login', 'style'), 'popt_legacy')
        self.assertEqual(p.get('login', 'cmd'), 'SYS')
        self.assertEqual(p.get('login', 'fake_answers_ok'), 'yes')

    def test_detected_from_ident(self):
        for ident, version in (('PoPTNode-2.127.51-4D', '2.127.51-4D'), ('PoPT-2.127.51-4D', '2.127.51-4D')):
            res = detect(self.profiles, DetectInput(ident=ident))
            self.assertEqual((res.profile_id, res.version), ('popt', version), ident)

    def test_legacy_prompt_matches_the_code(self):
        self.assertTrue(lp.LEGACY_POPT_PROMPT.endswith(self.store.by_id('popt').get('login', 'prompt_end')))


class TestAll(ShippedCase):

    def test_only_agreed_profiles(self):
        # new profiles only with an observation (sketch §11.3 rule 4); baycom, xrouter, tf wait for one
        # (PRIO 62 next stage: tests/test_sysprofile_profiles_62.py)
        self.assertEqual([p.id for p in self.profiles],
                         ['generic', 'bpq', 'bpq-6', 'bpq-bbs', 'fbb', 'openbcm', 'popt', 'tnn', 'tnn-bcmnet',
                          'tnn-cb'])

    def test_nothing_unknown(self):
        res = detect(self.profiles, DetectInput(banner_lines=('MD1ABC some text',), ident='Other-1.0'))
        self.assertEqual(res.profile_id, 'generic')


if __name__ == '__main__':
    unittest.main()
