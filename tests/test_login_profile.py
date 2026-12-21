import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""
PRIO 62 SP2 b): the BPQ login takes its command, answer form and success text from the system profile
'bpq' (cfg/sysprofile/bpq.ini) instead of constants. Golden: with the shipped profile, and without any
profile, the answers are exactly those of before. Counter test: a sysop override changes them, and values
that are not a plain command word or success word are never used. Invented values only (MD<n>xxx).
"""
import os
import shutil
import tempfile
import unittest
from unittest.mock import patch

from cli.cli_main import login_profile as LPF
from cli.cli_main import login_pw as lp
from cli.cli_main.BaycomLogin import BaycomLogin
from core.sysprofile import loader as L

PW = 'ABCDEFGHIJKLM'
CALL = 'MD2BBS'
PROMPT = 'MD2GW:MD2BBS} 04 02 05 06 03\r'
CAPTURE = 'MD4GW:MD2BBS} 08 11 08 13 2\r'
# answers before the profiles (tests/test_login_bpq.py, BPQ32 4.09 in the test network)
GOLDEN = {(PROMPT, 'PASSWORD'): 'PASSWORD DBEFC\r', (CAPTURE, 'PASSWORD'): 'PASSWORD HKHMB\r',
          (PROMPT, ''): 'PASSWORD DBEFC\r', (CAPTURE, ''): 'PASSWORD HKHMB\r'}


def answers():
    out = {}
    for prompt, cmd in GOLDEN:
        login = BaycomLogin(sys_pw=PW, sys_pw_parm=[5, 80, cmd], login_cmd=cmd, expected_call=CALL)
        out[(prompt, cmd)] = login.step(prompt)
    return out


class ProfileCase(unittest.TestCase):
    """ The module store points to a copy of cfg/sysprofile and an own override directory """

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.user = os.path.join(self.tmp, 'user')
        os.makedirs(self.user)
        store = L.ProfileStore(L.SHIPPED_DIR, self.user, check_interval=0)
        patcher = patch.object(L, '_STORE', store)
        patcher.start()
        self.addCleanup(patcher.stop)

    def override(self, text):
        with open(os.path.join(self.user, 'bpq.ini'), 'w', encoding='utf-8') as f:
            f.write('[login]\n' + text)


class TestGolden(ProfileCase):

    def test_shipped_profile_same_answers(self):
        self.assertEqual(LPF.login_values(), LPF.BPQ_DEFAULTS)
        self.assertEqual(answers(), GOLDEN)

    def test_without_profiles_same_answers(self):
        with patch.object(LPF, '_profile', return_value=None):
            self.assertEqual(LPF.login_values(), LPF.BPQ_DEFAULTS)
            self.assertEqual(answers(), GOLDEN)

    def test_ok_text(self):
        ok = LPF.login_values()['ok_text']
        self.assertTrue(lp.is_login_ok('MD2GW:MD2BBS} Ok\r', CALL, ok))
        self.assertFalse(lp.is_login_ok('MD2GW:MD2BBS} Okay\r', CALL, ok))
        self.assertFalse(lp.is_login_ok('MD2GW:MD9EVL} Ok\r', CALL, ok))
        self.assertFalse(lp.is_login_ok('MD2GW:MD2BBS} \r', CALL, ''))       # empty success text: never


class TestFromProfile(ProfileCase):

    def test_override_changes_command_form_and_ok(self):
        self.override('cmd = PASSX\nok_text = Fine\n')
        login = BaycomLogin(sys_pw=PW, sys_pw_parm=[5, 80, ''], login_cmd='', expected_call=CALL)
        self.assertEqual(login.step(PROMPT), 'PASSX DBEFC\r')
        self.assertTrue(lp.is_login_ok('MD2GW:MD2BBS} Fine\r', CALL, LPF.login_values()['ok_text']))

    def test_station_command_wins(self):
        self.override('cmd = PASSX\n')
        login = BaycomLogin(sys_pw=PW, sys_pw_parm=[5, 80, 'PASSWORD'], login_cmd='PASSWORD', expected_call=CALL)
        self.assertEqual(login.step(PROMPT), 'PASSWORD DBEFC\r')

    def test_answer_only_characters(self):
        self.override('answer_form = chars\n')
        login = BaycomLogin(sys_pw=PW, sys_pw_parm=[5, 80, ''], login_cmd='', expected_call=CALL)
        self.assertEqual(login.step(PROMPT), 'DBEFC\r')
        self.assertTrue(login.wait_ok)
        self.assertEqual(login.step(PROMPT), '')                            # still one answer only

    def test_unsafe_values_never_used(self):
        for line in ('cmd = "PASSWORD SYS"\n', 'cmd = 1PASS\n', 'cmd = "P;X"\n', 'cmd = ' + 'P' * 17 + '\n',
                     'ok_text = "Ok\\r"\n', 'ok_text = "Ok; C MD9EVL"\n', 'answer_form = both\n'):
            with self.subTest(line=line):
                self.override(line)
                self.assertEqual(LPF.login_values(), LPF.BPQ_DEFAULTS)
                self.assertEqual(answers(), GOLDEN)


if __name__ == '__main__':
    unittest.main()
