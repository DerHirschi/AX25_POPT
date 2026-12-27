"""
R72 PRIO 109 (setup check, berichte/SKIZZE_PRUEFREGELN_PRIO108_109.md P1-P6): FS private files and waiting uploads.

  share_off      private on, the file area off: PRIVAT/ never shown                       WARN  settings/ft_share
  no_pw          a folder with files, no SYS password for its station (base nor SSID)     WARN  userdb
  ssid_pw        the base call without, an SSID with its own SYS password: that login
                 (get_auth_password: base first, else the entry) sees the base's files     WARN  userdb
  no_release     nobody with a SYS password has file_sysop                                 INFO  userdb:rights
  locked         remote control locked: PRIVAT/ shut                                       INFO  (no button)
  plain          private is not confidential on the air (Security MUSS)                    INFO  settings/ft_share
  upload_silent  uploads wait, the notice ft_upload (or all notices) off                   INFO  settings/notify
P7 (share_max_file_kb 0) dropped: 0 is the largest size, never shut (cfg/ft_cfg.py).
"""
import unittest
from types import SimpleNamespace
from unittest import mock

from core.wizard import setup_check as sc

ON = {'share_enabled': True, 'share_private_enabled': True}
NOTIFY_ON = {'enabled': True, 'categories': {'ft_upload': True}}


def _keys(findings):
    return [(f.text_key, f.args, f.fix, f.area) for f in findings]


def _ck(ft, facts=None, notify=NOTIFY_ON):
    return _keys(sc._check_ft_private(ft, notify, facts))


class TestRules(unittest.TestCase):
    def test_off_says_nothing(self):
        self.assertEqual(_ck({}), [])
        self.assertEqual(_ck({'share_enabled': True}, {'no_pw': ['MD1ABC'], 'release': 0, 'locked': True}), [])

    def test_share_off(self):
        out = _ck({'share_private_enabled': True}, {'no_pw': ['MD1ABC']})
        self.assertEqual(out, [('wz_ck_fsp_share_off', (), 'settings', 'ft_share'),
                               ('wz_ck_fsp_plain', (), 'settings', 'ft_share')])   # no_pw only once FS is on

    def test_plain_only(self):
        self.assertEqual(_ck(ON, {}), [('wz_ck_fsp_plain', (), 'settings', 'ft_share')])
        self.assertEqual(_ck(ON, None), [('wz_ck_fsp_plain', (), 'settings', 'ft_share')])   # facts not known

    def test_no_pw_listed(self):
        out = _ck(ON, {'no_pw': ['MD1ABC', 'MD2ABC', 'MD3ABC', 'MD4ABC']})
        self.assertIn(('wz_ck_fsp_no_pw', ('MD1ABC, MD2ABC, MD3ABC (+1)',), 'userdb', 'userdb'), out)

    def test_ssid_pw(self):
        out = _ck(ON, {'ssid_pw': {'MD1ABC': ['MD1ABC-7']}})
        self.assertIn(('wz_ck_fsp_ssid_pw', ('MD1ABC-7', 'MD1ABC', 'MD1ABC'), 'userdb', 'userdb'), out)

    def test_release(self):
        self.assertIn(('wz_ck_fsp_no_release', (), 'userdb', 'rights'), _ck(ON, {'release': 0}))
        for known in (1, None):
            self.assertNotIn('wz_ck_fsp_no_release', [k for k, *_ in _ck(ON, {'release': known})])

    def test_locked(self):
        self.assertIn(('wz_ck_fsp_locked', (), '', 'security'), _ck(ON, {'locked': True}))
        self.assertNotIn('wz_ck_fsp_locked', [k for k, *_ in _ck(ON, {'locked': False})])

    def test_upload_silent(self):
        ft = {'share_enabled': True}
        hit = [('wz_ck_fsp_upload_silent', (2,), 'settings', 'notify')]
        self.assertEqual(_ck(ft, {'uploads': 2}, {'enabled': True, 'categories': {'ft_upload': False}}), hit)
        self.assertEqual(_ck(ft, {'uploads': 2}, {'enabled': False, 'categories': {'ft_upload': True}}), hit)
        self.assertEqual(_ck(ft, {'uploads': 2}, NOTIFY_ON), [])             # counter-check: it is heard
        self.assertEqual(_ck(ft, {'uploads': 0}, {'enabled': False}), [])    # nothing waits
        self.assertEqual(_ck(ft, {'uploads': 2}, None), [])                  # notify config not known
        self.assertEqual(_ck(ft, {'uploads': True}, {'enabled': False}), [])  # no count

    def test_through_check_setup(self):
        out = sc.check_setup({}, {}, [], '', ft_cfg=dict(ON), notify_cfg=NOTIFY_ON,
                             ft_private={'no_pw': ['MD1ABC']})
        self.assertIn('wz_ck_fsp_no_pw', [f.text_key for f in out])


class _Entry:
    def __init__(self, pw=None):
        self.auth_password = pw


class TestFacts(unittest.TestCase):
    def _facts(self, ft, db, folders=(), uploads=(), right=lambda c: False, locked=False):
        udb = SimpleNamespace(db=db)
        with mock.patch('ax25.ax25_ft.share_private.list_all', return_value=[(c, None) for c in folders]), \
                mock.patch('ax25.ax25_ft.share_upload.list_uploads', return_value=list(uploads)), \
                mock.patch('UserDB.UserDBmain.USER_DB', udb), \
                mock.patch('UserDB.rights_manager.PRPRightsManager.is_cli_right',
                           side_effect=lambda c, n, *a: right(c)), \
                mock.patch('UserDB.rights_manager.remote_control_locked', return_value=locked):
            return sc.private_facts(ft)

    def test_fs_off(self):
        self.assertIsNone(sc.private_facts({}))
        self.assertIsNone(sc.private_facts(None))

    def test_only_uploads_without_private(self):
        out = self._facts({'share_enabled': True}, {}, uploads=[('MD5ABC', None)] * 3)
        self.assertEqual(out, {'uploads': 3})

    def test_folders_passwords_rights(self):
        db = {'MD1ABC': _Entry('x'), 'MD2ABC': _Entry(), 'MD2ABC-7': _Entry('y'), 'MD3ABC-1': _Entry(),
              'MD4ABC': _Entry('z')}
        out = self._facts(ON, db, folders=['MD1ABC', 'MD2ABC', 'MD3ABC', 'MD3ABC'],
                          right=lambda c: c == 'MD4ABC', locked=True)
        self.assertEqual(out['folders'], ['MD1ABC', 'MD2ABC', 'MD3ABC'])
        self.assertEqual(out['no_pw'], ['MD3ABC'])                  # neither MD3ABC nor an SSID has one
        self.assertEqual(out['ssid_pw'], {'MD2ABC': ['MD2ABC-7']})   # MD1ABC has its own: no finding
        self.assertEqual(out['release'], 1)
        self.assertIs(out['locked'], True)
        self.assertEqual(out['uploads'], 0)

    def test_password_values_never_in_the_facts(self):
        out = self._facts(ON, {'MD2ABC-7': _Entry('secret1')}, folders=['MD2ABC'])
        self.assertNotIn('secret1', repr(out))

    def test_userdb_error_leaves_the_part_out(self):
        with mock.patch('ax25.ax25_ft.share_private.list_all', side_effect=OSError('x')), \
                mock.patch('ax25.ax25_ft.share_upload.list_uploads', return_value=[]), \
                mock.patch('UserDB.rights_manager.remote_control_locked', return_value=False):
            out = sc.private_facts(ON)
        self.assertEqual(out, {'uploads': 0, 'locked': False})

    def test_check_popt_cfg_reads_them(self):
        with mock.patch.object(sc, 'private_facts', return_value={'no_pw': ['MD1ABC']}) as pf, \
                mock.patch('cfg.popt_config.POPT_CFG.get_ft_cfg', return_value=dict(ON)):
            out = sc.check_popt_cfg()
        pf.assert_called_once()
        self.assertIn('wz_ck_fsp_no_pw', [f.text_key for f in out])


class TestCenter(unittest.TestCase):
    def test_fix_targets(self):
        from gui.wizard.center_app import fix_target
        F = sc.Finding
        self.assertEqual(fix_target(F('warn', 'wz_ck_fsp_no_pw', (), sc.FIX_USERDB, 'userdb')), 'userdb')
        self.assertEqual(fix_target(F('info', 'wz_ck_fsp_no_release', (), sc.FIX_USERDB, 'rights')), 'userdb:rights')
        self.assertEqual(fix_target(F('warn', 'x', (), sc.FIX_SETTINGS, 'ft_share')), 'settings:ft_settings')
        self.assertEqual(fix_target(F('info', 'x', (), sc.FIX_SETTINGS, 'notify')), 'settings:notify_settings')
        self.assertEqual(fix_target(F('info', 'x', (), sc.FIX_SETTINGS, 'rgui')), 'settings:remote_gui_settings')

    def test_pages_exist(self):
        import inspect
        from gui.settings import guiSettingsMain
        src = inspect.getsource(guiSettingsMain)
        for page in ('ft_settings', 'notify_settings', 'remote_gui_settings'):
            self.assertIn(f"'{page}'", src)

    def test_userdb_opener(self):
        from gui.wizard.center_app import _open_assistant_shown
        win = object()
        manager = mock.Mock(userdb_win=win)
        gui = SimpleNamespace(toplevel_manager=manager)
        self.assertIs(_open_assistant_shown(gui, 'userdb:rights'), win)
        manager.open_user_db_win.assert_called_with(tab='rights')
        self.assertIs(_open_assistant_shown(gui, 'userdb'), win)
        manager.open_user_db_win.assert_called_with(tab='')
        self.assertIsNone(_open_assistant_shown(SimpleNamespace(toplevel_manager=None), 'userdb'))

    def test_manager_has_the_opener(self):
        # read as text: importing the manager needs the map widget (tkintermapview), not on every test host
        import ast
        import os
        path = os.path.join(os.path.dirname(__file__), '..', 'gui', 'guiMain', 'guiMain_ToplevelManager.py')
        with open(path, encoding='utf-8') as fh:
            tree = ast.parse(fh.read())
        found = [n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == 'open_user_db_win']
        self.assertEqual(len(found), 1)
        self.assertIn('tab', [a.arg for a in found[0].args.args])


class TestTexts(unittest.TestCase):
    KEYS = {'wz_ck_fsp_share_off': (), 'wz_ck_fsp_no_pw': ('MD1ABC',),
            'wz_ck_fsp_ssid_pw': ('MD1ABC-7', 'MD1ABC', 'MD1ABC'), 'wz_ck_fsp_no_release': (),
            'wz_ck_fsp_locked': (), 'wz_ck_fsp_plain': (), 'wz_ck_fsp_upload_silent': (3,)}

    def test_eleven_languages_and_args(self):
        from cfg.string_tab_wizard import STR_TABLE_WIZARD
        for key, args in self.KEYS.items():
            texts = STR_TABLE_WIZARD[key]
            self.assertEqual(len(texts), 11, key)
            for nr, text in enumerate(texts):
                self.assertLessEqual(len(text.format(*args)), 120, (key, nr))
        self.assertEqual(len(STR_TABLE_WIZARD['wz_sc_fix_userdb']), 11)

    def test_notify_names_the_category_as_the_page(self):
        from cfg.string_tab_wizard import STR_TABLE_WIZARD
        from gui.settings import notify_model
        for nr, text in enumerate(STR_TABLE_WIZARD['wz_ck_fsp_upload_silent']):
            self.assertIn(notify_model.category_label('ft_upload', nr).split(' (')[0], text)


if __name__ == '__main__':
    unittest.main()
