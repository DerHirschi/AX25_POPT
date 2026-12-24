import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""DEV-Rechte: F-RM1 warning (decision DEV-Koordination 22.12., like TNN).

A function right in a no_login list counts on every way, also with a claimed call (radio, AXIP, L4). That
stays; the rights level editor and the rights tab of the User-DB warn and ask once when a writing or triggering
function right is put into the list without login. Dialogs are mocked; calls invented (MD<n>xxx).
"""
import unittest
from types import SimpleNamespace
from unittest import mock

from test_gui_ap9b_windows import _Case, _tk_root

WRITE = 'sched_admin'
READ = 'sched_view'


class ClassificationTest(unittest.TestCase):

    def test_every_function_right_is_classified_once(self):
        from cli.cli_const import CLI_FUNCTION_RIGHTS
        from core.rights.legacy import NO_LOGIN_READ_RIGHTS, NO_LOGIN_WARN_RIGHTS
        from prp.prp_const import PRP_FNC_TAB
        self.assertFalse(NO_LOGIN_WARN_RIGHTS & NO_LOGIN_READ_RIGHTS)
        for right in list(CLI_FUNCTION_RIGHTS) + list(PRP_FNC_TAB):
            self.assertIn(right, NO_LOGIN_WARN_RIGHTS | NO_LOGIN_READ_RIGHTS, f'{right}: classify it')

    def test_the_writing_rights(self):
        from core.rights.legacy import NO_LOGIN_WARN_RIGHTS
        for right in ('sched_admin', 'bbs_hold_release', 'bbs_hold_discard', 'prp_admin', 'routing_sysop',
                      'security_sysop', 'station_text', 'file_sysop', 'mesh_console', 'beacon_sysop'):
            self.assertIn(right, NO_LOGIN_WARN_RIGHTS)
        for right in ('sched_view', 'bbs_hold_view', 'gui_rem_mon'):
            self.assertNotIn(right, NO_LOGIN_WARN_RIGHTS)

    def test_no_login_warn_rights(self):
        from core.rights.legacy import no_login_warn_rights
        self.assertEqual(no_login_warn_rights(['QUIT', 'all', READ]), [])     # 'all' gives none without login
        self.assertEqual(no_login_warn_rights(['QUIT', WRITE, 'prp_admin']), ['prp_admin', WRITE])
        self.assertEqual(no_login_warn_rights({WRITE}), [WRITE])
        self.assertEqual(no_login_warn_rights(None), [])

    def test_notes(self):
        from core.rights.legacy import NOTE_NO_LOGIN_WRITE, entry_notes, level_notes
        levels = {'friends': {'no_login': ['QUIT', WRITE], 'with_login': []},
                  'safe': {'no_login': ['QUIT', READ], 'with_login': [WRITE]}}
        self.assertIn(NOTE_NO_LOGIN_WRITE, level_notes(levels, 'friends'))
        self.assertNotIn(NOTE_NO_LOGIN_WRITE, level_notes(levels, 'safe'))     # with login: no warning
        custom = {'no_login': ['bbs_hold_discard'], 'with_login': []}
        self.assertIn((NOTE_NO_LOGIN_WRITE, ()), entry_notes(custom, levels))
        self.assertNotIn((NOTE_NO_LOGIN_WRITE, ()), entry_notes({'no_login': [], 'with_login': [WRITE]}, levels))

    def test_texts_in_every_language(self):
        from cfg.string_tab import STR_TABLE
        for key in ('rights_note_no_login_write', 'rights_no_login_write_title', 'rights_no_login_write_ask'):
            texts = STR_TABLE[key]
            self.assertEqual(len(texts), len(STR_TABLE['ask_delete_level']), key)
            self.assertTrue(all(texts), key)
            self.assertNotIn(texts[1], texts[2:], key)              # translated, no English fallback
        for text in STR_TABLE['rights_no_login_write_ask']:
            self.assertIn('{}', text)
            self.assertIn('AXIP', text)
        self.assertIn('fälschbar', STR_TABLE['rights_note_no_login_write'][0])


class BeaconSysopTest(unittest.TestCase):
    """ PRIO 9 E3 (DEV-Koordination): beacon_sysop - in no factory level, sysop after login, warned without
        login, translated before DEV-CLI enters it in CLI_FUNCTION_RIGHTS """

    def test_beacon_sysop_ready(self):
        from cfg.default_config import getNew_RightLevelTab
        from cfg.string_tab import STR_TABLE
        from core.rights.registry import FUNCTION_RIGHTS, default_registry
        spec = default_registry().get(FUNCTION_RIGHTS['beacon_sysop'])
        self.assertEqual((spec.min_role, spec.needs_login, spec.local_only), ('admin', True, False))
        texts = STR_TABLE['func_right_beacon_sysop']
        self.assertEqual(len(texts), len(STR_TABLE['ask_delete_level']))
        self.assertTrue(all('(beacon_sysop)' in text for text in texts))
        self.assertNotIn(texts[1], texts[2:])
        for name, level in getNew_RightLevelTab().items():
            self.assertNotIn('beacon_sysop', level['no_login'] + level['with_login'], name)


class ConfirmTest(unittest.TestCase):

    def test_asks_with_the_names(self):
        from gui.gui_classes.guiCL_cmd_rights import confirm_no_login
        ask = mock.Mock(return_value=True)
        self.assertTrue(confirm_no_login(None, [WRITE], tr=lambda k: k + ' {}', get_text=str.upper, ask=ask))
        title, text = ask.call_args[0]
        self.assertEqual(title, 'rights_no_login_write_title {}')
        self.assertIn('SCHED_ADMIN', text)
        ask.return_value = False
        self.assertFalse(confirm_no_login(None, [WRITE], ask=ask))

    def test_nothing_to_ask_and_errors(self):
        from gui.gui_classes.guiCL_cmd_rights import confirm_no_login
        ask = mock.Mock(side_effect=RuntimeError('no display'))
        self.assertTrue(confirm_no_login(None, [], ask=ask))
        ask.assert_not_called()
        self.assertFalse(confirm_no_login(None, [WRITE], ask=ask))       # fail closed: not kept
        self.assertFalse(confirm_no_login(None, [WRITE], ask=mock.Mock(return_value=None)))


class LevelEditorWarnTest(_Case):
    LEVELS = {'guest': {'no_login': ['QUIT'], 'with_login': []},
              'basic': {'no_login': ['QUIT'], 'with_login': ['all']},
              'friends': {'no_login': ['QUIT', 'bbs_hold_discard'], 'with_login': []}}

    def setUp(self):
        super().setUp()
        self.gui_root.style_name = 'default'
        from cfg.popt_config import POPT_CFG
        import gui.guiRightLevelEditor as editor_mod
        patches = [
            mock.patch.object(type(POPT_CFG), 'right_level_tab', new_callable=mock.PropertyMock,
                              return_value={k: dict(v) for k, v in self.LEVELS.items()}),
            mock.patch.object(type(POPT_CFG), 'global_rights', new_callable=mock.PropertyMock,
                              return_value={'default_level': 'basic', 'remote_access_allowed': True}),
            mock.patch.object(POPT_CFG, 'set_right_level_tab'),
            mock.patch.object(POPT_CFG, 'set_global_rights'),
            mock.patch.object(POPT_CFG, 'request_save'),
            mock.patch.object(editor_mod, 'USER_DB'),
            mock.patch.object(editor_mod, 'messagebox'),
        ]
        mocks = [p.start() for p in patches]
        for p in patches:
            self.addCleanup(p.stop)
        self.msg = mocks[6]
        self.tm.open_window('right_level_editor')
        self.win = self.tm.right_level_win

    def tearDown(self):
        self.tm.destroy_win()
        super().tearDown()

    def no_box(self, level='friends'):
        return self.win._no_login_vars[level]

    def test_no_keeps_the_right_out(self):
        self.msg.askyesno.return_value = False
        self.no_box().toggle([WRITE])
        self.msg.askyesno.assert_called_once()
        self.assertIn('AXIP', self.msg.askyesno.call_args[0][1])
        self.assertNotIn(WRITE, self.no_box().get())
        self.assertNotIn(WRITE, self.win._levels['friends']['no_login'])

    def test_yes_saves_and_asks_only_once(self):
        self.msg.askyesno.return_value = True
        self.no_box().toggle([WRITE])
        self.assertIn(WRITE, self.win._levels['friends']['no_login'])
        self.assertIn(self.win._getTabStr('rights_note_no_login_write'), self.win._notes_text('friends'))
        self.no_box().toggle([WRITE])           # off
        self.no_box().toggle([WRITE])           # on again: no second question
        self.msg.askyesno.assert_called_once()
        self.assertIn(WRITE, self.win._levels['friends']['no_login'])

    def test_no_question_for_reading_rights_with_login_or_what_was_there(self):
        self.no_box().toggle([READ])
        self.no_box().toggle(['bbs_hold_discard'])      # stored before: off
        self.no_box().toggle(['bbs_hold_discard'])      # and on again
        self.win._with_login_vars['basic'].toggle([WRITE])
        self.msg.askyesno.assert_not_called()
        self.assertIn(READ, self.win._levels['friends']['no_login'])
        self.assertIn('bbs_hold_discard', self.win._levels['friends']['no_login'])
        self.assertIn(WRITE, self.win._levels['basic']['with_login'])


class _FakeDB:
    def __init__(self, entries):
        self.db = entries

    def get_entry(self, call_str, add_new=True, with_ssid=False):
        return self.db.get(str(call_str).upper().split('-')[0])


class UserDBTabWarnTest(unittest.TestCase):

    def setUp(self):
        from UserDB.UserDBmain import Client
        import gui.UserDB.guiUserDB_rights as tab_mod
        from UserDB import rights_manager
        self.root = _tk_root()
        self.addCleanup(self.root.destroy)
        self.entry = Client()
        self.entry.call_str = 'MD2ABC'
        self.entry.rights = {'no_login': ['QUIT', 'bbs_hold_release'], 'with_login': []}
        for p in (mock.patch.object(type(rights_manager.POPT_CFG), 'global_rights', new_callable=mock.PropertyMock,
                                    return_value={'default_level': 'basic'}),):
            p.start()
            self.addCleanup(p.stop)
        from userdb_facade_bench import facade_for         # Fern-S2 order 7: the tab reads through the facade
        self.gui = SimpleNamespace(style_name='default', current_ent=self.entry,
                                   user_db=facade_for(_FakeDB({'MD2ABC': self.entry})))
        self.tab = tab_mod.GUI_PRP_Rights(self.root, self.gui)
        self.tab._telnet_frame = mock.Mock()
        self.tab._load_current()
        self.ask = mock.patch('tkinter.messagebox.askyesno').start()
        self.addCleanup(mock.patch.stopall)

    def tick(self, right, value=True):
        self.tab._vars_wo[right][0].set(value)
        self.tab._on_cmd_select_wo()

    def test_no_unticks(self):
        self.ask.return_value = False
        self.tick(WRITE)
        self.ask.assert_called_once()
        self.assertFalse(self.tab._vars_wo[WRITE][0].get())

    def test_yes_keeps_and_asks_once(self):
        self.ask.return_value = True
        self.tick(WRITE)
        self.tick(WRITE, False)
        self.tick(WRITE)
        self.ask.assert_called_once()
        self.assertTrue(self.tab._vars_wo[WRITE][0].get())
        self.assertIn(self.tab._getTabStr('rights_note_no_login_write'), self.tab._notes_label.cget('text'))
        self.tab.save()
        self.assertIn(WRITE, self.entry.rights['no_login'])

    def test_loaded_and_reading_rights_are_not_asked(self):
        self.tick('bbs_hold_release', False)
        self.tick('bbs_hold_release')               # loaded with the entry
        self.tick(READ)
        self.ask.assert_not_called()


if __name__ == '__main__':
    unittest.main()
