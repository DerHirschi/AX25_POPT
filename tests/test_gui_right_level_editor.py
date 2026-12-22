import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""DEV-UserDB R1: rights level editor (gui/guiRightLevelEditor.py) - findings U17, U18.

U17: 'guest' could be deleted/renamed -> KeyError in every rights check.
U18: renaming changed the User-DB entries but saved only the config, the default level did not follow;
     deleting dropped users to 'guest' without showing them.
Calls are invented (MD<n>xxx). Dialogs and saving are mocked, nothing is written.
"""
import unittest
from unittest import mock

from test_gui_ap9b_windows import _Case


class RightLevelEditorTest(_Case):
    LEVELS = {'guest': {'no_login': ['QUIT'], 'with_login': []},
              'basic': {'no_login': ['QUIT'], 'with_login': ['all']},
              'friends': {'no_login': ['QUIT', 'NODES'], 'with_login': ['all']}}

    def setUp(self):
        super().setUp()
        self.gui_root.style_name = 'default'
        from cfg.popt_config import POPT_CFG
        import gui.guiRightLevelEditor as editor_mod
        self.mod = editor_mod
        patches = [
            mock.patch.object(type(POPT_CFG), 'right_level_tab', new_callable=mock.PropertyMock,
                              return_value=dict(self.LEVELS)),
            mock.patch.object(type(POPT_CFG), 'global_rights', new_callable=mock.PropertyMock,
                              return_value={'default_level': 'friends', 'remote_access_allowed': True}),
            mock.patch.object(POPT_CFG, 'set_right_level_tab'),
            mock.patch.object(POPT_CFG, 'set_global_rights'),
            mock.patch.object(POPT_CFG, 'request_save'),
            mock.patch.object(editor_mod, 'USER_DB'),
            mock.patch.object(editor_mod, 'messagebox'),
            mock.patch.object(editor_mod, 'simpledialog'),
        ]
        mocks = [p.start() for p in patches]
        for p in patches:
            self.addCleanup(p.stop)
        self.set_glb, self.request_save = mocks[3], mocks[4]
        self.user_db, self.msg, self.dialog = mocks[5], mocks[6], mocks[7]
        self.tm.open_window('right_level_editor')
        self.win = self.tm.right_level_win

    def tearDown(self):
        self.tm.destroy_win()           # before the Tk root goes
        super().tearDown()

    def select(self, name):
        nb = self.win._level_notebook
        for tab in nb.tabs():
            if nb.tab(tab, 'text') == name:
                nb.select(tab)
                return
        self.fail(f'no tab {name}')

    def tab_names(self):
        nb = self.win._level_notebook
        return [nb.tab(t, 'text') for t in nb.tabs()]

    def test_guest_cannot_be_deleted(self):
        self.select('guest')
        self.win._delete_level()
        self.msg.showerror.assert_called_once()
        self.msg.askyesno.assert_not_called()
        self.assertIn('guest', self.tab_names())

    def test_guest_cannot_be_renamed(self):
        self.select('guest')
        self.win._rename_level()
        self.msg.showerror.assert_called_once()
        self.dialog.askstring.assert_not_called()
        self.user_db.rename_right_level.assert_not_called()

    def test_default_level_cannot_be_deleted(self):
        self.select('friends')
        self.win._delete_level()
        self.msg.showerror.assert_called_once()
        self.assertIn('friends', self.tab_names())

    def test_rename_moves_default_and_saves_user_db(self):
        self.dialog.askstring.return_value = 'pals'
        self.user_db.rename_right_level.return_value = ['MD1ABC', 'MD2ABC']
        self.select('friends')
        self.win._rename_level()
        self.user_db.rename_right_level.assert_called_once_with(old_level_name='friends', new_level_name='pals')
        self.assertEqual(self.win._default_level_var.get(), 'pals')
        self.assertEqual(self.set_glb.call_args[0][0]['default_level'], 'pals')
        self.user_db.save_data.assert_called_once()
        self.request_save.assert_called()
        self.assertIn('MD1ABC, MD2ABC', self.msg.showinfo.call_args[0][1])

    def test_delete_shows_affected_calls(self):
        self.win._default_level_var.set('basic')
        self.user_db.get_calls_by_right_level.return_value = ['MD3ABC']
        self.msg.askyesno.return_value = True
        self.select('friends')
        self.win._delete_level()
        self.assertIn('MD3ABC', self.msg.askyesno.call_args[0][1])
        self.assertNotIn('friends', self.tab_names())
        self.user_db.clear_right_level.assert_called_once_with('friends')     # R17: no orphaned level names
        self.user_db.save_data.assert_called_once()
        self.request_save.assert_called()

    def test_function_rights_are_shown(self):
        """ RECHTE>USERDB-1: every right of CLI_FUNCTION_RIGHTS has a check box with its text """
        from cli.cli_const import CLI_FUNCTION_RIGHTS
        from cfg.string_tab_rights import STR_TABLE_RIGHTS
        self.select('friends')
        for right, text in CLI_FUNCTION_RIGHTS.items():
            if 'func_right_' + right in STR_TABLE_RIGHTS:      # R41: translated text of the GUI language
                text = self.win._getTabStr('func_right_' + right)
            self.assertIn(right, self.win._functions)
            self.assertIn(right, self.win._no_login_vars['friends'].tree.get_children())
            self.assertEqual(self.win._get_function_name(right), text)
            self.assertEqual(self.win._no_login_vars['friends'].tree.item(right, 'text'), text)
            self.assertIn(f'({right})', text)

    def test_saving_keeps_entries_without_check_box(self):
        """ a click in a level tab saved only the boxes: 'all' and other names were lost """
        self.win._levels['friends'] = {'no_login': ['QUIT', 'mesh_console', 'XYZOTHER'], 'with_login': ['all']}
        box = self.win._no_login_vars['friends']
        box.set(box.get() | {'NODES', 'mesh_console'})     # mesh_console has a row: comes from the list
        self.win._save_level('friends')
        saved = self.win._levels['friends']
        self.assertEqual(set(saved['no_login']), {'QUIT', 'NODES', 'mesh_console', 'XYZOTHER'})
        self.assertEqual(saved['with_login'], ['all'])

    def test_notes_per_level(self):
        """ R5': each level tab shows what today's rules do with it (display only) """
        t = self.win._getTabStr
        friends = self.win._note_labels['friends'].cget('text')
        self.assertIn(t('rights_note_default'), friends)        # default level 'friends'
        self.assertIn(t('rights_note_all_with_login'), friends)
        self.assertIn(t('rights_note_no_prp_admin'), friends)
        self.assertNotIn(t('rights_note_default'), self.win._note_labels['guest'].cget('text'))
        self.win._default_level_var.set('guest')
        self.win._save_glb_rights()
        self.assertIn(t('rights_note_default'), self.win._note_labels['guest'].cget('text'))

    def test_saving_global_rights_keeps_the_block_list(self):
        from cfg.popt_config import POPT_CFG
        with mock.patch.object(type(POPT_CFG), 'global_rights', new_callable=mock.PropertyMock,
                               return_value={'default_level': 'friends', 'block_list': ['MD9BAD'], 'other': 1}):
            self.win._save_glb_rights()
        saved = self.set_glb.call_args[0][0]
        self.assertEqual(saved['block_list'], ['MD9BAD'])
        self.assertEqual(saved['other'], 1)

    def test_report(self):
        from types import SimpleNamespace
        self.user_db.db = {'MD1ADM': SimpleNamespace(rights='admin', blocked=False),
                           'MD1FRI': SimpleNamespace(rights='friends', blocked=False),
                           'MD1BLK': SimpleNamespace(rights='admin', blocked=True),
                           'MD1NEW': SimpleNamespace(rights=None, blocked=False)}
        self.win._levels['admin'] = {'no_login': ['all'], 'with_login': []}
        text = self.win._report_text()
        self.assertIn('MD1ADM (admin)', text)
        self.assertIn('MD1FRI (friends)', text)
        self.assertNotIn('MD1BLK', text)
        self.assertIn('1', text.splitlines()[-1])       # MD1NEW follows the default level
        self.assertLess(text.index('MD1ADM'), text.index('MD1FRI'))     # without login first
        self.win._show_report()
        self.msg.showinfo.assert_called_once()


    def test_list_switch_saves_and_disables_with_login(self):
        """ guiCL_cmd_rights: switching a row without login saves the level, the same row with login is cleared
        and shown as (✓) """
        from cfg.popt_config import POPT_CFG
        self.select('friends')
        no_box, with_box = self.win._no_login_vars['friends'], self.win._with_login_vars['friends']
        with_box.set({'MH'})
        no_box.tree.selection_set('MH')
        no_box.toggle(no_box.tree.selection())
        self.assertIn('MH', self.win._levels['friends']['no_login'])
        self.assertNotIn('MH', with_box.get())
        self.assertEqual(with_box.tree.set('MH', 'check'), '(✓)')
        with_box.toggle(['MH'])                     # disabled: stays off
        self.assertNotIn('MH', with_box.get())
        POPT_CFG.set_right_level_tab.assert_called()
        self.assertEqual(self.win._levels['friends']['with_login'], ['all'])     # no row: kept

    def test_groups_from_the_help_areas(self):
        box = self.win._no_login_vars['friends']
        t = self.win._getTabStr
        self.assertEqual(box.tree.set('NODES', 'group'), t('rights_group_routing'))
        self.assertEqual(box.tree.set('mesh_console', 'group'), t('rights_group_function'))
        self.assertEqual(box.tree.set('QUIT', 'group'), t('rights_group_general'))


class RightLevelEditorFitTest(_Case):
    """ user 22.12.: no scroll bar around the form at 1280x720 and 1536x810, also with 10 % larger fonts;
    every level tab x without/with login (the 6 levels of a new config) """

    def setUp(self):
        super().setUp()
        self.gui_root.style_name = 'default'
        from cfg.popt_config import POPT_CFG
        from cfg.default_config import getNew_RightLevelTab
        import gui.guiRightLevelEditor as editor_mod
        levels = getNew_RightLevelTab()
        patches = [
            mock.patch.object(type(POPT_CFG), 'right_level_tab', new_callable=mock.PropertyMock,
                              return_value=levels),
            mock.patch.object(type(POPT_CFG), 'global_rights', new_callable=mock.PropertyMock,
                              return_value={'default_level': 'guest', 'remote_access_allowed': True}),
            mock.patch.object(POPT_CFG, 'set_right_level_tab'),
            mock.patch.object(POPT_CFG, 'set_global_rights'),
            mock.patch.object(POPT_CFG, 'request_save'),
            mock.patch.object(editor_mod, 'USER_DB'),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        self.levels = levels

    def tearDown(self):
        self.tm.destroy_win()
        super().tearDown()

    def _fit(self):
        from gui.gui_classes import guiCL_fit as fit
        self.tm.open_window('right_level_editor')
        win = self.tm.right_level_win
        self.assertEqual(fit.fit_report(win), [])
        self.assertEqual([r for r in fit.scroll_report(win) if r['scrolls']], [])
        paths = list(fit.each_tab(win))
        self.assertEqual(len(paths), 2 * len(self.levels), paths)      # every level x without/with login

    def test_fits_without_scrolling(self):
        self._fit()

    def test_fits_with_larger_fonts(self):
        from gui.gui_classes import guiCL_fit as fit
        # the Tk root is new for every test (_Case): no need to scale the fonts back
        fit.scale_fonts(self.tk_root, 1.1)
        self._fit()

class RightLevelHelpersTest(unittest.TestCase):
    def test_every_command_has_a_group(self):
        """ the groups come from the command declarations (CliCmd.area); only converse commands have none """
        from cli.cli_const import CLI_DEF_CMD_ALL, CLI_DEF_CMD_CONV
        from cli.cli_help.registry import AREAS
        from gui.guiRightLevelEditor import cmd_areas, rights_rows, GROUP_CONV
        areas = cmd_areas()
        self.assertEqual([c for c in CLI_DEF_CMD_ALL if c not in areas and c not in CLI_DEF_CMD_CONV], [])
        self.assertTrue(set(areas.values()) <= set(AREAS))
        self.assertEqual(areas['C!'], 'node')
        self.assertEqual(areas['CH'], 'node')                     # DefaultCLI before the MCast CH
        rows = dict(rights_rows(['QUIT', 'H'], [], [], ['H', 'L'], areas))
        self.assertEqual(rows, {'QUIT': 'general', 'H': GROUP_CONV, 'L': GROUP_CONV})

    def test_function_rights_match_the_commands(self):
        from cli.cli_const import CLI_FUNCTION_RIGHTS, CLI_RIGHT_ROUTING_SYSOP, CLI_RIGHT_SECURITY_SYSOP, \
            CLI_RIGHT_MESH_CONSOLE
        from cli.cli_commands.cli_cmd_share import RIGHT_FILE_SYSOP
        from cli.cli_commands.cli_cmd_text import RIGHT_STATION_TEXT
        from cli.cli_commands.cli_cmd_sched import RIGHT_ADMIN, RIGHT_VIEW
        from cli.cli_commands.cli_cmd_beacon import RIGHT_WRITE as BEACON_WRITE
        bbs_hold = {'bbs_hold_view', 'bbs_hold_release', 'bbs_hold_discard'}    # R41 held mails (DEV-BBS)
        self.assertEqual(set(CLI_FUNCTION_RIGHTS), {CLI_RIGHT_ROUTING_SYSOP, CLI_RIGHT_SECURITY_SYSOP,
                                                    CLI_RIGHT_MESH_CONSOLE, RIGHT_FILE_SYSOP, RIGHT_STATION_TEXT}
                         | bbs_hold | {RIGHT_VIEW, RIGHT_ADMIN}           # S5 CLI SCHED (DEV-CLI)
                         | {BEACON_WRITE})                                 # PRIO 9 E3 CLI BEACON (DEV-CLI)

    def test_bbs_hold_rights(self):
        """ R41: the rights of the held mails - commands, texts in every language, ex works sysop only """
        from cli.cli_const import CLI_SYSOP_ONLY_CMDS
        from cfg.string_tab import STR_TABLE
        from core.rights.registry import FUNCTION_RIGHTS, default_registry
        self.assertEqual({cmd: CLI_SYSOP_ONLY_CMDS[cmd] for cmd in ('HOLD', 'LH', 'RH', 'RE', 'KH')},
                         {'HOLD': 'bbs_hold_view', 'LH': 'bbs_hold_view', 'RH': 'bbs_hold_view',
                          'RE': 'bbs_hold_release', 'KH': 'bbs_hold_discard'})
        reg = default_registry()
        for right in ('bbs_hold_view', 'bbs_hold_release', 'bbs_hold_discard'):
            texts = STR_TABLE['func_right_' + right]
            self.assertEqual(len(texts), len(STR_TABLE['ask_delete_level']))
            self.assertTrue(all(f'({right})' in text for text in texts))
            self.assertNotIn(texts[1], texts[2:])       # translated, no English fallback
            spec = reg.get(FUNCTION_RIGHTS[right])
            self.assertEqual((spec.min_role, spec.needs_login, spec.local_only), ('admin', True, False))

    def test_level_edit_error(self):
        from UserDB.rights_manager import level_edit_error
        self.assertEqual(level_edit_error('guest', 'basic', delete=True), 'error_level_guest_protected')
        self.assertEqual(level_edit_error('guest', 'basic', delete=False), 'error_level_guest_protected')
        self.assertEqual(level_edit_error('basic', 'basic', delete=True), 'error_delete_standard_level')
        self.assertEqual(level_edit_error('basic', 'basic', delete=False), '')
        self.assertEqual(level_edit_error('friends', 'basic', delete=True), '')
        self.assertEqual(level_edit_error('minimal', 'basic', delete=True), 'error_level_minimal_protected')

    def test_strings_exist_in_all_languages(self):
        from cfg.string_tab import STR_TABLE
        for key in ('error_level_guest_protected', 'error_level_minimal_protected', 'error_level_telnet_guest_protected',
                    'level_delete_affected', 'level_rename_affected', 'rights_note_default', 'rights_report_more'):
            self.assertIn(key, STR_TABLE)
            self.assertEqual(len(STR_TABLE[key]), len(STR_TABLE['ask_delete_level']))
            self.assertTrue(all(STR_TABLE[key]))


if __name__ == '__main__':
    unittest.main()
