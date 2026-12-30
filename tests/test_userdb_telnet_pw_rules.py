import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
""" KOORDINATION>USERDB-72/73 (R58): the telnet password dialog of the User-DB window no longer checks the rules
itself - the core does (userdb.telnet_access_set -> rights_manager -> telnet_auth.apply_password). Each rule
violated on its own gives its error key through job_done; the dialog shows its text and keeps the input. Only an
empty field the dialog refuses itself: the core takes '' as "no new password". """
import gc
import os
import unittest
from types import SimpleNamespace
from tests.display_ok import display_ok

try:
    import tk_main_thread_gc  # noqa: F401
except ImportError:
    from tests import tk_main_thread_gc  # noqa: F401

from ax25.ax25_ports.telnet import telnet_auth
from test_telnet_gui import FakeUserDB

# one password per rule of telnet_auth.check_password_rules, each breaking only that rule
BROKEN = {
    'tn_pw_empty': '',
    'tn_pw_short': 'a' * (telnet_auth.MIN_PASSWORD_LEN - 1),
    'tn_pw_long': 'a' * (telnet_auth.MAX_PASSWORD_LEN + 1),
    'tn_pw_ctrl': 'Probe\x01Wort9',
    'tn_pw_space': ' ProbeWort9',
    'tn_pw_call': 'xMd2sAw-9Probe',     # the call of the entry (MD2SAW), case ignored (SECURITY-294 KANN 1)
}


class TestRulesOfTheCore(unittest.TestCase):
    def test_every_rule_has_a_case(self):
        for key, password in BROKEN.items():
            self.assertEqual(telnet_auth.check_password_rules(password, 'MD2SAW-3'), key, key)


class TestDialogShowsTheCoreError(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not display_ok():
            raise unittest.SkipTest('no display (use xvfb-run)')
        import tkinter as tk
        try:
            cls.root = tk.Tk()
        except tk.TclError:
            raise unittest.SkipTest('Tk not available')
        cls.root.withdraw()

    @classmethod
    def tearDownClass(cls):
        cls.root.destroy()
        del cls.root
        gc.collect()

    def setUp(self):
        from gui.UserDB.guiUserDB_telnet import TelnetAccessFrame
        from userdb_facade_bench import facade_for
        self.db = FakeUserDB()
        gui = SimpleNamespace(user_db=facade_for(self.db), _root_win=SimpleNamespace(sysMsg_to_monitor=lambda m: None))
        self.frame = TelnetAccessFrame(self.root, gui)
        self.addCleanup(self.frame.destroy)

    def test_facade_command_refuses_each_rule(self):
        access = self.frame._user_db_gui.user_db
        for key, password in BROKEN.items():
            if key == 'tn_pw_empty':
                continue                    # '' = no new password for the core; the dialog refuses it
            with self.subTest(key):
                got = []
                access.call('telnet_access_set', lambda ok, error: got.append((ok, error)), call='MD2SAW',
                            mode='password', password=password)
                access._owner.ui_collector.drain()
                self.assertEqual(got, [(False, key)])
                self.assertIsNone(getattr(self.db.db['MD2SAW'], 'telnet_pw_hash', None))

    def test_each_rule_shown_input_kept(self):
        self.frame.load(self.db.db['MD2SAW'])
        self.frame._open_dialog()
        dialog = self.frame._dialog
        for key, password in BROKEN.items():
            with self.subTest(key):
                dialog._pw1.set(password)
                dialog._pw2.set(password)
                dialog._save()
                self.assertIs(self.frame._dialog, dialog)                        # still open
                self.assertIn(dialog._get(key), dialog._error.cget('text'))
                self.assertEqual((dialog._pw1.get(), dialog._pw2.get()), (password, password))
                self.assertIsNone(getattr(self.db.db['MD2SAW'], 'telnet_pw_hash', None))
        dialog._pw1.set('Probe-Wort-77')
        dialog._pw2.set('other')
        dialog._save()                                                          # mismatch: checked here
        self.assertEqual(dialog._pw2.get(), '')
        self.assertIn(dialog._get('tn_pw_mismatch'), dialog._error.cget('text'))
        dialog.close()


if __name__ == '__main__':
    unittest.main()
