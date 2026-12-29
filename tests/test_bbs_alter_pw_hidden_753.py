""" SECURITY-753, KOORDINATION>BBS-496: 'A PW ?' asks the BBS password twice, each line '***' in the QSO, and
replaces the old one; 'A PW', 'A PW OFF' and 'A PW <text>' (append) stay as they are, 'A PW <text>' gives
the tip once. """
import cli  # noqa: F401  (import order)
import logging
import unittest

from core import qso_secret
from tests import test_bbs_user_login as ul

proven = ul.proven

PW = 'n4Rt8wQz'


class TestAlterHidden(unittest.TestCase):
    box = ul.TestAlter.box
    alter = ul.TestAlter.alter

    def setUp(self):
        logging.getLogger('PoPT').disabled = True
        self.addCleanup(setattr, logging.getLogger('PoPT'), 'disabled', False)

    def answer(self, c, line):
        """ the next input line goes through the box input (_s1) as a real line does """
        c._raw_input = line.encode() + b'\r'
        sent_before = len(self.sent)
        c._s1()
        return b''.join(self.sent[sent_before:]).decode('utf-8', 'ignore')

    def start(self, entries=None, telnet=True, logged_in=False):
        c, self.sent = self.box(entries=entries, telnet=telnet)
        c._user_login_passed = logged_in
        c._user_login_done = True               # the box login phase is over (passed, or no login set)
        return c, self.alter(c, 'PW ?')

    def test_asks_twice_armed_and_replaces(self):
        c, out = self.start(entries={'MD3USR': proven(bbs_pw='alt1', bbs_pw_type='MD5')}, logged_in=True)
        self.assertIn('replaces the old one', out)
        self.assertTrue(qso_secret.armed(c._connection))
        self.assertEqual(qso_secret.mask(c._connection, PW.encode() + b'\r'), b'***\r')
        self.assertIn('Once more', self.answer(c, PW))
        self.assertTrue(qso_secret.armed(c._connection))                    # the repetition is armed too
        out = self.answer(c, PW)
        self.assertIn(f'{len(PW)} characters', out)
        ent = self.db.entries['MD3USR']
        self.assertEqual((ent.bbs_pw, ent.bbs_pw_type), (PW, 'MD5'))       # replaced, not 'alt1' + PW
        self.assertNotIn(PW, out)
        self.assertIsNone(c._alterpw_pending)

    def test_mismatch_and_empty_change_nothing(self):
        for second in ('anders99', ''):
            with self.subTest(second=second):
                c, _ = self.start(entries={'MD3USR': proven(bbs_pw='alt1')}, logged_in=True)
                if second:
                    self.answer(c, PW)
                self.answer(c, second)
                self.assertEqual(self.db.entries['MD3USR'].bbs_pw, 'alt1')
                self.assertIsNone(c._alterpw_pending)

    def test_too_late_cancelled(self):
        c, _ = self.start()
        self.answer(c, PW)
        c._alterpw_pending = (PW, 0.0)
        self.assertIn('ancel', self.answer(c, PW))
        self.assertEqual(self.db.entries['MD3USR'].bbs_pw, '')

    def test_too_long_and_off_refused(self):
        for pw in ('x' * 40, 'off'):
            with self.subTest(pw=pw):
                c, _ = self.start()
                self.answer(c, pw)
                self.answer(c, pw)
                self.assertEqual(self.db.entries['MD3USR'].bbs_pw, '')

    def test_same_gates_as_a_pw_text(self):
        """ P19 MUSS-1 / L18: no BBS login and no proven call -> no question, nothing armed """
        c, out = self.start(entries={'MD3USR': proven(bbs_pw='k3x9q', telnet_access='call')})
        self.assertIn('only after the BBS login', out)
        self.assertIsNone(c._alterpw_pending)
        self.assertFalse(qso_secret.armed(c._connection))
        c, out = self.start(entries={}, telnet=False)                       # first password over radio
        self.assertIn('First password only', out)
        self.assertFalse(qso_secret.armed(c._connection))

    def test_the_answer_never_runs_as_a_command(self):
        c, _ = self.start(logged_in=True)
        self.answer(c, 'B')                                                 # 'B' = BYE, here only a password
        self.answer(c, 'B')
        self.assertEqual(self.db.entries['MD3USR'].bbs_pw, 'B')

    def test_old_forms_unchanged_and_tip_once(self):
        c, self.sent = self.box()
        out = self.alter(c, 'PW k3x9q')
        self.assertIn('A PW ?', out)                                        # the tip
        self.assertNotIn('A PW ?', self.alter(c, 'PW Zt7'))                 # once a session
        self.assertEqual(self.db.entries['MD3USR'].bbs_pw, 'k3x9qZt7')      # still appends
        self.assertIn('deleted', self.alter(c, 'PW'))                       # 'A PW' alone still deletes
        self.assertEqual(self.db.entries['MD3USR'].bbs_pw, '')
        self.assertIsNone(c._alterpw_pending)

    def test_texts_in_all_languages(self):
        from cfg.string_tab_bbs import STR_TABLE_BBS
        for key in ('bbs_alter_pw_ask', 'bbs_alter_pw_tip'):
            self.assertEqual(len(STR_TABLE_BBS[key]), 11, key)
            self.assertTrue(all('{}' in t for t in STR_TABLE_BBS['bbs_alter_pw_ask']))
            self.assertTrue(all('A PW ?' in t for t in STR_TABLE_BBS['bbs_alter_pw_tip']))


if __name__ == '__main__':
    unittest.main()

