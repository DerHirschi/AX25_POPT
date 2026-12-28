import cli  # noqa: F401  (import order: avoids circular imports)
"""
KOORDINATION>CORE-96 3 (Config point 27): cfg.export / cfg.import through the facade (core/ui_port/cfg_transfer_port.py)
- slow commands with a result (commands.command(result=True)), admin, local only. Each test runs in its own temporary
working directory with a Main_CFG of its own (tests/cfg_tmpdir.py, filled as in test_cfg_transfer); addresses
RFC 5737, secrets dummies, calls MD<n>xxx.
"""
import json
import os
import stat
import threading
import time
import unittest
from unittest import mock

from cfg import cfg_transfer as T
from cfg_tmpdir import TmpDataDirMixin
from core.ui_port import COMMANDS, CommandRefused, LocalClient
from core.ui_port import cfg_transfer_port as P
from core.ui_port.client import NetSession
from core.ui_port.commands import command
from core.ui_port.jobs import JobFailed
from core.ui_port.queries import RESULT_MAX_BYTES
from test_cfg_transfer import SECRET, filled_cfg
from test_ui_port_s2_facade import Rec, fake_core
from log_assert import assert_no_logs

RAW = ('203.0.113.7', '203.0.113.9', '203.0.113.10', 'aprs.example.org', SECRET)


class Base(TmpDataDirMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.cfg = filled_cfg()
        patcher = mock.patch.object(P, '_cfg', return_value=self.cfg)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.core = fake_core()
        self.addCleanup(self.core.ui_jobs.stop, 2.0)
        self.core.ui_tasker_thread = threading.current_thread()
        self.admin = LocalClient(self.core)
        self.addCleanup(self.admin.close)
        self.rec = Rec()
        self.sub = self.admin.subscribe(self.rec, kinds={'job_done'})
        self.file = os.path.join(os.getcwd(), 'popt_config.json')

    def run_cmd(self, name, client=None, rec=None, sub=None, **args):
        client, rec, sub = client or self.admin, rec or self.rec, sub or self.sub
        job_id = client.call(name, **args)
        end = time.monotonic() + 10.0
        while time.monotonic() < end:
            sub.drain()
            for kind, fields in rec.got:
                if kind == 'job_done' and fields.get('id') == job_id:
                    return fields
            time.sleep(0.01)
        self.fail(f'no job_done for {name}')

    def ok(self, name, **args):
        done = self.run_cmd(name, **args)
        self.assertTrue(done['ok'], done['error'])
        return done['result']

    def error(self, name, **args) -> str:
        done = self.run_cmd(name, **args)
        self.assertFalse(done['ok'])
        self.assertIsNone(done.get('result'))
        return done['error']

    def assert_no_raw(self, value):
        text = json.dumps(value)
        for raw in RAW + (os.getcwd(),):
            self.assertNotIn(raw, text)


class TestRegistration(unittest.TestCase):
    def test_admin_local_slow_with_result(self):
        for name in ('cfg.export', 'cfg.import'):
            cmd = COMMANDS[name]
            self.assertEqual((cmd.role, cmd.local_only, cmd.slow, cmd.result), ('admin', True, True, True), name)
            self.assertIsNone(cmd.key)             # one waiting job per client, not per path

    def test_operator_and_network_refused(self):
        core = fake_core()
        self.addCleanup(core.ui_jobs.stop, 2.0)
        with self.assertRaises(CommandRefused):
            LocalClient(core, role='operator').call('cfg.export', path='/tmp/x.json')
        session = NetSession(core, role='admin')
        self.addCleanup(session.close)
        for name in ('cfg.export', 'cfg.import'):
            with self.assertRaises(CommandRefused):
                session.call(name, path='/tmp/x.json')

    def test_dry_run_is_the_default(self):
        self.assertEqual(COMMANDS['cfg.import'].args['dry_run'], (bool, True))

    def test_explicit_none_is_the_default(self):
        # CONFIG-75: None is the default of sections/modes, so an explicit None means "all"
        args = COMMANDS['cfg.import'].check_args({'path': '/x.json', 'sections': None, 'modes': None})
        self.assertEqual((args['sections'], args['modes']), (None, None))
        args = COMMANDS['cfg.export'].check_args({'path': '/x.json', 'sections': None})
        self.assertIsNone(args['sections'])

    def test_none_only_where_none_is_the_default(self):
        for args in ({'path': None}, {'path': '/x.json', 'dry_run': None}):
            with self.assertRaises(CommandRefused):
                COMMANDS['cfg.import'].check_args(args)


class TestExport(Base):
    def test_file_0600_all_but_the_gui_no_secret_no_path_in_the_result(self):
        result = self.ok('cfg.export', path=self.file)
        doc = T.load_export(self.file)
        self.assertNotIn('gui', doc['sections'])
        self.assertEqual(result['sections'], list(doc['sections']))
        self.assertIn('stations', result['sections'])
        self.assertFalse(result['with_secrets'])
        self.assertGreaterEqual(result['stripped'].get('aprs', 0), 1)       # ais_pass left out
        self.assertEqual(result['bytes'], os.path.getsize(self.file))
        if hasattr(os, 'fchmod'):
            self.assertEqual(stat.S_IMODE(os.stat(self.file).st_mode), 0o600)
        with open(self.file, encoding='utf-8') as f:
            self.assertNotIn(SECRET, f.read())
        self.assert_no_raw(result)

    def test_explicit_none_exports_all_but_the_gui(self):
        result = self.ok('cfg.export', path=self.file, sections=None)
        self.assertIn('stations', result['sections'])
        self.assertNotIn('gui', result['sections'])

    def test_sections_secrets_addresses(self):
        result = self.ok('cfg.export', path=self.file, sections=['aprs', 'ports'], with_secrets=True,
                         strip_addresses=True)
        self.assertEqual(result['sections'], ['ports', 'aprs'])
        with open(self.file, encoding='utf-8') as f:
            text = f.read()
        self.assertIn(SECRET, text)
        self.assertNotIn('203.0.113.7', text)
        self.assert_no_raw(result)

    def test_refused(self):
        self.assertIn('cfg_export_path', self.error('cfg.export', path='rel/popt.json'))
        self.assertIn('cfg_export_path', self.error('cfg.export', path=''))
        self.assertIn('belong to the user interface', self.error('cfg.export', path=self.file, sections=['gui']))
        self.assertIn('unknown nope', self.error('cfg.export', path=self.file, sections=['nope']))
        self.assertIn('cfg_export_sections', self.error('cfg.export', path=self.file, sections=[]))
        self.assertIn('cfg_export_sections', self.error('cfg.export', path=self.file, sections=['ports', 'ports']))
        self.assertFalse(os.path.exists(self.file))
        blocked = os.path.join(os.getcwd(), 'is_a_file')
        open(blocked, 'w').close()
        self.assertIn('cfg_export_path', self.error('cfg.export', path=os.path.join(blocked, 'x.json')))
        self.assertIn('cfg_export_path', self.error('cfg.export', path=os.path.join(os.getcwd(), 'new', 'x.json')))
        self.assertFalse(os.path.exists('new'))                 # no folders are made

    @unittest.skipIf(not hasattr(os, 'geteuid') or os.geteuid() == 0, 'root writes everywhere')
    def test_write_error(self):
        folder = os.path.join(os.getcwd(), 'ro')
        os.mkdir(folder, 0o500)
        try:
            self.assertIn('cfg_export_write', self.error('cfg.export', path=os.path.join(folder, 'x.json')))
        finally:
            os.chmod(folder, 0o700)             # before the temp dir goes (tearDown)


class TestExportTarget(Base):
    """ SECURITY>KOORDINATION-264 M1/M2: never replace a file silently, never into PoPT's data folder """

    def test_existing_file_kept_without_overwrite(self):
        victim = os.path.join(os.getcwd(), 'precious.txt')
        with open(victim, 'w') as f:
            f.write('keep me')
        self.assertIn('cfg_export_exists', self.error('cfg.export', path=victim))
        self.assertIn('cfg_export_exists', self.error('cfg.export', path=victim, overwrite=True))
        with open(victim) as f:
            self.assertEqual(f.read(), 'keep me')

    def test_overwrite_only_a_popt_export(self):
        self.ok('cfg.export', path=self.file, sections=['ports'])
        self.assertIn('cfg_export_exists', self.error('cfg.export', path=self.file))
        result = self.ok('cfg.export', path=self.file, sections=['aprs'], overwrite=True)
        self.assertEqual(result['sections'], ['aprs'])
        self.assertEqual(list(T.load_export(self.file)['sections']), ['aprs'])

    @unittest.skipUnless(hasattr(os, 'symlink'), 'no symlinks')
    def test_symlink_target_never_replaced(self):
        self.ok('cfg.export', path=self.file, sections=['ports'])
        link = os.path.join(os.getcwd(), 'link.json')
        os.symlink(self.file, link)
        self.assertIn('cfg_export_exists', self.error('cfg.export', path=link, overwrite=True))
        self.assertTrue(os.path.islink(link))

    def test_never_into_the_data_folder(self):
        from cfg.constant import CFG_data_path
        for target in (os.path.abspath(os.path.join(CFG_data_path, 'x.json')),
                       os.path.abspath(os.path.join(CFG_data_path, 'userdata', 'x.json')),
                       os.path.abspath(os.path.join(CFG_data_path, 'popt_cfg.popt'))):
            before = os.path.exists(target)
            self.assertIn('cfg_export_data_dir', self.error('cfg.export', path=target, overwrite=True))
            self.assertEqual(os.path.exists(target), before, target)

    @unittest.skipUnless(hasattr(os, 'symlink'), 'no symlinks')
    def test_never_into_the_data_folder_through_a_symlink(self):
        from cfg.constant import CFG_data_path
        link = os.path.join(os.getcwd(), 'outside')
        os.symlink(os.path.abspath(CFG_data_path), link)
        self.assertIn('cfg_export_data_dir', self.error('cfg.export', path=os.path.join(link, 'x.json')))
        self.assertFalse(os.path.exists(os.path.join(CFG_data_path, 'x.json')))


class TestExportTargetFoldingFs(Base):
    """ macOS: the file system folds case, normcase does not - '.../DATA/x.json' is the data folder """

    def folding(self):
        real = os.stat
        return mock.patch.object(P, '_stat', side_effect=lambda p: real(str(p).lower()))

    def test_upper_case_data_folder_refused(self):
        from cfg.constant import CFG_data_path
        upper = os.path.join(os.getcwd(), os.path.basename(os.path.normpath(CFG_data_path)).upper(), 'x.json')
        with self.folding():
            self.assertIn('cfg_export_data_dir', self.error('cfg.export', path=upper))
            self.assertIn('cfg_export_data_dir',
                          self.error('cfg.export', path=os.path.join(os.path.dirname(upper), 'USERDATA', 'x.json')))

    def test_counter_check_name_compare_lets_it_pass(self):
        """ the old name compare (normcase) does not see it: proof that the simulation hits the hole """
        from cfg.constant import CFG_data_path
        upper = os.path.join(os.getcwd(), os.path.basename(os.path.normpath(CFG_data_path)).upper(), 'x.json')
        folder = os.path.normcase(os.path.abspath(CFG_data_path))
        self.assertFalse(os.path.normcase(upper).startswith(folder.rstrip(os.sep) + os.sep))
        with self.folding():
            self.assertTrue(P._inside(upper, CFG_data_path))
        self.assertFalse(P._inside(os.path.join(os.getcwd(), 'other', 'x.json'), CFG_data_path))


class TestInsideByIdentity(Base):
    def test_other_name_same_folder(self):
        """ a folder that is the data folder under another name (bind mount, alias) - by st_dev/st_ino """
        from cfg.constant import CFG_data_path
        real = os.stat
        alias = os.path.join(os.getcwd(), 'alias')
        data = os.path.abspath(CFG_data_path)
        with mock.patch.object(P, '_stat', side_effect=lambda p: real(data if str(p) == alias else p)):
            self.assertTrue(P._inside(os.path.join(alias, 'x.json'), CFG_data_path))
        self.assertFalse(P._inside(os.path.join(alias, 'x.json'), CFG_data_path))


class TestExportAudit(Base):
    """ SECURITY>KOORDINATION-264 S1: an export with secrets is audited, names and flags only """

    def audited(self, **args):
        calls = []
        sec = mock.Mock()
        sec.audit = lambda *a, **k: calls.append((a, k))
        with mock.patch('core.security.get_security', return_value=sec):
            self.ok('cfg.export', path=self.file, **args)
        return calls

    def test_with_secrets_audited_without_path(self):
        calls = self.audited(sections=['aprs'], with_secrets=True)
        self.assertEqual(len(calls), 1)
        (service, action), detail = calls[0]
        self.assertEqual((service, action), ('ui', 'cfg_export'))
        self.assertEqual(detail, {'sections': 'aprs', 'with_secrets': True, 'strip_addresses': False})
        self.assertNotIn(os.getcwd(), repr(calls))

    def test_without_secrets_no_entry(self):
        self.assertEqual(self.audited(sections=['aprs']), [])

    def test_audit_failing_logged_export_written(self):
        with mock.patch('core.security.get_security', side_effect=RuntimeError('gone')), \
                self.assertLogs(level='WARNING'):
            self.ok('cfg.export', path=self.file, with_secrets=True)
        self.assertTrue(os.path.isfile(self.file))


class TestImport(Base):
    def setUp(self):
        super().setUp()
        doc = T.build_export(self.cfg, with_secrets=True)        # the gui section too, as an old file has it
        T.save_export(self.file, doc)
        conf = self.cfg.get_stat_CFG_fm_call('MD1ABC')
        conf['stat_parm_Name'] = 'Changed'
        self.cfg.set_stat_CFG_fm_conf(conf)
        self.gui_before = self.cfg.load_guiPARM_main()

    def name(self):
        return self.cfg.get_stat_CFG_fm_call('MD1ABC')['stat_parm_Name']

    def test_dry_run_shows_and_writes_nothing(self):
        result = self.ok('cfg.import', path=self.file)
        self.assertTrue(result['dry_run'])
        self.assertEqual(result['ui_sections'], ['gui'])
        rows = {row['name']: row for row in result['preview']}
        self.assertNotIn('gui', rows)
        self.assertNotIn('gui', result['file']['sections'])
        self.assertGreaterEqual(rows['stations']['changes'], 1)
        self.assertIn(['changed', ['stat_cfgs', 'MD1ABC', 'stat_parm_Name']], rows['stations']['details'])
        self.assertTrue(rows['stations']['restart'])
        self.assertEqual(self.name(), 'Changed')
        self.assertFalse(os.path.isdir(os.path.join('data', 'backup')))
        self.assert_no_raw(result)

    def test_import_backup_first_never_the_gui(self):
        result = self.ok('cfg.import', path=self.file, sections=['stations', 'aprs'], dry_run=False)
        self.assertFalse(result['dry_run'])
        self.assertEqual(result['sections'], ['stations', 'aprs'])
        self.assertTrue(result['restart'])
        self.assertEqual(self.name(), 'Alpha')
        self.assertTrue(result['backup'])
        self.assertTrue(os.path.isdir(os.path.join('data', 'backup', result['backup'])))
        self.assertEqual(self.cfg.load_guiPARM_main(), self.gui_before)
        self.assert_no_raw(result)

    def test_explicit_none_imports_all_but_the_gui(self):
        result = self.ok('cfg.import', path=self.file, sections=None, modes=None, dry_run=False)
        self.assertIn('stations', result['sections'])
        self.assertNotIn('gui', result['sections'])
        self.assertEqual(self.name(), 'Alpha')

    def test_all_sections_leave_the_gui_out(self):
        result = self.ok('cfg.import', path=self.file, dry_run=False)
        self.assertNotIn('gui', result['sections'])
        self.assertEqual(result['ui_sections'], ['gui'])
        self.assertEqual(self.cfg.load_guiPARM_main(), self.gui_before)

    def test_never_local_fields_or_remote_commands(self):
        with mock.patch.object(T, 'apply_import', wraps=T.apply_import) as apply:
            self.ok('cfg.import', path=self.file, sections=['stations'], dry_run=False)
        kwargs = apply.call_args[1]
        self.assertFalse(kwargs.get('local', False))
        self.assertFalse(kwargs.get('remote_cmds', False))
        self.assertEqual(kwargs['who'], 'UI')

    def test_modes(self):
        result = self.ok('cfg.import', path=self.file, sections=['ports'], modes={'ports': 'replace'})
        self.assertEqual({r['name']: r['mode'] for r in result['preview']}['ports'], 'replace')
        self.assertIn('cfg_import_modes', self.error('cfg.import', path=self.file, sections=['ports'],
                                                     modes={'ports': 'wipe'}))
        self.assertIn('cfg_import_modes', self.error('cfg.import', path=self.file, sections=['ports'],
                                                     modes={'stations': 'merge'}))

    def test_refused(self):
        self.assertIn('belong to the user interface',
                      self.error('cfg.import', path=self.file, sections=['gui'], dry_run=False))
        self.assertIn('cfg_import_sections: unknown', self.error('cfg.import', path=self.file, sections=['nope']))
        self.assertIn('cfg_import_path', self.error('cfg.import', path='popt_config.json'))
        self.assertIn('cfg_import_read', self.error('cfg.import', path=self.file + '.missing'))
        bad = os.path.join(os.getcwd(), 'bad.json')
        with open(bad, 'w', encoding='utf-8') as f:
            f.write('{"format": "something else"}')
        self.assertIn('cfg_import_invalid', self.error('cfg.import', path=bad))
        self.assertEqual(self.name(), 'Changed')

    def test_running_parts_fetched_and_reloaded(self):
        calls = []
        mcast = mock.Mock(mcast_save_cfgs=lambda: calls.append('save'),
                          reinit_mcast_cfgs=lambda: calls.append('reload'))
        self.core.get_mcast_server = lambda: mcast
        self.core.get_automation = lambda: None
        result = self.ok('cfg.import', path=self.file, sections=['mcast'], dry_run=False)
        self.assertEqual(calls, ['save', 'reload'])
        self.assertEqual(result['reloaded'], ['mcast'])

    def test_core_without_the_parts_is_quiet(self):
        with assert_no_logs(self, 'PoPT', level='ERROR'):
            result = self.ok('cfg.import', path=self.file, sections=['mcast', 'automation'], dry_run=False)
        self.assertEqual(result['reloaded'], [])

    def test_running_part_failing_is_logged_not_fatal(self):
        def broken():
            raise RuntimeError('mcast gone')
        self.core.get_mcast_server = broken
        with self.assertLogs(level='ERROR'):
            result = self.ok('cfg.import', path=self.file, sections=['mcast'], dry_run=False)
        self.assertEqual(result['sections'], ['mcast'])
        self.assertEqual(result['reloaded'], [])


class TestCommandResult(unittest.TestCase):
    """ commands.command(result=True): to the calling client only, sized like a slow query's answer """
    NAME = 'test.cmd_result'

    def setUp(self):
        def fnc(core, size=0, fail=False):
            if fail:
                raise JobFailed('refused here')
            return {'rows': [[1, 'MD2ABC']], 'pad': 'x' * size}
        command(self.NAME, role='operator', slow=True, local_only=True, result=True, args={'size': (int, 0),
                                                                                        'fail': (bool, False)})(fnc)
        self.addCleanup(COMMANDS.pop, self.NAME, None)
        self.core = fake_core()
        self.addCleanup(self.core.ui_jobs.stop, 2.0)
        self.core.ui_tasker_thread = threading.current_thread()

    def wait(self, sub, rec, job_id):
        end = time.monotonic() + 5.0
        while time.monotonic() < end:
            sub.drain()
            got = [f for k, f in rec.got if k == 'job_done' and f.get('id') == job_id]
            if got:
                return got[0]
            time.sleep(0.01)
        self.fail('no job_done')

    def test_result_to_the_caller_only(self):
        a, b = LocalClient(self.core, role='operator'), LocalClient(self.core, role='operator')
        rec_a, rec_b, rec_all = Rec(), Rec(), Rec()
        sub_a, sub_b = a.subscribe(rec_a, kinds={'job_done'}), b.subscribe(rec_b, kinds={'job_done'})
        sub_all = self.core.ui_events.subscribe(rec_all, kinds={'job_done'})
        job_id = a.call(self.NAME)
        done = self.wait(sub_a, rec_a, job_id)
        self.assertEqual(done['result'], {'rows': [[1, 'MD2ABC']], 'pad': ''})
        sub_b.drain()
        self.assertEqual(rec_b.got, [])
        sub_all.drain()
        self.assertTrue(rec_all.got)
        self.assertTrue(all('result' not in fields for _k, fields in rec_all.got))

    def test_too_large_and_failed(self):
        a, rec = LocalClient(self.core, role='operator'), Rec()
        sub = a.subscribe(rec, kinds={'job_done'})
        with assert_no_logs(self, 'PoPT', level='ERROR'):
            done = self.wait(sub, rec, a.call(self.NAME, size=RESULT_MAX_BYTES))
        self.assertTrue(done['ok'])                 # it ran: never ok False (fern_gui.md §5.3 M1, TW-R77-2)
        self.assertIn('result too large', done['result_lost'])
        self.assertIsNone(done.get('result'))
        done = self.wait(sub, rec, a.call(self.NAME, fail=True))
        self.assertEqual((done['ok'], done['error'], done.get('result')), (False, 'refused here', None))

    def test_without_result_flag_no_result(self):
        COMMANDS[self.NAME].result = False
        a, rec = LocalClient(self.core, role='operator'), Rec()
        sub = a.subscribe(rec, kinds={'job_done'})
        done = self.wait(sub, rec, a.call(self.NAME))
        self.assertTrue(done['ok'])
        self.assertNotIn('result', done)


if __name__ == '__main__':
    unittest.main()
