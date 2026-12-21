"""DEV-UserDB G3 (CLI>USERDB-6, PRIO 19): SYS password in the User-DB editor only as 'set / not set'.

The stored sys_pw is never loaded into the (masked) field; the field only takes a new password, empty keeps
the stored one, 'Delete' clears it. CR/LF are removed everywhere, blanks stay, no limit below 256 (BPQ).
Logic only on a stand-in window; passwords invented.
"""
import unittest
from types import SimpleNamespace


class SysPwTest(unittest.TestCase):
    def window(self, new='', stored='', clear=False):
        from gui.UserDB.guiUserDB import UserDB
        shown = []
        win = SimpleNamespace(_getTabStr=lambda k: k, _sys_pw_clear=clear,
                              _sys_pw_var=SimpleNamespace(get=lambda: new, set=lambda v: None),
                              _sys_pw_state_var=SimpleNamespace(set=shown.append),
                              current_ent=SimpleNamespace(sys_pw=stored))
        win._pw_state_key = lambda c, a: UserDB._pw_state_key(win, c, a)
        win._update_sys_pw_state = lambda: UserDB._update_sys_pw_state(win)
        win.save = lambda: UserDB._save_sys_pw(win)
        win.clear = lambda: UserDB._clear_sys_pw(win)
        return win, shown

    def test_empty_field_keeps_stored_password(self):
        win, shown = self.window(new='', stored='a b c d e f')
        win.save()
        self.assertEqual(win.current_ent.sys_pw, 'a b c d e f')
        self.assertEqual(shown, ['userdb_pw_state_set'])

    def test_new_password_without_line_breaks_blanks_kept_no_limit(self):
        pw = ('ab cd\r\nef' * 40)                                    # 400 characters with blanks and CR/LF
        win, _ = self.window(new=pw, stored='old')
        win.save()
        self.assertEqual(win.current_ent.sys_pw, pw.replace('\r', '').replace('\n', ''))
        self.assertGreaterEqual(len(win.current_ent.sys_pw), 256)
        self.assertIn(' ', win.current_ent.sys_pw)

    def test_delete(self):
        win, shown = self.window(new='ignored', stored='a b c d e f')
        win.clear()
        self.assertEqual(shown, ['userdb_pw_state_clear'])
        win._sys_pw_clear = True                                     # SimpleNamespace: set by clear() as well
        win.save()
        self.assertEqual(win.current_ent.sys_pw, '')
        self.assertFalse(win._sys_pw_clear)
        self.assertEqual(shown[-1], 'userdb_pw_state_unset')

    def test_state_never_shows_the_password(self):
        win, shown = self.window(stored='q7Wm2xPz4')
        win._update_sys_pw_state()
        self.assertEqual(shown, ['userdb_pw_state_set'])
        self.assertNotIn('q7Wm2xPz4', ''.join(shown))


if __name__ == '__main__':
    unittest.main()
