import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
""" SECURITY-294 KANN 1 (KOORDINATION, R60): a newly set telnet password must not contain the station's own base
call - case ignored, SSID of the call ignored - like gui_pw_call / web_pw_call. The check is in the core
(telnet_auth.check_password_rules), used by every way that sets one (rights_manager.set_telnet_access, the access
wizard). Stored passwords stay valid: logging in never checks the rules. """
import unittest
from types import SimpleNamespace

from ax25.ax25_ports.telnet import telnet_auth as auth
from cfg.string_tab import STR_TABLE

GOOD = 'Probe-Wort-77'


class TestRule(unittest.TestCase):
    def test_call_in_password_refused_case_and_ssid_ignored(self):
        for call in ('MD2XYZ', 'md2xyz', 'MD2XYZ-7', 'md2xyz-15'):
            for pw in ('MD2XYZ-geheim', 'xx-md2xyz-yy', 'pre_Md2XyZ', 'MD2XYZ-7abc'):
                with self.subTest(call=call, pw=pw):
                    self.assertEqual(auth.check_password_rules(pw, call), 'tn_pw_call')

    def test_other_call_or_part_of_call_ok(self):
        self.assertEqual(auth.check_password_rules('MD2XY-geheim', 'MD2XYZ'), '')     # only a part of the call
        self.assertEqual(auth.check_password_rules('MD3XYZ-geheim', 'MD2XYZ'), '')
        self.assertEqual(auth.check_password_rules('geheim-7-xyz', 'MD2XYZ-7'), '')   # the SSID alone is no call

    def test_without_call_unchanged(self):
        self.assertEqual(auth.check_password_rules('MD2XYZ-geheim'), '')
        self.assertEqual(auth.check_password_rules('MD2XYZ-geheim', ''), '')
        self.assertEqual(auth.check_password_rules('MD2XYZ-geheim', None), '')

    def test_older_rules_first(self):
        self.assertEqual(auth.check_password_rules('MD2', 'MD2'), 'tn_pw_short')
        self.assertEqual(auth.check_password_rules(' MD2XYZ-geheim', 'MD2XYZ'), 'tn_pw_space')

    def test_texts_in_every_language(self):
        texts = STR_TABLE['tn_pw_call']
        self.assertEqual(len(texts), len(STR_TABLE['tn_pw_space']))
        self.assertTrue(all(isinstance(t, str) and t for t in texts))


class TestSetPaths(unittest.TestCase):
    def test_apply_password_uses_the_entry_call(self):
        entry = SimpleNamespace(call_str='MD2XYZ')
        self.assertEqual(auth.apply_password(entry, 'md2xyz-geheim', iterations=1000), 'tn_pw_call')
        self.assertIsNone(getattr(entry, 'telnet_pw_hash', None))
        self.assertEqual(auth.apply_password(entry, GOOD, iterations=1000), '')
        self.assertTrue(entry.telnet_pw_hash)

    def test_apply_password_explicit_call(self):
        entry = SimpleNamespace()
        self.assertEqual(auth.apply_password(entry, 'xMD2XYZx', iterations=1000, call='MD2XYZ-1'), 'tn_pw_call')

    def test_rights_manager_refuses_keeps_old(self):
        from UserDB.rights_manager import PRPRightsManager
        from test_telnet_gui import FakeUserDB
        db = FakeUserDB()
        mgr = PRPRightsManager.__new__(PRPRightsManager)
        mgr._user_db = db
        self.assertEqual(mgr.set_telnet_access('MD2SAW-4', 'password', 'Probe-md2saw'), 'tn_pw_call')
        self.assertIsNone(getattr(db.db['MD2SAW'], 'telnet_pw_hash', None))
        self.assertEqual(db.saved, 0)

    def test_wizard_check(self):
        from core.wizard.access_wizard import check_telnet
        state = {'tn': 'password', 'call': 'MD2XYZ-3', 'tn_pw': 'MD2xyz-geheim', 'tn_pw2': 'MD2xyz-geheim'}
        self.assertEqual(check_telnet(state, {}), [('tn_pw', 'tn_pw_call', ())])
        state['tn_pw'] = state['tn_pw2'] = GOOD
        self.assertEqual(check_telnet(state, {}), [])


class TestStoredStayValid(unittest.TestCase):
    def test_login_with_old_password_containing_the_call(self):
        stored = auth.hash_password('MD2XYZ-alt-pw', 1000)       # set before the rule
        self.assertTrue(auth.verify_password('MD2XYZ-alt-pw', stored))


if __name__ == '__main__':
    unittest.main()
