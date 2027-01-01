import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""
USERDB>CLI-16: NAME/QTH/LOC/ZIP/PRMAIL/EMAIL/WEB (and #NAM#/#QTH#/#LOC#) store only printable one-line text
cut to the view length; nothing usable = nothing changes, answer like without parameter.
"""
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock

from cli_fake import make_cli
from UserDB.UserDBmain import SELF_SET_MAX

FIELDS = (('cmd_set_name', 'Name'), ('cmd_set_qth', 'QTH'), ('cmd_set_zip', 'ZIP'),
          ('cmd_set_pr_mail', 'PRmail'), ('cmd_set_e_mail', 'Email'), ('cmd_set_http', 'HTTP'))


class Base(unittest.TestCase):
    def setUp(self):
        self.c, _ = make_cli('NODE')
        self.mod = self.c._user_db_cmds
        self.ent = SimpleNamespace(Name='Alt', QTH='Alt', LOC='JO40AA', ZIP='Alt', PRmail='ALT', Email='alt',
                                   HTTP='alt', Distance=0, last_edit='', call_str='MD1USR')
        self.db = MagicMock()
        self.mod._user_db_ent, self.mod._user_db = self.ent, self.db
        self.mod._guest_refused = lambda: ''

    def set(self, method, raw: bytes):
        self.c.set_parameter([raw])
        return getattr(self.mod, method)()


class TestClean(Base):
    def test_control_chars_never_stored_or_echoed(self):
        for method, attr in FIELDS:
            out = self.set(method, b'M\x1b[2Jax\x07\x00')
            value = getattr(self.ent, attr)
            self.assertTrue(value.isprintable(), (attr, value))
            self.assertNotIn('\x1b', out)
            self.assertNotIn('\x07', out)
            self.assertNotIn('\x00', out)

    def test_cut_to_view_length(self):
        for method, attr in FIELDS:
            self.set(method, b'x' * 2000)
            self.assertEqual(len(getattr(self.ent, attr)), SELF_SET_MAX[attr], attr)

    def test_nothing_usable_changes_nothing(self):
        for method, attr in FIELDS:
            before = getattr(self.ent, attr)
            out = self.set(method, b'\x1b\x07\x00')
            self.assertEqual(getattr(self.ent, attr), before, attr)
            self.assertIn(before, out)
        self.db.note_local_edit.assert_not_called()

    def test_only_the_first_word_gcv47(self):
        """ handbook NAME/ZIP/...: "Gespeichert wird nur das erste Wort" - before the words were glued together.
            QTH keeps the whole text (KOORDINATION>PRP-163) """
        for method, attr in FIELDS:
            if attr == 'QTH':
                continue
            self.set(method, b' Max  Mustermann ')
            self.assertEqual(getattr(self.ent, attr).lower(), 'max', attr)

    def test_qth_whole_text(self):
        self.set('cmd_set_qth', b'\x07 Bad   Homburg ')     # control line: one piece; blanks made single
        self.assertEqual(self.ent.QTH, 'Bad Homburg')
        self.c.set_parameter([b'Bad', b'Homburg', b'v.d.H.'])      # command line: split at blanks
        self.mod.cmd_set_qth()
        self.assertEqual(self.ent.QTH, 'Bad Homburg v.d.H.')

    def test_plain_text_as_before(self):
        self.set('cmd_set_name', b'Hans')
        self.set('cmd_set_pr_mail', b'md1usr@md1bbs.#by.deu.eu')
        self.assertEqual((self.ent.Name, self.ent.PRmail), ('Hans', 'MD1USR@MD1BBS.#BY.DEU.EU'))


class TestLoc(Base):
    def test_only_a_plausible_locator(self):
        for raw in (b'J\x1bO40', b'XX99', b'JO40AA' + b'1' * 50, b'\x07'):
            self.set('cmd_set_loc', raw)
            self.assertEqual(self.ent.LOC, 'JO40AA', raw)
        self.db.set_distance.assert_not_called()
        self.set('cmd_set_loc', b'jo41bb')
        self.assertEqual(self.ent.LOC, 'JO41BB')
        self.db.set_distance.assert_called_once_with('MD1USR')


if __name__ == '__main__':
    unittest.main()
