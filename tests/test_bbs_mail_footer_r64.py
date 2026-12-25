"""PRIO 90 mail footer (R64), DEV-BBS' own tests beside DEV-Testwache's test_proto_bbs_mail_footer: the hint field
survives a save and load of the user DB, an invalid hint never uses up the write brake, the quote of a GUI body
('\\n' line ends) has no footer, the config keeps valid values. Calls MD<n>xxx only."""
import cli  # noqa: F401  (import order)
import unittest

from bbs import bbs_mail_footer as mf
from cfg import pms_footer_cfg as pf
from cfg_tmpdir import TmpDataDirMixin
from log_assert import assert_no_logs

VER = '2.127.80'


def add(body, **kw):
    args = dict(cfg=pf.default_config(), ver=VER, cs=4, feats='7N', kind='user', typ='P')
    args.update(kw)
    return mf.add_footer(body, **args)


class TestHintStore(TmpDataDirMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        from UserDB.UserDBmain import UserDB
        from UserDB import userdb_mail_hint as mh
        self.mh, self.UserDB = mh, UserDB
        self.db = UserDB()
        self.db.get_entry('MD2BBS', add_new=True)

    def test_survives_save_and_load(self):
        self.assertTrue(self.mh.store_mail_hint(self.db, 'MD2BBS', mf.parse_footer(add('x', kind='auto')), 50.0))
        self.db.save_data()
        again = self.UserDB().get_entry('MD2BBS', add_new=False)
        self.assertEqual(again.mail_hint, {'sw': VER, 'f': '7N', 'cs': 4, 'a': 1, 'ts': 50.0, 'src': 'mail'})

    def test_new_entry_has_its_own_empty_hint(self):
        a, b = self.db.get_entry('MD3BBS', add_new=True), self.db.get_entry('MD4BBS', add_new=True)
        a.mail_hint['x'] = 1
        self.assertEqual(b.mail_hint, {})

    def test_invalid_hint_does_not_use_the_brake(self):
        self.assertFalse(self.mh.store_mail_hint(self.db, 'MD2BBS', {'sw': 'x y', 'cs': 4}, 10.0))
        self.assertFalse(self.mh.store_mail_hint(self.db, 'MD2BBS', {'sw': VER, 'cs': 'x'}, 11.0))
        self.assertTrue(self.mh.store_mail_hint(self.db, 'MD2BBS', {'sw': VER, 'cs': 4}, 12.0))

    def test_soll2_read_checks_again(self):
        """ USERDB>KOORDINATION-156 SOLL 2: a broken or hand-edited UserDB.json value never comes through """
        ent = self.db.get_entry('MD2BBS', add_new=False)
        self.assertTrue(self.mh.store_mail_hint(self.db, 'MD2BBS', {'sw': VER, 'cs': 4, 'f': '7N'}, 5.0))
        self.assertEqual(self.mh.mail_hint_of(ent), {'sw': VER, 'f': '7N', 'cs': 4, 'a': 0, 'ts': 5.0,
                                                     'src': 'mail'})          # counter: a good one is read
        for broken in ({'sw': 'x' * 100000, 'cs': 4, 'ts': 1.0, 'src': 'mail'}, 'x' * 100000, None, [],
                       {'sw': VER, 'cs': 4, 'ts': float('nan'), 'src': 'mail'}, {'sw': VER, 'cs': 4, 'ts': 1.0}):
            with self.subTest(broken=str(broken)[:30]):
                ent.mail_hint = broken
                self.assertEqual(self.mh.mail_hint_of(ent), {})
        self.assertEqual(self.mh.mail_hint_of(object()), {})

    def test_kann1_now_must_be_finite(self):
        for now in ('5', None, float('nan'), float('inf'), True):
            with self.subTest(now=now):
                self.assertFalse(self.mh.store_mail_hint(self.db, 'MD2BBS', {'sw': VER, 'cs': 4}, now))
        self.assertTrue(self.mh.store_mail_hint(self.db, 'MD2BBS', {'sw': VER, 'cs': 4}, 5))     # counter

    def test_kann2_clock_back_is_braked(self):
        self.assertTrue(self.mh.store_mail_hint(self.db, 'MD2BBS', {'sw': VER, 'cs': 4}, 10000.0))
        self.assertFalse(self.mh.store_mail_hint(self.db, 'MD2BBS', {'sw': '9.9', 'cs': 4}, 5000.0))
        self.assertTrue(self.mh.store_mail_hint(self.db, 'MD2BBS', {'sw': '9.9', 'cs': 4}, 10000.0 + 3600))

    def test_kann3_stays_local_in_the_sync_export(self):
        from UserDB.sync import merge
        self.assertTrue(self.mh.store_mail_hint(self.db, 'MD2BBS', {'sw': VER, 'cs': 4}, 5.0))
        ent = self.db.get_entry('MD2BBS', add_new=False)
        ent.Name = 'Erika'                                  # counter: a public field of the entry is exported
        self.db.note_local_edit('MD2BBS')
        rows, _more, _rev = self.db.export_changes(0, 1000)
        records, _more, _rev = merge.export_delta(self.db, 0)
        text = repr(rows) + repr(records)
        self.assertIn('Erika', repr(rows))                  # the export ran and carries the entry
        for word in ('mail_hint', VER, "'src': 'mail'"):
            self.assertNotIn(word, text)

    def test_never_copied_to_other_entries(self):
        from UserDB.UserDBmain import LOCAL_ONLY_FIELDS
        self.assertIn('mail_hint', LOCAL_ONLY_FIELDS)


class TestQuoteGuiBody(unittest.TestCase):
    def test_gui_line_ends(self):
        from gui.msgcenter.compose_model import reply_quote
        body = add('Hello\r-- \r73').replace('\r', '\n')
        q = reply_quote(body, 'MD3ABC')
        self.assertEqual(q, 'MD3ABC:\n> Hello\n')

    def test_counter_a_dash_line_of_the_text_stays(self):
        from gui.msgcenter.compose_model import reply_quote
        self.assertIn('> ' + mf.SEP, reply_quote('Table\n' + mf.SEP + '\nrow', 'MD3ABC'))


class TestCfg(unittest.TestCase):
    def test_valid_values_kept_quietly(self):
        good = {'on': False, 'full_version': False, 'machine': False, 'bl': False, 'auto': False,
                'extra': 'QRV 70cm, sysop MD1BBS'}
        with assert_no_logs(self, 'PoPT', 'WARNING'):
            self.assertEqual(pf.normalize(good), good)

    def test_main_version_switch(self):
        cfg = dict(pf.default_config(), full_version=False)
        self.assertEqual(mf.parse_footer(add('x', cfg=cfg))['sw'], '2.127')


if __name__ == '__main__':
    unittest.main()
