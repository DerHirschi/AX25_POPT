import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""L8 (R65): the mail footer hint "seen in mail, unconfirmed" in the User-DB window. userdb.entry gives mail_hint
(the copy checked again by mail_hint_of, read only), the grey line shows it (software through safe_text, at most 40
characters) and takes no height without a hint; the window still fits 1280x720 in all languages.
Calls and values invented (MD<n>xxx)."""
import time
import unittest
from unittest import mock

from cfg_tmpdir import TmpDataDirMixin
import UserDB.UserDBmain, userdb_boot  # noqa: F401  the USER_DB singleton loads here, not in a test's temp dir
from gui.UserDB.mail_hint_text import mail_hint_text, SW_MAX

HINT = {'sw': '2.127.80', 'cs': 4, 'f': '7N', 'a': 0}
TS = time.mktime((2026, 12, 24, 12, 0, 0, 0, 0, -1))


def tr(key):
    from fnc.str_fnc import get_strTab
    return get_strTab(key, 0)


def store(db, call='MD1ABX', hint=None):
    from UserDB import userdb_mail_hint as mh
    mh.reset()
    return mh.store_mail_hint(db, call, dict(hint or HINT), TS)


class TestText(unittest.TestCase):
    def test_line_and_empty(self):
        text = mail_hint_text(dict(HINT, ts=TS), tr)
        self.assertEqual(text, tr('udb_mail_hint_line').format('24.12.2026', '2.127.80, 7PLUS, FWDNEG'))
        self.assertIn('unbestätigt', text)
        for none in (None, {}, {'sw': ''}, 'x'):
            self.assertEqual(mail_hint_text(none, tr), '')

    def test_software_safe_and_short(self):
        text = mail_hint_text({'sw': 'A\x1b[2J' + 'x' * 80, 'f': 'Z', 'ts': True}, tr)
        self.assertNotIn('\x1b', text)
        sw = text.split(': ', 1)[1]
        self.assertLessEqual(len(sw), SW_MAX)
        self.assertIn('?', text.split(': ')[0])        # a bad date is no date


class TestFacade(TmpDataDirMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        import threading
        from core.ui_port import LocalClient
        from test_ui_port_s2_facade import fake_core
        import UserDB.userdb_ui_port  # noqa: F401  registers userdb.*
        from UserDB.UserDBmain import UserDB as UserDBClass
        self.db = UserDBClass()
        self.db.get_entry('MD1ABX', add_new=True)
        self.core = fake_core()
        self.core.get_userDB = lambda: self.db
        self.addCleanup(self.core.ui_jobs.stop, 2.0)
        self.core.ui_tasker_thread = threading.current_thread()
        self.admin = LocalClient(self.core)

    def test_entry_gives_the_checked_hint(self):
        self.assertEqual(self.admin.query('userdb.entry', call='MD1ABX')['mail_hint'], {})
        self.assertTrue(store(self.db))
        got = self.admin.query('userdb.entry', call='md1abx')['mail_hint']
        self.assertEqual(dict(got), {'sw': '2.127.80', 'f': '7N', 'cs': 4, 'a': 0, 'ts': float(TS)})

    def test_broken_hint_gives_nothing(self):
        ent = self.db.get_entry('MD1ABX', add_new=False)
        for raw in ({'sw': 'x y', 'cs': 4, 'src': 'mail', 'ts': 1.0}, {'sw': '1.0', 'cs': 4, 'src': 'web'}, 'kaputt',
                    {'sw': '1.0', 'cs': 99, 'src': 'mail', 'ts': 1.0}):
            with self.subTest(raw=raw):
                ent.mail_hint = raw
                self.assertEqual(self.admin.query('userdb.entry', call='MD1ABX')['mail_hint'], {})

    def test_source_error_costs_no_entry(self):
        store(self.db)
        with mock.patch('UserDB.userdb_mail_hint.mail_hint_of', side_effect=RuntimeError('x')), \
                self.assertLogs('PoPT', 'WARNING'):
            got = self.admin.query('userdb.entry', call='MD1ABX')
        self.assertEqual((got['call_str'], got['mail_hint']), ('MD1ABX', {}))

    def test_read_only(self):
        from UserDB.userdb_fields import SET_FIELDS
        self.assertNotIn('mail_hint', SET_FIELDS)


class TestWindow(TmpDataDirMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        from test_gui_userdb_mh_fit import TestUserDBAndMHFit
        self.base = TestUserDBAndMHFit('test_mh_window_other_themes')     # its setUp: Tk, filled user DB, main window
        self.base.setUp()
        self.addCleanup(self.base.doCleanups)

    def open(self, call):
        from gui.UserDB.guiUserDB import UserDB
        win = UserDB(self.base.rw)
        win._select_entry_fm_key(call)
        win.update()
        self.addCleanup(self.base._close, win)
        return win

    def test_grey_line_only_with_a_hint(self):
        win = self.open('MD1ABX')
        self.assertFalse(win._mail_hint_label.winfo_ismapped())
        self.base._close(win)
        self.assertTrue(store(self.base.udb))
        win = self.open('MD1ABX')
        self.assertTrue(win._mail_hint_label.winfo_ismapped())
        self.assertIn('2.127.80', win._mail_hint_label.cget('text'))
        self.assertEqual(str(win._mail_hint_label.cget('foreground')), 'gray45')
        win._select_entry_fm_key('MD2ACX')
        win.update()
        self.assertFalse(win._mail_hint_label.winfo_ismapped())

    def test_fits_with_a_hint(self):
        from gui.UserDB.guiUserDB import UserDB
        store(self.base.udb, hint=dict(HINT, sw='9' * 20 + '.' + '9' * 19))

        def make():
            win = UserDB(self.base.rw)
            win._select_entry_fm_key('MD1ABX')
            return win
        self.base._fit('userdb_mail_hint', make)


if __name__ == '__main__':
    unittest.main()
