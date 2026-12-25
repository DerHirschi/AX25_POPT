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


class _FacadeUserDB:
    """ Fern-S2 order 7: what the rights tab asks the facade (gui/UserDB/userdb_access.UserDbAccess); access() as
        userdb.access computes it (rights_manager.inherited_rights on the fake User-DB) """

    def __init__(self, db):
        self._db = db
        self.calls = []

    def access(self, call):
        from UserDB.rights_manager import inherited_rights
        level, custom = inherited_rights(self._db, call)
        base = str(call).upper().split('-')[0]
        base_entry = self._db.get_entry(base) if base != str(call).upper() else None
        return {'inherited': {'level': level, 'custom': custom, 'from_base': bool(getattr(base_entry, 'rights', None))},
                'auth_password': '', 'telnet': None, 'sysweb': None}

    def call(self, name, done=None, /, **args):
        self.calls.append((name, args))
        if done is not None:
            done(True, '')
        return 1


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
        for p in (mock.patch.object(type(rights_manager.POPT_CFG), 'global_rights', new_callable=mock.PropertyMock,
                                    return_value={'default_level': 'basic'}),):
            p.start()
            self.addCleanup(p.stop)
        self.gui = SimpleNamespace(style_name='default', current_ent=None, user_db=_FacadeUserDB(db))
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
        from cfg.popt_config import POPT_CFG
        from fnc.str_fnc import get_strTab
        for right in CLI_FUNCTION_RIGHTS:
            self.assertIn(right, self.tab._vars_wo)
            # RECHTE-20: the text in the GUI language, like the level editor ('func_right_<key>')
            self.assertEqual(self.tab._get_function_name(right),
                             get_strTab('func_right_' + right, POPT_CFG.get_guiCFG_language()))
        self.base.rights = {'no_login': ['QUIT', 'mesh_console'], 'with_login': ['routing_sysop', 'XYZOTHER']}
        self.load(self.base)
        self.assertTrue(self.tab._vars_wo['mesh_console'][0].get())
        self.tab.save()
        self.assertIn('mesh_console', self.base.rights['no_login'])
        self.assertEqual(set(self.base.rights['with_login']), {'routing_sysop', 'XYZOTHER'})

    def test_all_without_login_ticks_only_basic(self):
        """ RECHTE>USERDB-2: 'admin' has 'all' without login; N54 gives without login only the no_login list of
        'basic'. The boxes show that, so a click (-> Custom) no longer stores every function right without login. """
        from cfg.popt_config import POPT_CFG
        from cli.cli_const import CLI_FUNCTION_RIGHTS
        basic = {f for f in POPT_CFG.right_level_tab['basic']['no_login'] if f != 'all'}
        self.assertIn('all', POPT_CFG.right_level_tab['admin']['no_login'])
        self.load(self.base)                                       # level 'admin'
        ticked_wo = {f for f, v in self.tab._vars_wo.items() if v[0].get()}
        self.assertEqual(ticked_wo, basic & set(self.tab._vars_wo))
        for right in CLI_FUNCTION_RIGHTS:
            with self.subTest(right=right):
                self.assertFalse(self.tab._vars_wo[right][0].get())
                self.assertTrue(self.tab._vars_w[right][0].get())   # after the login 'all' = everything
        self.tab._level_var.set('Custom')                          # what the first click does
        self.tab.save()
        self.assertFalse(set(self.base.rights['no_login']) & set(CLI_FUNCTION_RIGHTS))
        self.assertTrue(set(self.base.rights['no_login']) <= basic | {'all'})

    def test_userdb_sync_is_prp_admin_only(self):
        """ R64 (PRP>KOORDINATION-162): the PRP right userdb_sync (user DB sync, OPT 29) has the level admin -
        'extended' with 'all' after the login must not show it either (same rule as prp_admin) """
        import gui.UserDB.guiUserDB_rights as tab_mod
        self.assertIn('userdb_sync', tab_mod.PRP_ADMIN_ONLY)
        try:
            from prp.prp_const import PRP_FNC_USERDB_SYNC
        except ImportError:         # DEV-PRP's constant is not merged yet (feature/prp-r64-uds1)
            return
        self.assertEqual(PRP_FNC_USERDB_SYNC, 'userdb_sync')

    def test_prp_admin_only_with_level_admin_or_own_rights(self):
        """ RECHTE>USERDB-3: 'extended' has 'all' after the login, but PRP admin needs the level 'admin'
        (_prp_admin_allowed). The boxes must not show it, else one click (-> Custom) stores prp_admin. """
        import gui.UserDB.guiUserDB_rights as tab_mod
        prp = [f for f in tab_mod.PRP_ADMIN_ONLY if f in self.tab._vars_w]
        self.assertIn('prp_admin', prp)
        self.base.rights = 'extended'
        self.load(self.base)
        for f in prp:
            with self.subTest(right=f):
                self.assertFalse(self.tab._vars_w[f][0].get())
                self.assertFalse(self.tab._vars_wo[f][0].get())
        self.assertTrue(self.tab._vars_w['cli_esc'][0].get() or self.tab._vars_wo['cli_esc'][0].get())
        self.tab._level_var.set('Custom')
        self.tab.save()
        self.assertFalse(set(prp) & set(self.base.rights['with_login'] + self.base.rights['no_login']))
        self.base.rights = 'admin'                                 # the level 'admin': shown after the login
        self.load(self.base)
        self.assertTrue(self.tab._vars_w['prp_admin'][0].get())
        self.base.rights = {'no_login': [], 'with_login': ['all']}  # own rights with 'all': PRP admin counts
        self.load(self.base)
        self.assertTrue(self.tab._vars_w['prp_admin'][0].get())

    def test_level_chosen_drops_hidden_custom_names(self):
        self.base.rights = {'no_login': ['QUIT'], 'with_login': ['XYZOTHER']}
        self.load(self.base)
        self.tab._level_var.set('guest')
        self.tab._apply_level()
        self.tab._level_var.set('Custom')
        self.tab.save()
        self.assertNotIn('XYZOTHER', self.base.rights['with_login'])

    def test_notes_follow_the_shown_rights(self):
        """ R5' (DEV-Rechte): the tab says where the rights come from and what the rules make of them """
        t = self.tab._getTabStr
        text = lambda: self.tab._notes_label.cget('text')
        self.load(self.ssid)                                        # no own rights: base call MD1ABC (admin)
        self.assertIn(t('rights_note_from_base').format('MD1ABC'), text())
        self.base.rights = None
        self.load(self.base)                                        # base call without rights: default level
        self.assertIn(t('rights_note_from_default').format('basic'), text())
        self.tab._blocked_var.set(True)
        self.tab._update_notes()
        self.assertIn(t('rights_note_blocked'), text())
        self.tab._level_var.set('admin')
        self.tab._apply_level(event=object())                       # chosen by the sysop: own rights
        self.assertNotIn(t('rights_note_from_default').format('basic'), text())
        self.tab._on_cmd_select_wo()
        self.assertIn(t('rights_note_custom_base'), text())
        self.gui.current_ent = None
        self.tab._load_current()
        self.assertEqual(text(), '')


if __name__ == '__main__':
    unittest.main()
