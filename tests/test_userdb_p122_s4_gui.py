import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""
PRIO 122 S4 GUI: field G (heard_reported, YYMMDD) read only in the User-DB window, under the mail hint line.
"""
import unittest

import UserDB.UserDBmain, userdb_boot  # noqa: F401,E401  the USER_DB singleton loads here, not in a temp dir
from gui.UserDB.mail_hint_text import heard_text
from test_userdb_mail_hint_view import TestFacade as _Facade, TestWindow as _Window, tr


class Text(unittest.TestCase):
    def test_date_or_nothing(self):
        self.assertEqual(heard_text('261228', tr), tr('udb_heard_reported').format('28.12.26'))
        for bad in ('', None, '2612', '261328', '261200', 'abcdef', '2612281', 261228.5):
            with self.subTest(bad=bad):
                self.assertEqual(heard_text(bad, tr), '')


class Facade(_Facade):
    test_entry_gives_the_checked_hint = test_broken_hint_gives_nothing = None     # run in their own file
    test_source_error_costs_no_entry = test_read_only = None

    def test_entry_gives_g_checked(self):
        ent = self.db.get_entry('MD1ABX', add_new=False)
        self.assertEqual(self.admin.query('userdb.entry', call='MD1ABX')['heard_reported'], '')
        ent.heard_reported = '261228'
        self.assertEqual(self.admin.query('userdb.entry', call='MD1ABX')['heard_reported'], '261228')
        ent.heard_reported = '26\x1b[2J'
        self.assertEqual(self.admin.query('userdb.entry', call='MD1ABX')['heard_reported'], '')

    def test_g_read_only(self):
        from UserDB.userdb_fields import SET_FIELDS
        self.assertNotIn('heard_reported', SET_FIELDS)


class Window(_Window):
    test_grey_line_only_with_a_hint = test_fits_with_a_hint = None

    def test_g_line_alone_and_with_hint(self):
        from test_userdb_mail_hint_view import store
        self.base.udb.get_entry('MD1ABX', add_new=False).heard_reported = '261228'
        win = self.open('MD1ABX')
        self.assertTrue(win._mail_hint_label.winfo_ismapped())
        text = str(win._mail_hint_label.cget('text'))
        self.assertTrue(text.endswith(': 28.12.26') and '\n' not in text, text)
        self.base._close(win)
        self.assertTrue(store(self.base.udb))
        win = self.open('MD1ABX')
        lines = str(win._mail_hint_label.cget('text')).split('\n')
        self.assertEqual(len(lines), 2)
        self.assertIn('2.127.80', lines[0])
        win._select_entry_fm_key('MD2ACX')
        win.update()
        self.assertFalse(win._mail_hint_label.winfo_ismapped())


del _Facade, _Window

if __name__ == '__main__':
    unittest.main()
