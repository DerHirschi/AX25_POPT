import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""DEV-UserDB: rights tab of the User-DB window (gui/UserDB/guiUserDB_rights.py), review R17 M2 / R17b U-S1.

Entries without own rights show the inherited rights; saved unchanged they stay 'not set' (None), any choice
of the sysop is stored explicitly. Calls invented (MD<n>xxx); the User-DB is a fake, nothing is written.
"""
import unittest
from types import SimpleNamespace
from unittest import mock

from test_gui_ap9b_windows import _tk_root


class _FakeDB:
    def __init__(self, entries):
        self.db = entries

    def get_entry(self, call_str, add_new=True, with_ssid=False):
        call_str = str(call_str).upper()
        return self.db.get(call_str) or self.db.get(call_str.split('-')[0])


class RightsTabTest(unittest.TestCase):
    def setUp(self):
        from UserDB.UserDBmain import Client
        import gui.UserDB.guiUserDB_rights as tab_mod
        from UserDB import rights_manager
        self.root = _tk_root()
        self.addCleanup(self.root.destroy)
        self.base, self.ssid = Client(), Client()
        self.base.call_str, self.ssid.call_str = 'MD1ABC', 'MD1ABC-7'
        self.base.rights = 'admin'
        db = _FakeDB({'MD1ABC': self.base, 'MD1ABC-7': self.ssid})
        for p in (mock.patch.object(tab_mod, 'USER_DB', db),
                  mock.patch.object(type(rights_manager.POPT_CFG), 'global_rights', new_callable=mock.PropertyMock,
                                    return_value={'default_level': 'basic'})):
            p.start()
            self.addCleanup(p.stop)
        self.gui = SimpleNamespace(style_name='default', current_ent=None, get_userDB=lambda: None)
        self.tab = tab_mod.GUI_PRP_Rights(self.root, self.gui)
        self.tab._telnet_frame = mock.Mock()

    def load(self, entry):
        self.gui.current_ent = entry
        self.tab._load_current()

    def test_inherited_level_saved_unchanged_stays_not_set(self):
        self.load(self.ssid)
        self.assertEqual(self.tab._level_var.get(), 'admin')        # shows the base call's level
        self.tab.save()
        self.assertIsNone(self.ssid.rights)
        self.load(self.base)                                       # own rights: stored as they are
        self.tab.save()
        self.assertEqual(self.base.rights, 'admin')

    def test_choice_is_stored_explicitly(self):
        self.load(self.ssid)
        self.tab._level_var.set('guest')
        self.tab.save()
        self.assertEqual(self.ssid.rights, 'guest')
        self.base.rights = None                                    # default level shown for the base call
        self.load(self.base)
        self.assertEqual(self.tab._level_var.get(), 'basic')
        self.tab.save()
        self.assertIsNone(self.base.rights)

    def test_own_level_equal_to_base_stays_explicit(self):
        # R17b U-S1: before, an SSID's own 'admin' (= base call's) became 'not set' on save and would follow
        # the base call later; a default level set on purpose on the base call was dropped the same way
        self.ssid.rights = 'admin'
        self.load(self.ssid)
        self.tab.save()
        self.assertEqual(self.ssid.rights, 'admin')
        self.base.rights = 'basic'
        self.load(self.base)
        self.tab.save()
        self.assertEqual(self.base.rights, 'basic')

    def test_function_rights_survive_load_and_save(self):
        """ USERDB>RECHTE-2 (3): custom rights with mesh_console (and a name without a check box) -> load ->
        save -> still there; the function rights have a check box with their text """
        from cli.cli_const import CLI_FUNCTION_RIGHTS
        for right, text in CLI_FUNCTION_RIGHTS.items():
            self.assertIn(right, self.tab._vars_wo)
            self.assertEqual(self.tab._get_function_name(right), text)
        self.base.rights = {'no_login': ['QUIT', 'mesh_console'], 'with_login': ['routing_sysop', 'XYZOTHER']}
        self.load(self.base)
        self.assertTrue(self.tab._vars_wo['mesh_console'][0].get())
        self.tab.save()
        self.assertIn('mesh_console', self.base.rights['no_login'])
        self.assertEqual(set(self.base.rights['with_login']), {'routing_sysop', 'XYZOTHER'})

    def test_level_chosen_drops_hidden_custom_names(self):
        self.base.rights = {'no_login': ['QUIT'], 'with_login': ['XYZOTHER']}
        self.load(self.base)
        self.tab._level_var.set('guest')
        self.tab._apply_level()
        self.tab._level_var.set('Custom')
        self.tab.save()
        self.assertNotIn('XYZOTHER', self.base.rights['with_login'])


if __name__ == '__main__':
    unittest.main()
