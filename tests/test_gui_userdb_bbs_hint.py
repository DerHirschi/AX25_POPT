import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""DEV-UserDB: BAYCOM hint next to the BBS login type in the User-DB window (P19 review SOLL-1, DEV-Security).

The hint is shown only while BAYCOM is chosen for the BBS login: BAYCOM only stops guessing, not listening on the
air. The logic runs on real Tk variables; the full window is not built.
"""
import unittest
from types import SimpleNamespace

import tkinter as tk

from test_gui_ap9b_windows import _tk_root


class BbsBaycomHintTest(unittest.TestCase):
    def setUp(self):
        from gui.UserDB.guiUserDB import UserDB
        from fnc.str_fnc import get_strTab
        self.root = _tk_root()
        self.addCleanup(self.root.destroy)
        self.win = SimpleNamespace(
            _bbs_pw_type_var=tk.StringVar(self.root, value='OFF'),
            _bbs_pw_hint_var=tk.StringVar(self.root, value=''),
            _getTabStr=lambda key: get_strTab(key, 0),
        )
        self.win._bbs_pw_type_var.trace_add('write', lambda *_: UserDB._update_bbs_pw_hint(self.win))

    def test_hint_only_while_baycom(self):
        self.assertEqual(self.win._bbs_pw_hint_var.get(), '')
        self.win._bbs_pw_type_var.set('BAYCOM')
        hint = self.win._bbs_pw_hint_var.get()
        self.assertIn('MD5', hint)
        self.assertIn('BAYCOM', hint)
        for other in ('MD5', 'OFF'):
            self.win._bbs_pw_type_var.set(other)
            self.assertEqual(self.win._bbs_pw_hint_var.get(), '', other)

    def test_text_in_all_languages(self):
        from cfg.string_tab_userdb import STR_TABLE_USERDB
        texts = STR_TABLE_USERDB['userdb_bbs_baycom_hint']
        self.assertEqual(len(texts), 11)
        for text in texts:
            self.assertTrue(text.startswith('BAYCOM') and 'MD5' in text, text)


if __name__ == '__main__':
    unittest.main()
