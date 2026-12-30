import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""
R83 (KOORDINATION, Testwache blackbox area 9; DEV-Web review): the target folders PoPT writes into by itself -
ft_cfg.rx_dir (received files) and db_maint_cfg.backup_dir (the DB backup with rotation) - could be set to any
folder, also data/, the PoPT folder, '..' or a symlink there, on every way. cfg/dir_rule: inside the PoPT folder or
data/ refused (realpath), except the field's own default folder; elsewhere allowed with a warning, the log and the
security audit. The same rule: cfg.set / cfg.set_many (local and remote GUI), --set-cfg / import
(set_CFG_by_key, the setters), PRP SET_CONFIG and the two settings dialogs. backup_dir from the net needs
gui.remote_system like rx_dir. Everything in temp folders; values invented.
"""
import copy
import os
import tempfile
import unittest
from unittest import mock

from cfg import dir_rule as D
from cfg_tmpdir import TmpDataDirMixin


class ProblemTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.prog = os.path.join(self.tmp.name, 'popt')
        self.data = os.path.join(self.prog, 'data')
        self.out = os.path.join(self.tmp.name, 'elsewhere')
        for d in (os.path.join(self.data, 'backup', 'db'), os.path.join(self.prog, 'ft_downloads'), self.out):
            os.makedirs(d)

    def p(self, path, default='ft_downloads/'):
        return D.problem(path, default, program_dir=self.prog, data_dir=self.data)

    def test_folders(self):
        self.assertEqual(self.p(''), '')
        self.assertEqual(self.p(os.path.join(self.prog, 'ft_downloads')), '')
        self.assertEqual(self.p(os.path.join(self.prog, 'ft_downloads', 'sub')), '')
        self.assertEqual(self.p(self.prog), D.INSIDE)
        self.assertEqual(self.p(self.data), D.INSIDE)
        self.assertEqual(self.p(os.path.join(self.data, 'security')), D.INSIDE)
        self.assertEqual(self.p(os.path.join(self.out, '..', 'popt', 'data')), D.INSIDE)        # '..'
        self.assertEqual(self.p(os.path.join(self.prog, 'ft_downloads', '..', 'data')), D.INSIDE)
        self.assertEqual(self.p('bad\x00dir'), D.INSIDE)
        self.assertEqual(self.p(self.out), D.OUTSIDE)
        backup = os.path.join(self.data, 'backup', 'db')
        self.assertEqual(self.p(backup, default=backup), '')                 # the backup default lies in data/

    @unittest.skipUnless(hasattr(os, 'symlink'), 'no symlinks')
    def test_symlinks(self):
        into = os.path.join(self.out, 'link_to_data')
        os.symlink(self.data, into)
        self.assertEqual(self.p(into), D.INSIDE)
        self.assertEqual(self.p(os.path.join(into, 'x')), D.INSIDE)
        away = os.path.join(self.prog, 'ft_downloads', 'link_out')
        os.symlink(self.out, away)
        self.assertEqual(self.p(away), D.OUTSIDE)                            # a link out of the default: out

    def test_shown_is_short(self):
        self.assertLessEqual(len(D.shown('/x' * 100)), D.SHOWN_MAX)
        self.assertTrue(D.shown('/x' * 100).endswith('/x'))


class SaveWaysTest(TmpDataDirMixin, unittest.TestCase):
    """ in a temp working directory: the PoPT folder is the cwd, data/ below it """

    def setUp(self):
        super().setUp()
        from cfg.popt_config import Main_CFG
        self.cfg = Main_CFG()
        self.out = tempfile.mkdtemp()
        self.addCleanup(lambda: os.rmdir(self.out) if os.path.isdir(self.out) else None)
        self.sec = mock.Mock()
        p = mock.patch('core.security.get_security', return_value=self.sec)
        p.start()
        self.addCleanup(p.stop)

    def ft(self, rx_dir):
        return dict(self.cfg.get_ft_cfg(), rx_dir=rx_dir)

    def maint(self, backup_dir):
        return dict(self.cfg.get_db_maint_cfg(), backup_dir=backup_dir)

    def test_cfg_set(self):
        inside = os.path.abspath('data')
        for area, value in (('ft_cfg', self.ft(inside)), ('db_maint_cfg', self.maint(inside)),
                            ('ft_cfg', self.ft(os.path.abspath('.')))):
            with self.subTest(area=area), self.assertLogs('cfg.cfg_mirror', 'WARNING'):
                with self.assertRaisesRegex(ValueError, 'refused'):
                    self.cfg.set_area(area, value, self.cfg.versions.get(area))
        with self.assertRaisesRegex(ValueError, 'refused'), self.assertLogs('cfg.cfg_mirror', 'WARNING'):
            self.cfg.set_areas([{'area': 'ft_cfg', 'value': self.ft(inside),
                                 'base_version': self.cfg.versions.get('ft_cfg')}])
        self.assertEqual(self.cfg.get_ft_cfg()['rx_dir'], '')
        with self.assertLogs('PoPT', 'WARNING') as logs:
            self.cfg.set_area('ft_cfg', self.ft(self.out), self.cfg.versions.get('ft_cfg'))
        self.assertEqual(self.cfg.get_ft_cfg()['rx_dir'], self.out)
        self.assertIn('outside', ' '.join(logs.output))
        self.assertEqual(self.sec.audit.call_args.args, ('cfg', 'dir_outside'))
        self.assertEqual(self.sec.audit.call_args.kwargs['field'], 'ft_cfg.rx_dir')
        self.sec.reset_mock()
        self.cfg.set_area('ft_cfg', dict(self.ft(self.out), rx_policy='never'), self.cfg.versions.get('ft_cfg'))
        self.assertFalse(self.sec.audit.called)                              # unchanged folder: no new line

    def test_stored_old_value_does_not_block_other_fields(self):
        self.cfg._config['ft_cfg'] = self.ft(os.path.abspath('data'))         # from before the rule
        self.cfg.set_area('ft_cfg', dict(self.ft(os.path.abspath('data')), rx_policy='never'),
                          self.cfg.versions.get('ft_cfg'))
        self.assertEqual(self.cfg.get_ft_cfg()['rx_policy'], 'never')

    def test_set_cfg_by_key_and_setters(self):
        inside = os.path.abspath('data')
        with self.assertRaisesRegex(ValueError, 'not stored'):
            self.cfg.set_CFG_by_key('db_maint_cfg', self.maint(inside))
        with self.assertLogs('PoPT', 'WARNING'):
            self.cfg.set_ft_cfg(self.ft(inside))                             # the import: the stored one stays
        self.assertEqual(self.cfg.get_ft_cfg()['rx_dir'], '')
        with self.assertLogs('PoPT', 'WARNING'):
            self.cfg.set_db_maint_cfg(self.maint(os.path.join(inside, 'security')))
        self.assertEqual(self.cfg.get_db_maint_cfg()['backup_dir'], '')
        self.cfg.set_db_maint_cfg(self.maint(os.path.abspath(os.path.join('data', 'backup', 'db'))))   # default
        self.assertTrue(self.cfg.get_db_maint_cfg()['backup_dir'].endswith(os.path.join('backup', 'db')))

    def test_prp_set_config(self):
        from prp.prp_admin.cfg_apply import check_section
        self.assertIn('refused', check_section(None, 'ft_cfg', self.ft(os.path.abspath('data')), cfg=self.cfg))
        self.assertIsNone(check_section(None, 'ft_cfg', self.ft(self.out), cfg=self.cfg))

    def test_dialogs(self):
        from gui.settings import db_model, ft_model
        inside = os.path.abspath('data')
        old = self.cfg.get_ft_cfg()
        form = ft_model.form_from_cfg(old, self.cfg.get_logging_cfg())
        form['rx_dir'] = inside
        _new, _log, errors = ft_model.collect(form, old, self.cfg.get_logging_cfg())
        self.assertEqual([e[1] for e in errors], ['dir_err_inside'])
        self.assertEqual(ft_model.collect(form, old, self.cfg.get_logging_cfg(), here=False)[2], [])   # remote GUI
        form['rx_dir'] = self.out
        new, _log, errors = ft_model.collect(form, old, self.cfg.get_logging_cfg())
        self.assertEqual(errors, [])
        self.assertIn(self.out, ft_model.dir_warning(old, new, 1))
        self.assertEqual(ft_model.dir_warning(new, new, 1), '')
        old_db, old_maint = self.cfg.get_db_cfg(), self.cfg.get_db_maint_cfg()
        form = db_model.form_from_cfg(old_db, old_maint)
        form['backup_dir'] = inside
        self.assertIn('dir_err_inside', [e[1] for e in db_model.collect(form, old_db, old_maint)[2]])
        form['backup_dir'] = self.out
        _db, new_maint, errors = db_model.collect(form, old_db, old_maint)
        self.assertEqual(errors, [])
        self.assertIn(self.out, db_model.dir_warning(old_maint, new_maint, 0))

    def test_texts_in_every_language(self):
        from fnc.str_fnc import get_strTab
        for key, n in (('dir_err_inside', 1), ('dir_warn_outside', 2)):
            texts = {get_strTab(key, lang) for lang in range(11)}
            self.assertEqual(len(texts), 11, key)
            for text in texts:
                self.assertEqual(text.count('{}'), n, text)


class NetTest(unittest.TestCase):
    def test_backup_dir_is_a_file_field(self):
        from core.ui_port import net_admin as N
        old, new = {'backup_dir': ''}, {'backup_dir': '/srv/elsewhere'}
        self.assertEqual(N.cfg_hits('db_maint_cfg', old, new)[0], ['backup_dir'])
        self.assertEqual(N.cfg_hits('db_maint_cfg', old, copy.deepcopy(old)), ([], []))
        self.assertIn('db_maint_cfg', N.FILE_AREAS)
        from cfg.schema import LOCAL_FIELDS
        self.assertIn('backup_dir', LOCAL_FIELDS['db_maint_cfg'])         # an import keeps it local


if __name__ == '__main__':
    unittest.main()
