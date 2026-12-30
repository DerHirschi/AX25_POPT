import cli  # noqa: F401  (import order: avoids circular imports)
"""
V1 of the headless gap report (KOORDINATION>CONFIG-46): PoPT.py --import-cfg FILE --local. At the console of
this computer the sysop may also set the local fields a foreign file never sets (listeners, programs,
protection, paths): only at a terminal, every such field shown, one question; the remote commands (PRP
RUN_COMMAND) a question of their own; web allow_plain never; an audit line through audit_offline.
"""
import copy
import io
import os
import tempfile
import unittest
from unittest import mock

from cfg import cfg_transfer as T
from cfg.ext_process_cfg import EXT_PROCESS_KEYS
from cfg.popt_config import Main_CFG
from cfg_tmpdir import TmpDataDirMixin
from core import console_cfg as C

TEST_IP = '192.0.2.10'
TEST_PORT = 10093


class _Tty(io.StringIO):
    def isatty(self):
        return True


def _program(name='dw', autostart=True):
    item = copy.deepcopy(EXT_PROCESS_KEYS)
    item.update(name=name, exe='/opt/example/direwolf', autostart=autostart)
    return item


class _Base(TmpDataDirMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.cfg = Main_CFG()

    def doc(self):
        """ an export with a web listener open, a program with autostart, remote commands on """
        doc = T.build_export(self.cfg, sections=['web', 'extproc', 'rights'])
        for area in ('bbs', 'sys'):
            doc['sections']['web']['web'][area].update(enabled=True, host=TEST_IP, port=TEST_PORT,
                                                       allow_plain=True)
        doc['sections']['extproc']['ext_process'] = [_program()]
        doc['sections']['rights']['prp_cfg'].update(admin_run_cmd=True, admin_run_cmd_whitelist=['*'])
        return doc


class CoreLocal(_Base):

    def test_normal_import_keeps_local_fields(self):          # counter-check: unchanged without local
        before_web, before_prp = self.cfg.get_web_cfg(), copy.deepcopy(self.cfg.get_CFG_by_key('prp_cfg'))
        T.apply_import(self.cfg, self.doc(), backup=False)
        web = self.cfg.get_web_cfg()
        for area in ('bbs', 'sys'):
            for key in ('enabled', 'host', 'port', 'allow_plain'):
                self.assertEqual(web[area][key], before_web[area][key], (area, key))
        self.assertIs(self.cfg.get_ext_process_cfg()[0]['autostart'], False)
        self.assertEqual(self.cfg.get_CFG_by_key('prp_cfg')['admin_run_cmd'], before_prp['admin_run_cmd'])

    def test_local_takes_them_but_not_allow_plain_nor_remote_cmds(self):
        before_prp = copy.deepcopy(self.cfg.get_CFG_by_key('prp_cfg'))
        T.apply_import(self.cfg, self.doc(), backup=False, local=True)
        web = self.cfg.get_web_cfg()
        for area in ('bbs', 'sys'):
            self.assertEqual((web[area]['enabled'], web[area]['host'], web[area]['port']),
                             (True, TEST_IP, TEST_PORT), area)
            self.assertIs(web[area]['allow_plain'], False, area)        # never, not even local
        self.assertIs(self.cfg.get_ext_process_cfg()[0]['autostart'], True)
        prp = self.cfg.get_CFG_by_key('prp_cfg')
        self.assertEqual((prp['admin_run_cmd'], prp['admin_run_cmd_whitelist']),
                         (before_prp['admin_run_cmd'], before_prp['admin_run_cmd_whitelist']))

    def test_remote_cmds_only_with_their_own_switch(self):
        T.apply_import(self.cfg, self.doc(), backup=False, local=True, remote_cmds=True)
        prp = self.cfg.get_CFG_by_key('prp_cfg')
        self.assertEqual((prp['admin_run_cmd'], prp['admin_run_cmd_whitelist']), (True, ['*']))

    def test_preview_lists_and_warns(self):
        preview = T.preview_import(self.cfg, self.doc(), local=True)
        local = {path for info in preview.values() for path, _b, _a in info['local_changes']}
        self.assertIn('web.bbs.host', local)
        self.assertIn('ext_process.0.autostart', local)
        self.assertFalse(any('allow_plain' in path for path in local))
        cmds = {path for info in preview.values() for path, _b, _a in info['remote_cmd_changes']}
        self.assertIn('prp_cfg.admin_run_cmd', cmds)
        self.assertFalse(local & cmds)
        warnings = [w for info in preview.values() for w in info['warnings']]
        self.assertTrue(any(w.startswith('Listener opens to the network: web bbs') for w in warnings), warnings)
        self.assertTrue(any(w.startswith('Program will be started: /opt/example/direwolf') for w in warnings))

    def test_preview_without_local_has_no_local_keys(self):
        preview = T.preview_import(self.cfg, self.doc())
        self.assertFalse(any('local_changes' in info for info in preview.values()))

    def test_secret_value_masked(self):
        self.assertEqual(T._show_value(('aprs_srv', 'secret'), 'abc'), '***')
        self.assertEqual(T._show_value(('web', 'bbs', 'host'), TEST_IP), '"{}"'.format(TEST_IP))
        self.assertTrue(T._show_value(('x',), 'y' * 500).endswith('...'))

    def test_protection_off_warned(self):
        sec = self.cfg.get_CFG_by_key('security')
        sec['enabled'] = True
        self.cfg.set_security_cfg(sec)
        doc = T.build_export(self.cfg, sections=['security'])
        doc['sections']['security']['security']['enabled'] = False
        preview = T.preview_import(self.cfg, doc, local=True)
        self.assertIn('Protection off: security.enabled', preview['security']['warnings'])


class ConsoleLocal(_Base):

    def setUp(self):
        super().setUp()
        self._dir = tempfile.TemporaryDirectory()
        self.addCleanup(self._dir.cleanup)
        self.file = os.path.join(self._dir.name, 'popt_export.json')
        T.save_export(self.file, self.doc())
        self.audit = []
        patcher = mock.patch.object(C, '_audit_fnc', return_value=self._audit_rec)
        patcher.start()
        self.addCleanup(patcher.stop)

    def _audit_rec(self, *args, **kw):
        self.audit.append((args, kw))
        return True

    def run_import(self, answers, stdin=None, dry_run=False):
        lines, asked = [], []

        def ask(question):
            asked.append(question)
            return answers.pop(0)
        rc = C.import_cfg(self.cfg, self.file, local=True, ask=ask, out=lines.append, dry_run=dry_run,
                          stdin=_Tty() if stdin is None else stdin)
        return rc, lines, asked

    def test_no_terminal_refused(self):
        before = self.cfg.get_web_cfg()
        rc, lines, asked = self.run_import([], stdin=io.StringIO())
        self.assertEqual(rc, C.EXIT_ERROR)
        self.assertEqual(asked, [])
        self.assertIn('terminal', lines[0])
        self.assertEqual(self.cfg.get_web_cfg(), before)

    def test_dry_run_shows_without_terminal(self):
        rc, lines, asked = self.run_import([], stdin=io.StringIO(), dry_run=True)
        self.assertEqual(rc, C.EXIT_OK)
        self.assertEqual(asked, [])
        text = '\n'.join(lines)
        self.assertIn('web.bbs.host: ', text)
        self.assertIn('WARNING: Program will be started', text)
        self.assertIn('Remote commands from the file', text)

    def test_no_stops_everything(self):
        before = self.cfg.get_web_cfg()
        rc, lines, asked = self.run_import(['no'])
        self.assertEqual((rc, len(asked)), (C.EXIT_ERROR, 1))
        self.assertEqual(self.cfg.get_web_cfg(), before)
        self.assertEqual(self.audit, [])

    def test_yes_then_no_remote_cmds(self):
        before_cmd = self.cfg.get_CFG_by_key('prp_cfg')['admin_run_cmd']
        rc, lines, asked = self.run_import(['yes', 'no'])
        self.assertEqual((rc, len(asked)), (C.EXIT_OK, 2), lines)
        self.assertEqual(self.cfg.get_web_cfg()['bbs']['host'], TEST_IP)
        self.assertEqual(self.cfg.get_CFG_by_key('prp_cfg')['admin_run_cmd'], before_cmd)
        (args, kw), = self.audit
        self.assertEqual(args[:2], ('console', 'cfg_import_local'))
        self.assertIs(kw['remote_cmds'], False)
        self.assertIn('web.bbs.host', kw['fields'].split(','))                 # SOLL C: paths, no values
        self.assertNotIn('prp_cfg.admin_run_cmd', kw['fields'])
        self.assertTrue({'listener', 'program'} <= set(kw['warn'].split(',')), kw['warn'])
        self.assertNotIn('remote_cmds', kw['warn'])
        self.assertNotIn(TEST_IP, repr(self.audit))                    # numbers only, never values

    def test_yes_yes_takes_remote_cmds(self):
        rc, _lines, _asked = self.run_import(['ja', 'yes'])
        self.assertEqual(rc, C.EXIT_OK)
        self.assertIs(self.cfg.get_CFG_by_key('prp_cfg')['admin_run_cmd'], True)
        self.assertIs(self.audit[0][1]['remote_cmds'], True)

    def test_without_local_no_question(self):
        lines, asked = [], []
        rc = C.import_cfg(self.cfg, self.file, ask=asked.append, out=lines.append, stdin=io.StringIO())
        self.assertEqual((rc, asked, self.audit), (C.EXIT_OK, [], []))
        self.assertNotEqual(self.cfg.get_web_cfg()['bbs']['host'], TEST_IP)




class SecurityReview(_Base):
    """ SECURITY>CONFIG-22 SOLL A-C and the glb_rights decision (KOORDINATION>CONFIG-49) """

    def test_generic_warnings(self):
        sec = self.cfg.get_CFG_by_key('security')
        sec.update(protect_private=True, whitelist={}, trusted_proxies={})
        self.cfg.set_security_cfg(sec)
        doc = T.build_export(self.cfg, sections=['security', 'web', 'bbs'], strip_addresses=False)
        doc['sections']['security']['security'].update(
            protect_private=False, whitelist={'telnet': {'enabled': True, 'nets': ['192.0.2.0/24']}},
            trusted_proxies={'web': ['192.0.2.1']})
        doc['sections']['web']['web']['bbs']['behind_proxy'] = True
        doc['sections']['bbs']['bbs_main'].update(passive_fwd=True, auto_conn=True)
        bbs = self.cfg.get_BBS_cfg()
        bbs['auto_conn'] = False
        self.cfg.set_BBS_cfg(bbs)
        preview = T.preview_import(self.cfg, doc, local=True)
        warnings = [w for info in preview.values() for w in info['warnings']]
        for line in ('Switched on: security.whitelist.telnet.enabled',
                     'List widened: security.whitelist.telnet.nets (+1)',
                     'List widened: security.trusted_proxies.web (+1)',
                     'Protection off: security.protect_private', 'Switched on: web.bbs.behind_proxy',
                     'Switched on: bbs_main.passive_fwd', 'Switched on: bbs_main.auto_conn'):
            self.assertIn(line, warnings)
        self.assertNotIn('Switched on: web.bbs.host', warnings)                  # an address is no switch
        kinds = {k for info in preview.values() for k in info['warn_kinds']}
        self.assertTrue({'trust', 'protection'} <= kinds, kinds)

    def test_notify_target_and_urls_masked(self):
        url = 'https://api.example.org/bot123456:FAKE-TOKEN/sendMessage'
        self.assertEqual(T._show_value(('notify', 'targets', 'tg', 'api_url'), url), '***')
        self.assertEqual(T._show_value(('notify', 'targets', 'tg', 'chat_ids'), ['1', '2']), '***')
        self.assertEqual(T._show_value(('x', 'link'), url), '"https://api.example.org/..."')

    def test_block_list_stays_local(self):
        rights = self.cfg.get_CFG_by_key('glb_rights')
        rights['block_list'] = ['MD9BAD']
        self.cfg.set_CFG_by_key('glb_rights', rights)
        doc = T.build_export(self.cfg, sections=['rights'])
        doc['sections']['rights']['glb_rights']['block_list'] = []
        result = T.apply_import(self.cfg, doc, backup=False)
        self.assertEqual(self.cfg.get_CFG_by_key('glb_rights')['block_list'], ['MD9BAD'])
        self.assertIn('glb_rights.block_list', result['kept_local'])

    def test_default_level_opening_reported(self):
        rights = self.cfg.get_CFG_by_key('glb_rights')
        rights['default_level'] = 'minimal'
        self.cfg.set_CFG_by_key('glb_rights', rights)
        doc = T.build_export(self.cfg, sections=['rights'])
        doc['sections']['rights']['glb_rights']['default_level'] = 'guest'
        preview = T.preview_import(self.cfg, doc, local=True)['rights']
        self.assertIn(('glb_rights.default_level', 'minimal', 'guest'), preview['local_changes'])
        self.assertIn('Node opened: glb_rights.default_level: minimal -> guest', preview['warnings'])
        result = T.apply_import(self.cfg, doc, backup=False)                  # a normal import takes it ...
        self.assertEqual(self.cfg.get_CFG_by_key('glb_rights')['default_level'], 'guest')
        self.assertIn('glb_rights.default_level: minimal -> guest', result['weaker'])   # ... and reports it
        doc['sections']['rights']['glb_rights']['default_level'] = 'minimal'    # closing: no report
        self.assertEqual(T.apply_import(self.cfg, doc, backup=False)['weaker'], [])

    def test_level_rank_follows_the_command_sets(self):
        # SECURITY>CONFIG-23 MUSS: the rank must follow the commands without login of the factory table
        from cfg.default_config import getNew_RightLevelTab
        table = getNew_RightLevelTab()
        order = sorted((lvl for lvl in T.RIGHT_LEVEL_RANK if lvl in table and lvl not in ('extended', 'admin')),
                       key=T.RIGHT_LEVEL_RANK.get)
        self.assertEqual(order, ['minimal', 'telnet_guest', 'guest', 'basic'])
        for low, high in zip(order, order[1:]):
            self.assertLessEqual(set(table[low]['no_login']), set(table[high]['no_login']), (low, high))
            self.assertLess(T.RIGHT_LEVEL_RANK[low], T.RIGHT_LEVEL_RANK[high])

    def test_minimal_to_guest_is_an_opening(self):
        self.assertEqual(T._rights_openings({'default_level': 'minimal'}, {'default_level': 'guest'}),
                         ['glb_rights.default_level: minimal -> guest'])
        self.assertEqual(T._rights_openings({'default_level': 'guest'}, {'default_level': 'minimal'}), [])
        self.assertTrue(T._rights_openings({'default_level': 'basic'}, {'default_level': 'own_level'}))

    def test_converse_admins_stay_local(self):
        paths = T.IMPORT_LOCAL_PATHS['converse']
        self.assertIn(('admins',), paths)
        self.assertIn(('chanops',), paths)
        from cfg import cfg_schema
        for entry in cfg_schema.SCHEMA:
            if entry['path'].split('.')[:2] in (['converse', 'admins'], ['converse', 'chanops']):
                self.assertFalse(entry['remote'], entry['path'])          # never written by PRP

    def test_audit_list_cut(self):
        self.assertEqual(C._audit_list(['a', 'b']), 'a,b')
        cut = C._audit_list(['x' * 90, 'y' * 90, 'z' * 90, 'w'])
        self.assertEqual(cut, 'x' * 90 + ',' + 'y' * 90 + ',+2')
        self.assertLessEqual(len(cut), C.AUDIT_VALUE_MAX)


def _pipe(**kw):
    from cfg.default_config import getNew_pipe_cfg
    conf = getNew_pipe_cfg()
    conf.update(pipe_parm_own_call='MD1ABC-3', pipe_parm_port=0, pipe_parm_Proto=False, pipe_parm_permanent=False)
    conf.update(kw)
    return conf


class PipesLocal(_Base):
    """ PLAN-HEADLESS>CONFIG-5: a connected pipe or a TCP server open to the network asks per pipe """

    def pipe_doc(self, tmp):
        doc = T.build_export(self.cfg, sections=['pipes'])
        doc['sections']['pipes']['pipe_cfgs'] = {
            'MD1ABC-3': _pipe(pipe_parm_Proto=True, pipe_parm_backend='tcp-server',
                              pipe_be_address=[TEST_IP, TEST_PORT]),
            'MD1ABC-4': _pipe(pipe_parm_own_call='MD1ABC-4', pipe_parm_pipe_tx=os.path.join(tmp, 'no', 'tx.txt'),
                              pipe_parm_pipe_rx=os.path.join(tmp, 'rx.txt')),
        }
        return doc

    def test_questions_and_path_checks(self):
        with tempfile.TemporaryDirectory() as tmp:
            preview = T.preview_import(self.cfg, self.pipe_doc(tmp), local=True)['pipes']
        (key, text), = preview['pipe_questions']
        self.assertEqual(key, 'MD1ABC-3')
        self.assertIn('takes connects to MD1ABC-3 on port 0 into backend tcp-server', text)
        self.assertIn('opens a TCP port to the network: {}:{}'.format(TEST_IP, TEST_PORT), text)
        # CORE-266: paths outside data/pipe/<id>/ are refused (the console says so), no folder warning for them
        self.assertEqual([w for w in preview['warnings'] if 'MD1ABC-4' in w], [])
        with tempfile.TemporaryDirectory() as tmp:
            doc = self.pipe_doc(tmp)
            self.assertEqual(C._pipes_path_refused(doc, ['pipes']), {'MD1ABC-4'})

    def test_refused_pipe_keeps_local_fields(self):
        with tempfile.TemporaryDirectory() as tmp:
            T.apply_import(self.cfg, self.pipe_doc(tmp), backup=False, local=True, pipes_refused={'MD1ABC-3'})
            pipes = self.cfg.get_CFG_by_key('pipe_cfgs')
            self.assertIs(pipes['MD1ABC-3']['pipe_parm_Proto'], False)       # new pipe from a file: UI pipe
            self.assertNotEqual(pipes['MD1ABC-3']['pipe_parm_backend'], 'tcp-server')
            # CORE-266: a path outside data/pipe/<id>/ from the file is refused with --local too
            self.assertEqual(pipes['MD1ABC-4']['pipe_parm_pipe_rx'], '')

    def test_console_asks_per_pipe_audit_without_addresses(self):
        audit = []
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(C, '_audit_fnc', return_value=lambda *a, **k: audit.append((a, k)) or True):
            file = os.path.join(tmp, 'popt_export.json')
            T.save_export(file, self.pipe_doc(tmp))
            answers, asked = ['yes', 'no'], []
            rc = C.import_cfg(self.cfg, file, local=True, ask=lambda q: asked.append(q) or answers.pop(0),
                              out=lambda line: None, stdin=_Tty())
        self.assertEqual(rc, C.EXIT_OK)
        self.assertEqual(len(asked), 2)
        self.assertTrue(asked[1].startswith('Pipe MD1ABC-3: '), asked)
        self.assertIs(self.cfg.get_CFG_by_key('pipe_cfgs')['MD1ABC-3']['pipe_parm_Proto'], False)
        self.assertEqual(audit[0][1]['pipes'], '')                         # refused: not in the audit
        self.assertNotIn(TEST_IP, repr(audit))


class ImportScan(unittest.TestCase):
    """ CORE>CONFIG-23: core.console_cfg (asks at the terminal) is used by PoPT.py only """

    def test_only_popt_imports_console_cfg(self):
        import ast
        repo = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        users = []
        for folder, dirs, files in os.walk(repo):
            dirs[:] = [d for d in dirs if d not in ('tests', '.git', 'data', '__pycache__', 'venv', '.venv')]
            for name in files:
                if not name.endswith('.py'):
                    continue
                path = os.path.join(folder, name)
                with open(path, encoding='utf-8') as file:
                    try:
                        tree = ast.parse(file.read())
                    except SyntaxError:
                        continue
                for node in ast.walk(tree):
                    mods = [a.name for a in node.names] if isinstance(node, ast.Import) else \
                        [node.module or ''] if isinstance(node, ast.ImportFrom) else []
                    if any(m == 'core.console_cfg' for m in mods) or (
                            isinstance(node, ast.ImportFrom) and node.module == 'core'
                            and any(a.name == 'console_cfg' for a in node.names)):
                        users.append(os.path.relpath(path, repo))
        self.assertEqual(sorted(set(users)), ['PoPT.py'])


class EndToEnd(unittest.TestCase):
    """ CORE>CONFIG-23: PoPT.py --import-cfg FILE --local without a terminal: rc 2, nothing changed """

    def test_no_terminal_rc2_unchanged(self):
        from test_core_console_cfg import SETUP, MAIN, BLOCKER, _run
        export = BLOCKER + r'''
import sys
from cfg.popt_config import POPT_CFG
from cfg import cfg_transfer as T
doc = T.build_export(POPT_CFG, sections=['web'])
doc['sections']['web']['web']['bbs'].update(enabled=True, host='192.0.2.10')
T.save_export(sys.argv[1], doc)
'''
        show = BLOCKER + r'''
from cfg.popt_config import POPT_CFG
web = POPT_CFG.get_web_cfg()['bbs']
print('WEB', web['enabled'], web['host'])
'''
        with tempfile.TemporaryDirectory() as tmp:
            file = os.path.join(tmp, 'popt_export.json')
            self.assertEqual(_run(SETUP, tmp).returncode, 0)
            before = _run(show, tmp).stdout
            self.assertEqual(_run(export, tmp, [file]).returncode, 0)
            res = _run(MAIN, tmp, ['--import-cfg', file, '--local'])
            self.assertEqual(res.returncode, 2, res.stdout + res.stderr)
            self.assertIn('terminal', res.stdout)
            self.assertEqual(_run(show, tmp).stdout, before)
            self.assertIn('WEB False', before)
            res = _run(MAIN, tmp, ['--local'])
            self.assertEqual(res.returncode, 2)
            self.assertIn('--local needs --import-cfg', res.stderr)


if __name__ == '__main__':
    unittest.main()
