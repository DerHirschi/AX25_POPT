import cli  # noqa: F401
"""DEV-Telnet GUI phase: user DB section "Telnet access" (T4.2) and the telnet string table."""
import gc
import glob
import logging
import os
import re
import unittest
from types import SimpleNamespace
from tests.display_ok import display_ok

try:      # Tk objects freed in the main thread (else a later test's thread frees them and hangs, RECHTE>TELNET-5)
    import tk_main_thread_gc  # noqa: F401
except ImportError:                  # tests/ not on sys.path (plain python -m unittest from the root)
    from tests import tk_main_thread_gc  # noqa: F401

from ax25.ax25_ports.telnet import telnet_auth
from gui.UserDB import telnet_access_model as tam


def get(key):
    return key


class TestAccessModel(unittest.TestCase):
    def test_sentences(self):
        self.assertEqual(tam.access_sentence(get, None), ('off', 'tn_state_no_entry'))
        state = dict(mode='off', pw_set=False, pw_date='', blocked=False)
        self.assertEqual(tam.access_sentence(get, state), ('off', 'tn_state_off'))
        state = dict(mode='password', pw_set=True, pw_date='18.12.26', blocked=False)
        self.assertEqual(tam.access_sentence(lambda k: k + '{}' if k == 'tn_state_pw_ok' else k, state),
                         ('up', 'tn_state_pw_ok18.12.26'))
        state['pw_date'] = ''
        self.assertEqual(tam.access_sentence(get, state), ('up', 'tn_state_pw_nodate'))
        state['pw_set'] = False
        self.assertEqual(tam.access_sentence(get, state), ('wait', 'tn_state_pw_missing'))
        self.assertEqual(tam.access_sentence(get, dict(state, mode='call')), ('wait', 'tn_state_call'))
        self.assertEqual(tam.access_sentence(get, dict(state, mode='call', blocked=True)),
                         ('down', 'tn_state_blocked'))

    def test_selected_mode_not_saved_yet(self):
        state = dict(mode='off', pw_set=False, pw_date='', blocked=False)
        self.assertEqual(tam.access_sentence(get, state, 'call'), ('wait', 'tn_state_call tn_state_unsaved'))
        self.assertEqual(tam.access_sentence(get, state, 'off'), ('off', 'tn_state_off'))

    def test_labels_and_base_call(self):
        labels = tam.mode_labels(get)
        self.assertEqual([m for m, _t in labels], list(telnet_auth.TN_ACCESS_MODES))
        self.assertEqual(tam.mode_from_label(get, 'tn_mode_call'), 'call')
        self.assertEqual(tam.mode_from_label(get, 'unknown'), 'off')
        self.assertEqual(tam.base_call('md2saw-3'), 'MD2SAW')


class TestTelnetStrings(unittest.TestCase):
    def test_all_keys_complete_in_all_languages(self):
        from cfg.string_tab_telnet import STR_TABLE_TELNET, _TR_TELNET, _DE_EN
        from cfg.string_tab import STR_TABLE
        self.assertEqual(set(_TR_TELNET) - set(_DE_EN), set())
        for key, texts in STR_TABLE_TELNET.items():
            self.assertEqual(len(texts), 11, key)
            self.assertTrue(all(texts), key)
            self.assertEqual(len({t.count('{}') for t in texts}), 1, key)
            self.assertEqual(STR_TABLE[key], texts, key)
            self.assertIn(key, _TR_TELNET, key)
            self.assertEqual(len(_TR_TELNET[key]), 9, key)

    def test_used_keys_exist(self):
        """ every tn_/pset_ key the telnet and port pages use has its text - in the table get_strTab reads
        (STR_TABLE: string_tab_telnet and the others, e.g. GCV-11's pset_state_unknown in string_tab_gui_r83);
        a key without text anywhere stays red """
        from cfg.string_tab import STR_TABLE
        files = glob.glob('gui/UserDB/*telnet*.py') + glob.glob('gui/settings/port_settings/*.py') + \
            ['gui/settings/guiPortSettings.py', 'ax25/ax25_ports/telnet/telnet_auth.py',
             'ax25/ax25_ports/telnet/config.py', 'UserDB/rights_manager.py']
        used = set()
        for path in files:
            with open(path, encoding='utf-8') as file:
                used.update(re.findall(r"'((?:tn|pset)_[a-z0-9_]+)'", file.read()))
        self.assertTrue(used)
        self.assertEqual(sorted(used - set(STR_TABLE)), [])


class FakeUserDB:
    def __init__(self):
        self.db = {'MD2SAW': SimpleNamespace(call_str='MD2SAW', blocked=False)}
        self.saved = 0

    def get_entry(self, call, add_new=True):
        if call not in self.db and add_new:
            self.db[call] = SimpleNamespace(call_str=call, blocked=False)
        return self.db.get(call)

    def save_data(self):
        self.saved += 1


class _Records(logging.Handler):
    def __init__(self):
        super().__init__()
        self.lines = []

    def emit(self, record):
        self.lines.append(record.getMessage())


class TestTelnetAccessFrame(unittest.TestCase):
    PW = 'Geheim#42x'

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
        # Tk variables must die in the main thread: collected later in a port thread of another test,
        # each one waits up to 1 s for the Tk main loop (slowed TestTelnetEndToEnd, round 13).
        gc.collect()

    def setUp(self):
        from gui.UserDB.guiUserDB_telnet import TelnetAccessFrame
        self.db = FakeUserDB()
        self.msgs = []
        from userdb_facade_bench import facade_for          # Fern-S2 order 7: the frame works through the facade
        gui = SimpleNamespace(user_db=facade_for(self.db),
                              _root_win=SimpleNamespace(sysMsg_to_monitor=self.msgs.append))
        self.frame = TelnetAccessFrame(self.root, gui)
        self.records = _Records()
        logging.getLogger().addHandler(self.records)
        from cfg.logger_config import logger
        logger.addHandler(self.records)

    def tearDown(self):
        from cfg.logger_config import logger
        logger.removeHandler(self.records)
        logging.getLogger().removeHandler(self.records)
        self.frame.destroy()
        del self.frame
        gc.collect()

    def test_no_entry_disables(self):
        self.frame.load(None)
        self.assertEqual(str(self.frame._set_btn.cget('state')), 'disabled')
        self.assertIn('○', self.frame._state_label.cget('text'))

    def test_password_dialog_sets_hash_never_plain_text(self):
        entry = self.db.db['MD2SAW']
        self.frame.load(entry)
        self.frame._open_dialog()
        dialog = self.frame._dialog
        dialog._pw1.set(self.PW)
        dialog._pw2.set('other')
        dialog._save()                                  # mismatch: nothing stored
        self.assertIsNone(getattr(entry, 'telnet_pw_hash', None))
        self.assertIn('✕', dialog._error.cget('text'))
        self.assertEqual(dialog._pw2.get(), '')
        dialog._pw1.set('abc')
        dialog._pw2.set('abc')
        dialog._save()                                  # too short
        self.assertIsNone(getattr(entry, 'telnet_pw_hash', None))
        dialog._pw1.set(self.PW)
        dialog._pw2.set(self.PW)
        dialog._save()
        self.assertIsNone(self.frame._dialog)
        self.assertEqual(entry.telnet_access, 'password')
        self.assertTrue(telnet_auth.verify_password(self.PW, entry.telnet_pw_hash))
        for value in vars(entry).values():
            self.assertNotIn(self.PW, str(value))
        for line in self.records.lines + self.msgs:
            self.assertNotIn(self.PW, line)
        self.assertEqual(len(self.msgs), 1)
        self.assertIn('●', self.frame._state_label.cget('text'))
        self.assertEqual(str(self.frame._clear_btn.cget('state')), 'normal')

    def test_mode_applied_on_save_and_clear(self):
        entry = self.db.db['MD2SAW']
        self.frame.load(entry)
        labels = dict(tam.mode_labels(self.frame._get))
        self.frame._mode_var.set(labels['call'])
        self.frame._show_state()
        self.assertIsNone(getattr(entry, 'telnet_access', None))     # not before "Save"
        self.frame.save()
        self.assertEqual(entry.telnet_access, 'call')
        # password set, then removed: access goes off
        replies = []                                    # Fern-S2 order 7: the dialog's answer after the core
        self.frame._password_entered(self.PW, replies.append)
        self.assertEqual((replies, entry.telnet_access), ([''], 'password'))
        from unittest.mock import patch
        with patch('gui.UserDB.guiUserDB_telnet.messagebox.askyesno', return_value=True):
            self.frame._clear_password()
        self.assertIsNone(entry.telnet_pw_hash)
        self.assertEqual(entry.telnet_access, 'off')
        self.assertEqual(self.frame._mode_var.get(), labels['off'])

    def test_ssid_entry_uses_base_call(self):
        entry = SimpleNamespace(call_str='MD2SAW-3', blocked=False)
        self.frame.load(entry)
        self.assertIn('MD2SAW', self.frame.cget('text'))
        replies = []
        self.frame._password_entered(self.PW, replies.append)
        self.assertEqual((replies, self.db.db['MD2SAW'].telnet_access), ([''], 'password'))
        self.assertNotIn('MD2SAW-3', self.db.db)


if __name__ == '__main__':
    unittest.main()
