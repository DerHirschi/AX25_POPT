"""KOORDINATION>CORE-264 (E13.88): a pipe TX/RX path outside data/pipe/<id>/ counts as an old setting only when
the config file had it so at the start. Every way that stores a pipe refuses a NEW path outside the folder:
cfg.set / cfg.patch / cfg.set_many (the net), PipeManager.save and pipe.attach (validate), Main_CFG.set_pipe_CFG,
the station dialog (path_errors) and --import-cfg (TX/RX stay local). Symlinks are resolved (realpath), '..' and
PoPT data files are refused as before. A path stored at the start still works, with the WARNING.
Each case has its counter-check (a path inside the folder, or the same value stored at the start).
Calls MD<n>xxx; no network.
"""
import logging
import os
import shutil
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: F401  (import order of PoPT)
from cfg.cfg_mirror import StaleVersion  # noqa: F401  (import order: cfg before core)
from cfg.default_config import getNew_pipe_cfg
from cfg.popt_config import Main_CFG
from cfg_tmpdir import TmpDataDirMixin
from core.pipe import paths as P
from core import pipe_model

KEY = '1-MD1PIP'


def pipe(tx='', rx='', backend='file', call='MD1PIP', port=1, **kw):
    cfg = getNew_pipe_cfg()
    cfg.update(pipe_parm_own_call=call, pipe_parm_port=port, pipe_parm_address_str='MD2DST',
               pipe_parm_backend=backend, pipe_parm_pipe_tx=tx, pipe_parm_pipe_rx=rx, pipe_parm_permanent=True)
    if backend != 'file':
        cfg['pipe_be_address'] = ('127.0.0.1', 10093)
    cfg.update(kw)
    return cfg


class _Dirs(TmpDataDirMixin, unittest.TestCase):
    """ cwd = a temp PoPT folder with data/; self.out = a folder outside it; no path stored at the start """

    def setUp(self):
        super().setUp()
        self._out = tempfile.TemporaryDirectory()
        self.addCleanup(self._out.cleanup)
        self.out = os.path.realpath(self._out.name)
        self.outside_file = os.path.join(self.out, 'tx.txt')
        with open(self.outside_file, 'w') as f:
            f.write('hello')
        patch = mock.patch.dict(P._AT_START, {}, clear=True)
        patch.start()
        self.addCleanup(patch.stop)

    def at_start(self, key, field, value):
        P._AT_START[(key, field)] = value

    def pipe_dir(self, key=KEY):
        path = os.path.join('data', 'pipe', key)
        os.makedirs(path, exist_ok=True)
        return path


class RuleTest(_Dirs):
    def fields(self, cfg, key=KEY):
        return [field for field, _reason in P.check_cfg(cfg, key)]

    def test_new_absolute_outside_refused_old_one_kept(self):
        self.assertEqual(self.fields(pipe(tx=self.outside_file)), ['pipe_parm_pipe_tx'])
        self.assertEqual(self.fields(pipe(rx=os.path.join(self.out, 'rx.txt'))), ['pipe_parm_pipe_rx'])
        self.at_start(KEY, 'pipe_parm_pipe_tx', self.outside_file)     # counter-check: stored at the start
        self.assertEqual(self.fields(pipe(tx=self.outside_file)), [])
        # the same path under another pipe key or field is new again
        self.assertEqual(self.fields(pipe(tx=self.outside_file, call='MD2PIP'), '1-MD2PIP'), ['pipe_parm_pipe_tx'])
        self.assertEqual(self.fields(pipe(rx=self.outside_file)), ['pipe_parm_pipe_rx'])

    def test_inside_folder_fine(self):
        for value in ('tx.txt', 'in/tx.txt', os.path.join('data', 'pipe', KEY, 'tx.txt'),
                      os.path.abspath(os.path.join('data', 'pipe', KEY, 'tx.txt'))):
            with self.subTest(value):
                self.assertEqual(self.fields(pipe(tx=value, rx=value)), [])

    def test_dotdot_and_data_files_refused_even_at_start(self):
        for value in ('../tx.txt', 'in/../../tx.txt', 'data/popt_cfg.popt', os.path.abspath('data/UserDB.json')):
            with self.subTest(value):
                self.at_start(KEY, 'pipe_parm_pipe_tx', value)
                self.assertEqual(self.fields(pipe(tx=value)), ['pipe_parm_pipe_tx'])

    def test_symlink_out_of_pipe_folder_refused(self):
        os.symlink(self.out, os.path.join(self.pipe_dir(), 'link'))
        self.at_start(KEY, 'pipe_parm_pipe_tx', 'link/tx.txt')          # refused even if stored so
        self.assertEqual(self.fields(pipe(tx='link/tx.txt')), ['pipe_parm_pipe_tx'])
        # written absolute it resolves (realpath) outside data/: a new outside path, old only if stored so
        absolute = os.path.abspath(os.path.join('data', 'pipe', KEY, 'link', 'tx.txt'))
        self.assertEqual(self.fields(pipe(tx=absolute)), ['pipe_parm_pipe_tx'])
        self.at_start(KEY, 'pipe_parm_pipe_tx', absolute)
        self.assertEqual(self.fields(pipe(tx=absolute)), [])
        os.makedirs(os.path.join(self.pipe_dir(), 'real'))
        self.assertEqual(self.fields(pipe(tx='real/tx.txt')), [])      # counter-check: a real sub folder

    def test_symlink_in_popt_folder_is_new_outside(self):
        os.symlink(self.outside_file, 'mylink')       # a relative name whose file lies outside data/ (realpath)
        self.assertEqual(self.fields(pipe(tx='mylink')), ['pipe_parm_pipe_tx'])
        self.at_start(KEY, 'pipe_parm_pipe_tx', 'mylink')
        self.assertEqual(self.fields(pipe(tx='mylink')), [])

    def test_every_backend(self):
        # a path beside a tcp backend would be 'old' after the next start and used once switched to file
        self.assertEqual(self.fields(pipe(tx=self.outside_file, backend='tcp-client')), ['pipe_parm_pipe_tx'])
        self.assertEqual(self.fields(pipe(tx='tx.txt', backend='tcp-client')), [])

    def test_not_text_refused(self):
        self.assertEqual(self.fields(pipe(tx=['x'])), ['pipe_parm_pipe_tx'])

    def test_note_start_once(self):
        with mock.patch.object(P, '_started', []):
            P.note_start({KEY: pipe(tx=self.outside_file), 'x': 'no dict'})
            P.note_start({KEY: pipe(tx='/other')})            # a second Main_CFG later: changes nothing
        self.assertEqual(P._AT_START, {(KEY, 'pipe_parm_pipe_tx'): self.outside_file})


class ValidateAndStoreTest(_Dirs):
    def test_validate_pipe_save_and_attach(self):
        errs = pipe_model.validate(pipe(tx=self.outside_file))
        self.assertIn(('pipe_parm_pipe_tx', 'pipe_err_path', ('TX',)), errs)
        self.assertEqual(pipe_model.validate(pipe(tx='tx.txt')), [])
        self.at_start(KEY, 'pipe_parm_pipe_tx', self.outside_file)
        self.assertEqual(pipe_model.validate(pipe(tx=self.outside_file)), [])

    def test_pipe_manager_save_refuses(self):
        from core.pipe_manager import PipeManager
        cfg = Main_CFG()
        with mock.patch('core.pipe_manager.POPT_CFG', cfg):
            mgr = PipeManager(mock.Mock())
            key, errs = mgr.save(pipe(tx=self.outside_file, pipe_parm_Proto=True))
            self.assertEqual(key, '')
            self.assertEqual([e[1] for e in errs], ['pipe_err_path'])
            self.assertNotIn(KEY, cfg.get_pipe_CFG())
            key, errs = mgr.save(pipe(tx='tx.txt', pipe_parm_Proto=True))     # counter-check
            self.assertEqual((key, errs), (KEY, []))

    def test_set_pipe_cfg_refuses(self):
        cfg = Main_CFG()
        with self.assertLogs('PoPT', logging.WARNING) as logs:
            self.assertFalse(cfg.set_pipe_CFG(pipe(tx=self.outside_file)))
        self.assertNotIn(self.out, '\n'.join(logs.output))        # the path is never logged
        self.assertNotIn(KEY, cfg.get_pipe_CFG())
        self.assertTrue(cfg.set_pipe_CFG(pipe(tx='tx.txt')))
        self.assertEqual(cfg.get_pipe_CFG()[KEY]['pipe_parm_pipe_tx'], 'tx.txt')

    def test_old_path_from_the_file_counts_as_old(self):
        # the config file has the outside path: a new Main_CFG notes it (first one of the process)
        cfg = Main_CFG()
        cfg._config['pipe_cfgs'][KEY] = pipe(tx=self.outside_file)
        cfg.save_MAIN_CFG_to_file()
        cfg.flush_saves(timeout=5)
        with mock.patch.object(P, '_started', []):
            again = Main_CFG()
        self.assertEqual(P._AT_START.get((KEY, 'pipe_parm_pipe_tx')), self.outside_file)
        self.assertTrue(again.set_pipe_CFG(again.get_pipe_CFG()[KEY]))            # stored again: fine
        changed = dict(again.get_pipe_CFG()[KEY], pipe_parm_pipe_tx=os.path.join(self.out, 'other.txt'))
        self.assertFalse(again.set_pipe_CFG(changed))


class RemoteCfgTest(_Dirs):
    """ cfg.set / cfg.patch / cfg.set_many as the core runs them (the net goes the same way: apply_set) """

    def setUp(self):
        super().setUp()
        from core.ui_port import cfg_port
        self.port = cfg_port
        self.cfg = Main_CFG()
        self.cfg._config['pipe_cfgs'][KEY] = pipe(tx='tx.txt')
        patch = mock.patch.object(cfg_port, '_cfg', lambda: self.cfg)
        patch.start()
        self.addCleanup(patch.stop)
        self.core = mock.Mock()

    def area(self):
        return self.cfg.get_area('pipe_cfgs')

    def stored_tx(self):
        return self.cfg.get_pipe_CFG()[KEY]['pipe_parm_pipe_tx']

    def refused(self, fnc, *args):
        from core.ui_port.commands import JobFailed
        with self.assertRaises(JobFailed) as ctx:
            fnc(self.core, *args)
        self.assertNotIn(self.out, str(ctx.exception))      # the reason, never the path
        self.assertEqual(self.stored_tx(), 'tx.txt')

    def test_cfg_set(self):
        version, value = self.area()
        for bad in (self.outside_file, '../tx.txt', 'data/popt_cfg.popt'):
            with self.subTest(bad):
                value[KEY]['pipe_parm_pipe_tx'] = bad
                self.refused(self.port._cfg_set, 'pipe_cfgs', value, version)
        value[KEY]['pipe_parm_pipe_tx'] = 'new.txt'          # counter-check
        self.port._cfg_set(self.core, 'pipe_cfgs', value, version)
        self.assertEqual(self.stored_tx(), 'new.txt')

    def test_cfg_set_symlink(self):
        os.symlink(self.out, os.path.join(self.pipe_dir(), 'link'))
        version, value = self.area()
        value[KEY]['pipe_parm_pipe_rx'] = 'link/rx.txt'
        self.refused(self.port._cfg_set, 'pipe_cfgs', value, version)

    def test_cfg_patch(self):
        version, _value = self.area()
        self.refused(self.port._cfg_patch, 'pipe_cfgs', {f'{KEY}.pipe_parm_pipe_tx': self.outside_file}, version)
        self.refused(self.port._cfg_patch, 'pipe_cfgs', {f'{KEY}.pipe_parm_pipe_rx': '../../rx.txt'}, version)
        new = pipe(tx=self.outside_file, call='MD2PIP')                 # a new pipe in the area
        self.refused(self.port._cfg_patch, 'pipe_cfgs', {'1-MD2PIP': new}, version)
        self.port._cfg_patch(self.core, 'pipe_cfgs', {f'{KEY}.pipe_parm_pipe_tx': 'in/new.txt'}, version)
        self.assertEqual(self.stored_tx(), 'in/new.txt')

    def test_cfg_set_many(self):
        version, value = self.area()
        value[KEY]['pipe_parm_pipe_tx'] = self.outside_file
        self.refused(self.port._cfg_set_many, [{'area': 'pipe_cfgs', 'value': value, 'base_version': version}])
        value[KEY]['pipe_parm_pipe_tx'] = 'ok.txt'
        self.port._cfg_set_many(self.core, [{'area': 'pipe_cfgs', 'value': value, 'base_version': version}])
        self.assertEqual(self.stored_tx(), 'ok.txt')

    def test_old_path_stays_writable_unchanged(self):
        self.cfg._config['pipe_cfgs'][KEY]['pipe_parm_pipe_tx'] = self.outside_file
        self.at_start(KEY, 'pipe_parm_pipe_tx', self.outside_file)
        version, value = self.area()
        value[KEY]['pipe_parm_PacLen'] = 64                  # another field of the pipe with the old path
        self.port._cfg_set(self.core, 'pipe_cfgs', value, version)
        self.assertEqual(self.cfg.get_pipe_CFG()[KEY]['pipe_parm_PacLen'], 64)
        version, _value = self.area()
        from core.ui_port.commands import JobFailed
        with self.assertRaises(JobFailed):                    # another outside path: new
            self.port._cfg_patch(self.core, 'pipe_cfgs',
                                 {f'{KEY}.pipe_parm_pipe_tx': os.path.join(self.out, 'b.txt')}, version)

    def test_rule_error_fails_closed(self):
        version, value = self.area()
        value[KEY]['pipe_parm_PacLen'] = 64
        with mock.patch.object(P, 'check_area', side_effect=RuntimeError('x')):
            from core.ui_port.commands import JobFailed
            with self.assertRaises(JobFailed):
                self.port._cfg_set(self.core, 'pipe_cfgs', value, version)


class StationDialogTest(_Dirs):
    def tab(self, tx, rx='', typ=None, call='MD1PIP'):
        from cfg.constant import CLI_TYP_PIPE
        var = lambda v: SimpleNamespace(get=lambda: v)        # noqa: E731
        return SimpleNamespace(_cli_select_var=var(CLI_TYP_PIPE if typ is None else typ), call_var=var(call),
                               _tx_filename_var=var(tx), _rx_filename_var=var(rx), _backend_var=var('file'))

    def errors(self, tab):
        from gui.settings.guiStationSettings import StatSetTab
        return StatSetTab.path_errors(tab)

    def test_dialog(self):
        self.assertEqual(self.errors(self.tab(self.outside_file, os.path.join(self.out, 'r'))), ['TX', 'RX'])
        self.assertEqual(self.errors(self.tab('tx.txt', 'rx.txt')), [])
        self.assertEqual(self.errors(self.tab(self.outside_file, typ='no pipe')), [])
        self.at_start('-1-MD1PIP', 'pipe_parm_pipe_tx', self.outside_file)
        self.assertEqual(self.errors(self.tab(self.outside_file)), [])

    def test_text_in_all_languages(self):
        from fnc.str_fnc import get_strTab
        for lang in range(11):
            with self.subTest(lang):
                text = get_strTab('ptab_pipe_err_path', lang)
                self.assertIn('{}', text)
                self.assertIn('data/pipe/', text)


class ImportTest(_Dirs):
    def test_import_brings_no_path(self):
        from cfg import cfg_transfer as T
        src = Main_CFG()
        src._config['pipe_cfgs'][KEY] = pipe(tx=self.outside_file, rx='../rx.txt')   # as a foreign file has it
        doc = T.loads_export(T.dumps_export(T.build_export(src)))
        dst_dir = tempfile.TemporaryDirectory()
        self.addCleanup(dst_dir.cleanup)
        here = os.getcwd()
        os.chdir(dst_dir.name)
        try:
            os.makedirs(os.path.join('data', 'userdata'))
            dst = Main_CFG()
            for mode in T.MODES:
                with self.subTest(mode):
                    T.apply_import(dst, doc, modes={'pipes': mode}, sections=['pipes'], backup=False)
                    got = dst.get_pipe_CFG().get(KEY, {})
                    self.assertEqual((got.get('pipe_parm_pipe_tx', ''), got.get('pipe_parm_pipe_rx', '')),
                                     ('', ''))
                    self.assertEqual(P.check_area(dst.get_pipe_CFG()), [])
            dst.flush_saves(timeout=5)
        finally:
            os.chdir(here)


class ImportLocalTest(_Dirs):
    """ CORE-266: PoPT.py --import-cfg FILE --local at the terminal, 'yes' to every question (the run of
    DEV-Testwache): a TX/RX path against the rule stays local all the same """

    class _Tty(__import__('io').StringIO):
        def isatty(self):
            return True

    def run_import(self, pipes, answers=('yes',) * 5):
        from cfg import cfg_transfer as T
        from core import console_cfg as C
        self.cfg = Main_CFG()
        doc = T.build_export(self.cfg, sections=['pipes'])
        doc['sections']['pipes']['pipe_cfgs'] = pipes
        file = os.path.join(self.out, 'popt_export.json')
        T.save_export(file, doc)
        answers, lines = list(answers), []
        with mock.patch.object(C, '_audit_fnc', return_value=lambda *a, **k: True):
            rc = C.import_cfg(self.cfg, file, local=True, ask=lambda q: answers.pop(0), out=lines.append,
                              stdin=self._Tty())
        self.cfg.flush_saves(timeout=5)
        return rc, '\n'.join(lines), self.cfg.get_CFG_by_key('pipe_cfgs')

    def test_outside_path_refused_after_yes(self):
        rc, text, pipes = self.run_import({KEY: pipe(tx=self.outside_file, rx=os.path.join(self.out, 'rx.txt'))})
        self.assertEqual(rc, 0, text)
        self.assertIn(f'Pipe {KEY}: TX/RX file outside data/pipe/<id>/ - refused', text)
        self.assertEqual((pipes[KEY]['pipe_parm_pipe_tx'], pipes[KEY]['pipe_parm_pipe_rx']), ('', ''))
        self.assertEqual(P.check_area(pipes), [])

    def test_folder_symlink_refused_after_yes(self):
        os.symlink(self.out, os.path.join(self.pipe_dir(), 'link'))
        absolute = os.path.abspath(os.path.join('data', 'pipe', KEY, 'link', 'tx.txt'))
        for value in ('link/tx.txt', absolute):
            with self.subTest(value):
                rc, text, pipes = self.run_import({KEY: pipe(tx=value)})
                self.assertEqual(rc, 0, text)
                self.assertEqual(pipes[KEY]['pipe_parm_pipe_tx'], '')

    def test_existing_old_path_stays_and_inside_path_taken(self):
        # counter-check: a path in the pipe folder is taken after 'yes'
        rc, text, pipes = self.run_import({KEY: pipe(tx='in/tx.txt', rx='rx.txt')})
        self.assertEqual((rc, pipes[KEY]['pipe_parm_pipe_tx'], pipes[KEY]['pipe_parm_pipe_rx']),
                         (0, 'in/tx.txt', 'rx.txt'), text)
        self.assertNotIn('refused', text)

    def test_tcp_pipe_with_outside_path_not_asked(self):
        rc, text, pipes = self.run_import({KEY: pipe(tx=self.outside_file, backend='tcp-server',
                                                      pipe_parm_Proto=True)}, answers=('yes',))
        self.assertEqual(rc, 0, text)
        self.assertNotIn('ASKED SEPARATELY', text)                # refused: no question of its own
        self.assertEqual(pipes[KEY]['pipe_parm_pipe_tx'], '')
        self.assertNotEqual(pipes[KEY]['pipe_parm_backend'], 'tcp-server')     # all local fields stay


class OtherWaysTest(_Dirs):
    """ CORE-266: the other ways that store pipe_cfgs as a whole - --set-cfg, PRP SET_CONFIG (check_section) and
    Main_CFG.set_CFG_by_key (what both and the import end in) """

    def setUp(self):
        super().setUp()
        self.cfg = Main_CFG()
        self.cfg._config['pipe_cfgs'][KEY] = pipe(tx='tx.txt')

    def test_set_cfg_by_key(self):
        bad = {KEY: pipe(tx=self.outside_file)}
        with self.assertRaises(ValueError) as ctx:
            self.cfg.set_CFG_by_key('pipe_cfgs', bad)
        self.assertNotIn(self.out, str(ctx.exception))
        self.assertEqual(self.cfg.get_pipe_CFG()[KEY]['pipe_parm_pipe_tx'], 'tx.txt')
        self.cfg.set_CFG_by_key('pipe_cfgs', {KEY: pipe(tx='other.txt')})          # counter-check
        self.assertEqual(self.cfg.get_pipe_CFG()[KEY]['pipe_parm_pipe_tx'], 'other.txt')
        self.cfg.set_CFG_by_key('other_key', {'pipe_parm_pipe_tx': self.outside_file})   # other keys: no rule

    def test_console_set_cfg(self):
        # --set-cfg refused the local file fields before (set_refused); stays so, the area rule is a second wall
        from core import console_cfg as C
        lines = []
        with mock.patch.object(C, '_audit_fnc', return_value=lambda *a, **k: True):
            rc = C.set_cfg(self.cfg, f'pipe_cfgs.{KEY}.pipe_parm_pipe_tx', self.outside_file, out=lines.append)
        self.assertNotEqual(rc, 0, lines)
        self.assertEqual(self.cfg.get_pipe_CFG()[KEY]['pipe_parm_pipe_tx'], 'tx.txt')
        os.symlink(self.out, os.path.join(self.pipe_dir(), 'link'))
        with mock.patch.object(C, '_audit_fnc', return_value=lambda *a, **k: True):
            rc = C.set_cfg(self.cfg, f'pipe_cfgs.{KEY}.pipe_parm_pipe_tx', 'link/tx.txt', out=lines.append)
        self.assertNotEqual(rc, 0, lines)
        self.assertEqual(self.cfg.get_pipe_CFG()[KEY]['pipe_parm_pipe_tx'], 'tx.txt')

    def test_prp_check_section(self):
        from prp.prp_admin import cfg_apply
        reason = cfg_apply.check_section(None, 'pipe_cfgs', {KEY: pipe(rx=os.path.join(self.out, 'rx.txt'))})
        self.assertIn('pipe_parm_pipe_rx', reason or '')
        self.assertNotIn(self.out, reason)
        self.assertIsNone(cfg_apply.check_section(None, 'pipe_cfgs', {KEY: pipe(rx='rx.txt')}))


class LaterSymlinkTest(_Dirs):
    """ SECURITY>CORE-200 KANN: a stored pipe path that breaks the rule only later (a symlink out of the pipe
    folder made after the start). An import of several sections refuses before it writes anything (the probe
    of every section, cfg_transfer._probe_writes); cfg.set_many puts the areas back (_restore writes _config) """

    def setUp(self):
        super().setUp()
        os.makedirs(os.path.join(self.pipe_dir(), 'sub'))
        self.cfg = Main_CFG()
        self.cfg._config['pipe_cfgs'][KEY] = pipe(tx='sub/tx.txt')        # fine when stored
        os.rmdir(os.path.join(self.pipe_dir(), 'sub'))
        os.symlink(self.out, os.path.join(self.pipe_dir(), 'sub'))         # now it leads out

    def test_import_of_two_sections_writes_nothing(self):
        from cfg import cfg_transfer as T
        doc = T.build_export(self.cfg, sections=['pipes', 'web'])
        doc['sections']['pipes']['pipe_cfgs'][KEY]['pipe_parm_PacLen'] = 64
        doc['sections']['web']['web']['bbs']['port'] = 10094
        before_web = self.cfg.get_web_cfg()['bbs']['port']
        with self.assertRaises(T.TransferError):
            T.apply_import(self.cfg, doc, modes={'pipes': T.MODE_REPLACE, 'web': T.MODE_REPLACE},
                           sections=['web', 'pipes'], backup=False)
        self.assertEqual(self.cfg.get_web_cfg()['bbs']['port'], before_web)
        self.assertEqual(self.cfg.get_pipe_CFG()[KEY]['pipe_parm_PacLen'], pipe()['pipe_parm_PacLen'])

    def test_set_many_writes_nothing(self):
        from cfg.cfg_mirror import apply_set_many
        items = []
        for area in ('web', 'pipe_cfgs'):
            version, value = self.cfg.get_area(area)
            if area == 'web':
                value['bbs']['port'] = 10094
            else:
                value[KEY]['pipe_parm_PacLen'] = 64
            items.append({'area': area, 'value': value, 'base_version': version})
        before = (self.cfg.get_web_cfg()['bbs']['port'], self.cfg.versions.get('web'))
        ok, error, _versions = apply_set_many(items, cfg=self.cfg, save=False)
        self.assertFalse(ok)
        self.assertIn('pipe_cfgs', error)
        self.assertEqual((self.cfg.get_web_cfg()['bbs']['port'], self.cfg.versions.get('web')), before)


class OldPathSendTest(_Dirs):
    """ a path stored at the start: used with the WARNING; sending takes the TX file over (rename to .popt-tx) and
    deletes the work file when sent - doc/protokolle/pipe.md 3.5 (the handbook says nothing more) """

    def test_old_path_used_with_warning(self):
        from core.pipe.backends import file_dev
        with mock.patch.object(file_dev, '_OLD_WARNED', set()), \
                self.assertLogs('PoPT', logging.WARNING) as logs:
            be = file_dev.FileBackend(tx_path=self.outside_file, pipe_id=KEY, data_path='data/', poll_s=0.5,
                                      clock=lambda: 100.0)
            be.open()
            self.assertEqual(be.state, 'up')
            be.tick(now=100.0)
        self.assertTrue(any('old setting' in line for line in logs.output))
        self.assertFalse(os.path.exists(self.outside_file))             # taken over
        self.assertTrue(os.path.exists(self.outside_file + file_dev.WORK_SUFFIX))
        be.close()
        shutil.rmtree(self.out, ignore_errors=True)


if __name__ == '__main__':
    unittest.main()
