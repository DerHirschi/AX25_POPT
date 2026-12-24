import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""Fern-S2 (KOORDINATION>RECHTE-35): the rights level editor reaches the core only through the facade.

- Config writes go as cfg.set over the main window's CfgMirror; a burst on one area (closing saves every level)
  is sent one after the other with the current version, never stale; unchanged values are not sent.
- The User-DB through rights.level_calls / rights.report / rights.level_rename / rights.level_clear.
- Without UiClient or CfgMirror at the main window: nothing is written, a warning in the log, one error shown.
Calls are invented (MD<n>xxx).
"""
import ast
import os
import unittest
from unittest import mock

from rights_rle_facade import RleFacade
from test_gui_ap9b_windows import _Case

LEVELS = {'guest': {'no_login': ['QUIT'], 'with_login': []},
          'basic': {'no_login': ['QUIT'], 'with_login': ['all']},
          'friends': {'no_login': ['QUIT', 'NODES'], 'with_login': ['all']}}
GLB = {'default_level': 'friends', 'remote_access_allowed': True, 'block_list': [], 'other': 1}


class _RleCase(_Case):
    def setUp(self):
        super().setUp()
        self.gui_root.style_name = 'default'
        import gui.guiRightLevelEditor as editor_mod
        self.mod = editor_mod
        self.facade = RleFacade(LEVELS, GLB, own_calls=('MD1OWN',))
        self.facade.udb.db = {'MD1AAA': mock.Mock(rights='friends', blocked=False),
                              'MD2BBB': mock.Mock(rights='friends', blocked=False),
                              'MD3CCC': mock.Mock(rights='basic', blocked=False)}
        self.facade.install(self, self.gui_root)
        patches = [mock.patch.object(editor_mod, 'messagebox'), mock.patch.object(editor_mod, 'ask_string')]
        self.msg, self.dialog = [p.start() for p in patches]
        for p in patches:
            self.addCleanup(p.stop)
        self.tm.open_window('right_level_editor')
        self.win = self.tm.right_level_win

    def tearDown(self):
        self.tm.destroy_win()
        super().tearDown()

    def select(self, name):
        nb = self.win._level_notebook
        for tab in nb.tabs():
            if nb.tab(tab, 'text') == name:
                nb.select(tab)
                return
        self.fail(f'no tab {name}')

    def pump(self):
        self.facade.pump(self.win)


class TestConfigWrites(_RleCase):

    def test_burst_on_one_area_is_never_stale(self):
        """ every level saved at once (as close() does) plus the global rights: all arrive, no error """
        cfg = self.facade.cfg
        self.win._no_login_vars['basic'].set({'QUIT', 'MH'})
        self.win._default_level_var.set('basic')
        self.win.close()
        self.pump()
        self.msg.showerror.assert_not_called()
        self.assertIn('MH', cfg.data['right_level_tab']['basic']['no_login'])
        self.assertEqual(cfg.data['glb_rights']['default_level'], 'basic')
        self.assertEqual(cfg.data['glb_rights']['other'], 1)             # the rest of glb_rights stays

    def test_naive_writes_fail(self):
        """ counter-check of the writer: a second CfgMirror.set on one area while the first waits is refused, and
        after it ran, one without reading again is stale """
        from core.ui_port.commands import CommandRefused
        from test_ui_port_s2_facade import Rec
        rec = Rec()
        self.facade.client.subscribe(rec, kinds={'job_done'})
        mirror = self.facade.mirror
        mirror.set('right_level_tab', dict(LEVELS))
        with self.assertRaises(CommandRefused):
            mirror.set('right_level_tab', dict(LEVELS))
        self.facade.core.ui_jobs.run_fast()
        mirror.set('right_level_tab', dict(LEVELS))
        self.facade.core.ui_jobs.run_fast()
        self.facade.core.ui_events.drain_owned()
        done = [f for k, f in rec.got if k == 'job_done']
        self.assertEqual([f['ok'] for f in done], [True, False])
        self.assertIn('StaleVersion', done[1]['error'])

    def test_unchanged_values_are_not_sent(self):
        self.win.close()
        self.pump()
        versions = dict(self.facade.cfg.versions)
        self.tm.open_window('right_level_editor')
        self.win = self.tm.right_level_win
        self.win.close()                    # nothing changed since the last close
        self.pump()
        self.assertEqual(self.facade.cfg.versions, versions)

    def test_refused_write_shows_the_error(self):
        self.facade.cfg.refuse.add('glb_rights')
        self.win._default_level_var.set('basic')
        self.win._save_glb_rights()
        self.pump()
        self.msg.showerror.assert_called_once()
        self.assertIn('glb_rights', self.msg.showerror.call_args[0][1])
        self.win._save_glb_rights()                     # the same value again: sent again (not stored before)
        self.pump()
        self.assertEqual(self.facade.cfg.data['glb_rights']['default_level'], 'basic')

    def test_window_reads_the_changes_of_others(self):
        """ the rest of glb_rights is read at save time (a block list set elsewhere stays) """
        glb = dict(self.facade.cfg.data['glb_rights'], block_list=['MD9BAD'])
        self.facade.cfg.put('glb_rights', glb)
        self.win._remote_allowed_var.set(False)
        self.win._save_glb_rights()
        self.pump()
        self.assertEqual(self.facade.cfg.data['glb_rights']['block_list'], ['MD9BAD'])
        self.assertFalse(self.facade.cfg.data['glb_rights']['remote_access_allowed'])
        self.msg.showerror.assert_not_called()


class TestUserDbParts(_RleCase):

    def test_rename(self):
        self.dialog.return_value = 'pals'
        self.select('friends')
        self.win._rename_level()
        self.pump()
        cfg, udb = self.facade.cfg, self.facade.udb
        self.assertEqual(udb.get_calls_by_right_level('pals'), ['MD1AAA', 'MD2BBB'])
        self.assertEqual(udb.saved, 1)
        self.assertIn('pals', cfg.data['right_level_tab'])
        self.assertNotIn('friends', cfg.data['right_level_tab'])
        self.assertEqual(cfg.data['glb_rights']['default_level'], 'pals')       # U18: the default follows
        self.assertIn('MD1AAA, MD2BBB', self.msg.showinfo.call_args[0][1])
        self.msg.showerror.assert_not_called()

    def test_delete(self):
        self.win._default_level_var.set('guest')
        self.msg.askyesno.return_value = True
        self.select('friends')
        self.win._delete_level()
        self.pump()
        self.assertIn('MD1AAA', self.msg.askyesno.call_args[0][1])
        self.assertNotIn('friends', self.facade.cfg.data['right_level_tab'])
        self.assertEqual(self.facade.udb.get_calls_by_right_level('friends'), [])     # R17
        self.assertEqual(self.facade.udb.saved, 1)

    def test_delete_refused_by_the_core_changes_nothing(self):
        """ no answer to rights.level_calls: who loses the level is unknown - nothing is deleted """
        self.win._default_level_var.set('guest')
        self.msg.askyesno.return_value = True
        self.select('friends')
        with mock.patch.object(self.facade.client, 'query', side_effect=self._refused):
            self.win._delete_level()
        self.msg.askyesno.assert_not_called()
        self.msg.showerror.assert_called_once()
        self.assertIn('friends', self.facade.cfg.data['right_level_tab'])

    @staticmethod
    def _refused(name, **args):
        from core.ui_port.commands import CommandRefused
        raise CommandRefused(f'{name}: refused')

    def test_report(self):
        self.win._levels['basic'] = {'no_login': ['all'], 'with_login': []}
        text = self.win._report_text()
        self.assertIn('MD3CCC (basic)', text)
        self.assertIn('MD1AAA (friends)', text)
        self.assertLess(text.index('MD3CCC'), text.index('MD1AAA'))     # without login first


class TestNoFacade(_Case):
    """ a main window without UiClient / CfgMirror: nothing written, a warning in the log, one error """

    def setUp(self):
        super().setUp()
        self.gui_root.style_name = 'default'
        from cfg.popt_config import POPT_CFG
        import gui.guiRightLevelEditor as editor_mod
        patches = [
            mock.patch.object(type(POPT_CFG), 'right_level_tab', new_callable=mock.PropertyMock,
                              return_value={k: dict(v) for k, v in LEVELS.items()}),
            mock.patch.object(type(POPT_CFG), 'global_rights', new_callable=mock.PropertyMock,
                              return_value=dict(GLB)),
            mock.patch.object(POPT_CFG, 'set_right_level_tab'),
            mock.patch.object(POPT_CFG, 'set_global_rights'),
            mock.patch.object(POPT_CFG, 'set_area'),
            mock.patch.object(POPT_CFG, 'request_save'),
            mock.patch.object(editor_mod, 'messagebox'),
            mock.patch.object(editor_mod, 'ask_string', return_value='pals'),
        ]
        self.mocks = [p.start() for p in patches]
        for p in patches:
            self.addCleanup(p.stop)
        self.msg = self.mocks[6]
        self.tm.open_window('right_level_editor')
        self.win = self.tm.right_level_win

    def tearDown(self):
        self.tm.destroy_win()
        super().tearDown()

    def test_nothing_written_one_error(self):
        self.assertIsNone(self.win._writer)
        nb = self.win._level_notebook
        self.assertEqual([nb.tab(t, 'text') for t in nb.tabs()], list(LEVELS))     # reading works (own mirror)
        with self.assertLogs('PoPT', level='WARNING') as logs:
            self.win._default_level_var.set('basic')
            self.win._save_glb_rights()
            self.win._no_login_vars['basic'].set({'QUIT', 'MH'})
            self.win._save_level('basic')
            self.win._level_notebook.select(self.win._level_notebook.tabs()[1])
            self.win._rename_level()
            self.win._show_report()
        self.assertTrue(any('no UI client' in line for line in logs.output), logs.output)
        self.msg.showerror.assert_called_once()
        self.msg.showinfo.assert_not_called()
        for m in self.mocks[2:6]:          # the writers (0, 1: reading)
            m.assert_not_called()
        self.assertIn('basic', [self.win._level_notebook.tab(t, 'text') for t in self.win._level_notebook.tabs()])


class TestNoCoreAccess(unittest.TestCase):
    def test_no_popt_cfg_and_no_user_db(self):
        path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'gui',
                            'guiRightLevelEditor.py')
        with open(path, encoding='utf-8') as f:
            tree = ast.parse(f.read())
        names = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}
        names |= {a.name for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) for a in n.names}
        self.assertFalse(names & {'POPT_CFG', 'USER_DB', 'save_soon'}, names & {'POPT_CFG', 'USER_DB', 'save_soon'})


if __name__ == '__main__':
    unittest.main()
