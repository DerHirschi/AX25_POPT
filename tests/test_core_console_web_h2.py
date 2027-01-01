"""
A5/H2 (gap audits R42): headless, the System-Web access could not be set - '--for sys' always failed (N50 not
there) but stood in --help, and roles per call were not settable. Now
'--set-password CALL --for web [--role admin|operator|viewer]' and '--for web --clear [--yes]' go the way of the
user DB window (rights_manager.set_gui_access). Security conditions A-G (SECURITY>KOORDINATION-119).
Example values only (MD<n>xxx).
"""
import io
import json
import os
import re
import tempfile
import unittest
from unittest import mock

import cli  # noqa: F401  (import order)
import core.console_access as ca
from tests.log_assert import assert_no_logs
from tests.test_core_console_access import BLOCKER, MAIN, _run

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PW = 'ein-langes-web-pw'

SHOW = BLOCKER + r'''
import json
from UserDB.UserDBmain import USER_DB
e = USER_DB.get_entry('MD2XYZ', add_new=False)
print('GUI', json.dumps(dict(role=getattr(e, 'gui_role', '') if e else '',
                             hash=bool(getattr(e, 'gui_pw_hash', None)) if e else False)))
'''


class TestUnits(unittest.TestCase):
    def setUp(self):
        _watch = mock.Mock()
        _watch.return_value.not_written.return_value = []
        for p in (mock.patch.object(ca, 'FileWatch', _watch), mock.patch.object(ca, 'check_writable', return_value='')):
            p.start()
            self.addCleanup(p.stop)
        self.db = mock.Mock(_save_blocked=False)
        self.audit = []

        def spy(*a, **kw):
            self.audit.append((a, kw))
            return True
        p = mock.patch.object(ca, '_audit_fnc', return_value=spy)
        p.start()
        self.addCleanup(p.stop)

    def test_roles_match_rights_manager(self):
        from UserDB.rights_manager import GUI_ROLES
        self.assertEqual(ca.SYSWEB_ROLES, GUI_ROLES)
        from PoPT import parse_args
        for role in GUI_ROLES:
            self.assertEqual(parse_args(['--set-password', 'MD2XYZ', '--for', 'web', '--role', role]).pw_role, role)

    def test_unknown_role_rc2_with_list(self):
        from PoPT import parse_args
        err = io.StringIO()
        with mock.patch('sys.stderr', err), self.assertRaises(SystemExit) as cm:
            parse_args(['--set-password', 'MD2XYZ', '--for', 'web', '--role', 'root'])
        self.assertEqual(cm.exception.code, 2)
        # Python 3.13 dropped the quotes around argparse choices: check the words only
        msg = err.getvalue()
        self.assertIn('root', msg)
        for role in ('admin', 'operator', 'viewer'):
            self.assertIn(role, msg)

    def test_goes_through_set_gui_access_and_audits(self):
        with mock.patch('UserDB.rights_manager.get_gui_access', return_value=None), \
                mock.patch('UserDB.rights_manager.set_gui_access', return_value='') as setter:
            self.assertEqual(ca.set_password('MD2XYZ-3', 'web', PW, user_db=self.db, role='operator'), '')
        setter.assert_called_once_with('MD2XYZ', 'operator', PW, user_db=self.db, by='console')
        self.assertEqual([a[0][:2] for a in self.audit], [('web_sys', 'gui_role_set'), ('web_sys', 'gui_pw_set')])
        for args, kw in self.audit:
            self.assertEqual(kw['by'], 'console')
            self.assertNotIn(PW, repr((args, kw)))

    def test_audit_error_never_stops(self):
        # False: audit_offline logged it itself (throttled ERROR) -> only the console note here
        for name, fnc, level in (('raises', mock.Mock(side_effect=OSError('disk')), 'WARNING'),
                                 ('False', mock.Mock(return_value=False), None), ('missing', None, 'ERROR')):
            with self.subTest(name), mock.patch.object(ca, '_audit_fnc', return_value=fnc), \
                    mock.patch('UserDB.rights_manager.get_gui_access', return_value={'role': 'admin'}), \
                    mock.patch('UserDB.rights_manager.set_gui_access', return_value=''), \
                    (self.assertLogs(ca.logger, level) if level else assert_no_logs(self, ca.logger, 'WARNING')):
                out = []
                self.assertEqual(ca.run_set_password('MD2XYZ', 'web', from_stdin=True, out=out.append,
                                                     stdin=io.StringIO(PW + '\n')), ca.EXIT_OK)
                self.assertEqual(out[-1], 'Warning: ' + ca.AUDIT_NOT_WRITTEN)

    def test_same_role_only_pw_line(self):
        with mock.patch('UserDB.rights_manager.get_gui_access', return_value={'role': 'admin'}), \
                mock.patch('UserDB.rights_manager.set_gui_access', return_value=''):
            self.assertEqual(ca.set_password('MD2XYZ', 'web', PW, user_db=self.db, role='admin'), '')
        self.assertEqual([a[0][1] for a in self.audit], ['gui_pw_set'])

    def test_role_kept_or_needed(self):
        with mock.patch('UserDB.rights_manager.get_gui_access', return_value={'role': 'viewer'}), \
                mock.patch('UserDB.rights_manager.set_gui_access', return_value='') as setter:
            self.assertEqual(ca.set_password('MD2XYZ', 'web', PW, user_db=self.db), '')
        self.assertEqual(setter.call_args[0][1], 'viewer')
        with mock.patch('UserDB.rights_manager.get_gui_access', return_value=None), \
                mock.patch('UserDB.rights_manager.set_gui_access') as setter:
            self.assertIn('give --role', ca.set_password('MD2XYZ', 'web', PW, user_db=self.db))
        setter.assert_not_called()

    def test_error_keys_as_text(self):
        with mock.patch('UserDB.rights_manager.set_gui_access', return_value='gui_pw_short'):
            self.assertIn('at least 10', ca.set_password('MD2XYZ', 'web', 'kurz', user_db=self.db, role='admin'))
        self.assertEqual(self.audit, [])                        # nothing set, nothing audited

    def test_role_only_with_web(self):
        out = []
        self.assertEqual(ca.run_set_password('MD2XYZ', 'prp', role='admin', out=out.append), ca.EXIT_ERROR)
        self.assertIn('--role only goes with --for web', out[0])

    def test_clear_needs_yes_or_question(self):
        out = []
        with mock.patch.object(ca, 'clear_web_access') as clear:
            self.assertEqual(ca.run_clear_web('MD2XYZ', out=out.append, stdin=io.StringIO()), ca.EXIT_ERROR)
            self.assertIn('needs --yes', out[-1])
            tty = mock.Mock(isatty=lambda: True)
            self.assertEqual(ca.run_clear_web('MD2XYZ', out=out.append, stdin=tty, ask=lambda _q: 'n'), ca.EXIT_ERROR)
            clear.assert_not_called()
            clear.return_value = ''
            self.assertEqual(ca.run_clear_web('MD2XYZ', out=out.append, stdin=tty, ask=lambda _q: 'y'), ca.EXIT_OK)
            self.assertEqual(ca.run_clear_web('MD2XYZ', yes=True, out=out.append), ca.EXIT_OK)
        self.assertEqual(clear.call_count, 2)

    def test_clear_removes_role_and_audits(self):
        with mock.patch('UserDB.rights_manager.get_gui_access', return_value={'role': 'admin'}), \
                mock.patch('UserDB.rights_manager.set_gui_access', return_value='') as setter:
            self.assertEqual(ca.clear_web_access('MD2XYZ-1', user_db=self.db), '')
        setter.assert_called_once_with('MD2XYZ', '', user_db=self.db, by='console')
        self.assertEqual([a[0][1] for a in self.audit], ['gui_role_set', 'gui_pw_removed'])

    def test_help_names_sys(self):
        from PoPT import parse_args
        out = io.StringIO()
        with mock.patch('sys.stdout', out), self.assertRaises(SystemExit):
            parse_args(['--help'])
        text = out.getvalue()
        # N169: 'sys' is back, apart from 'prp'
        self.assertIn('{prp,sys,telnet,web}', text)


class TestBbsPartnerOption(unittest.TestCase):
    """ H4: --bbs-partner is a console tool; without DEV-BBS's module (before its merge) a clear rc 2 """

    def test_args_and_dispatch(self):
        import PoPT
        args = PoPT.parse_args(['--bbs-partner', 'MD2BBS,0,192.0.2.10,10093'])
        self.assertTrue(PoPT.has_console_tool(args))
        self.assertFalse(PoPT.has_console_tool(PoPT.parse_args([])))
        try:
            import bbs.bbs_console_partner as mod
        except ImportError:
            out = io.StringIO()
            with mock.patch('sys.stdout', out):
                self.assertEqual(PoPT.run_console_tools(args), 2)
            self.assertIn('not available', out.getvalue())
            return
        with mock.patch.object(mod, 'run_bbs_partner', return_value=0) as run:
            self.assertEqual(PoPT.run_console_tools(args), 0)
        run.assert_called_once_with(PoPT.POPT_CFG, 'MD2BBS,0,192.0.2.10,10093')


class TestSetLevel(unittest.TestCase):
    """ H3: --set-level CALL LEVEL through DEV-UserDB's set_rights_level / known_rights_levels """

    def setUp(self):
        _watch = mock.Mock()
        _watch.return_value.not_written.return_value = []
        for p in (mock.patch.object(ca, 'FileWatch', _watch), mock.patch.object(ca, 'check_writable', return_value='')):
            p.start()
            self.addCleanup(p.stop)
        self.db = mock.Mock(_save_blocked=False)
        self.audit = []

        def spy(*a, **kw):
            self.audit.append((a, kw))
            return True
        p = mock.patch.object(ca, '_audit_fnc', return_value=spy)
        p.start()
        self.addCleanup(p.stop)

    def _rm(self, setter_result=''):
        known = mock.Mock(return_value=('guest', 'user', 'admin'))     # known_rights_levels() takes no argument
        setter = mock.Mock(return_value=setter_result)
        return (mock.patch('UserDB.rights_manager.known_rights_levels', known, create=True),
                mock.patch('UserDB.rights_manager.set_rights_level', setter, create=True), setter)

    def test_sets_and_audits(self):
        pk, ps, setter = self._rm()
        with pk, ps:
            self.assertEqual(ca.set_level('MD2XYZ-7', 'admin', user_db=self.db), '')
        setter.assert_called_once_with('MD2XYZ-7', 'admin', user_db=self.db, by='console')    # exactly this call
        (args, kw), = self.audit
        self.assertEqual(args[:2], ('rights', 'level_set'))
        self.assertEqual((kw['call'], kw['level'], kw['by']), ('MD2XYZ-7', 'admin', 'console'))
        self.assertEqual(kw['old'], '-')                    # no entry before (Mock db): '-'

    def test_old_level_in_audit(self):
        import types
        db = types.SimpleNamespace(_save_blocked=False, db={'MD2XYZ': types.SimpleNamespace(rights='guest'),
                                                            'MD3ABC': types.SimpleNamespace(rights={'x': 1})})
        pk, ps, _setter = self._rm()
        with pk, ps:
            self.assertEqual(ca.set_level('MD2XYZ', 'admin', user_db=db), '')
            self.assertEqual(ca.set_level('MD3ABC', 'user', user_db=db), '')
        self.assertEqual([kw['old'] for _a, kw in self.audit], ['guest', 'custom'])

    def test_unknown_level_lists_known(self):
        pk, ps, setter = self._rm()
        with pk, ps:
            error = ca.set_level('MD2XYZ', 'root', user_db=self.db)
        self.assertIn('guest/user/admin', error)
        setter.assert_not_called()
        self.assertEqual(self.audit, [])

    def test_setter_error_no_audit(self):
        pk, ps, _setter = self._rm('rights_err_call')
        with pk, ps:
            self.assertIn('no valid call', ca.set_level('MD2XYZ', 'user', user_db=self.db))
        self.assertEqual(self.audit, [])

    def test_without_userdb_setter_rc2(self):
        from UserDB import rights_manager
        if hasattr(rights_manager, 'set_rights_level'):
            self.skipTest('DEV-UserDB setter merged')
        out = []
        self.assertEqual(ca.run_set_level('MD2XYZ', 'admin', out=out.append), ca.EXIT_ERROR)
        self.assertIn('not available', out[0])

    def test_real_setter_end_to_end(self):
        # counter-check with DEV-UserDB's setter in an own data folder: level stored, unknown level rc 2
        from UserDB import rights_manager
        if not hasattr(rights_manager, 'set_rights_level'):
            self.skipTest('before DEV-UserDB 2fcb6e75')
        with tempfile.TemporaryDirectory() as tmp:
            res = _run(MAIN, tmp, ['--nogui', '--set-level', 'MD2XYZ', 'admin'])
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
            show = _run(BLOCKER + "\nfrom UserDB.UserDBmain import USER_DB\n"
                        "e = USER_DB.get_entry('MD2XYZ', add_new=False)\nprint('LEVEL', getattr(e, 'rights', None))\n",
                        tmp)
            self.assertIn('LEVEL admin', show.stdout, show.stdout + show.stderr)
            res = _run(MAIN, tmp, ['--nogui', '--set-level', 'MD2XYZ', 'root'])
            self.assertEqual(res.returncode, 2, res.stdout + res.stderr)
            self.assertIn("unknown level 'root'", res.stdout)

    def test_args(self):
        import PoPT
        args = PoPT.parse_args(['--set-level', 'MD2XYZ', 'admin'])
        self.assertEqual(args.set_level, ['MD2XYZ', 'admin'])
        self.assertTrue(PoPT.has_console_tool(args))


class TestOnlyLocal(unittest.TestCase):
    """ G: console_access is imported by PoPT.py alone (counter-check to the allow list of OnlyLocalTest) """

    def test_import_scan(self):
        # console_access and console_rights (DEV-Rechte L-R1/L-R3, CORE>RECHTE-1): PoPT.py alone imports them;
        # console_rights itself may use the helpers of console_access
        allowed = {os.path.join('core', 'console_rights.py'): 'from core.console_access'}
        pattern = re.compile(r'^\s*(from\s+core(\.console_(access|rights)|'
                             r'\s+import\s+[^\n]*\bconsole_(access|rights)\b)|'
                             r'import\s+core\.console_(access|rights)|'
                             r'(from|import)\s+bbs(\.bbs_console_partner|\s+import\s+[^\n]*\bbbs_console_partner\b))',
                             re.M)
        found = []
        for top in ('cli', 'web', 'prp', 'ax25', 'core', 'UserDB', 'gui', 'fnc', 'cfg', 'bbs', 'ax25aprs'):
            for folder, _dirs, files in os.walk(os.path.join(ROOT, top)):
                for name in files:
                    if name.endswith('.py'):
                        path = os.path.join(folder, name)
                        with open(path, encoding='utf-8') as f:
                            text = f.read()
                        rel = os.path.relpath(path, ROOT)
                        hits = [m.group(0).strip() for m in pattern.finditer(text)]
                        if rel in allowed:
                            hits = [h for h in hits if not h.startswith(allowed[rel])]
                        if hits:
                            found.append(rel)
        self.assertEqual(found, [])
        with open(os.path.join(ROOT, 'PoPT.py'), encoding='utf-8') as f:
            popt = f.read()
        self.assertRegex(popt, r'from core\.console_access import')
        self.assertRegex(popt, r'from core import console_rights|from core\.console_rights import')


class TestAuditFile(unittest.TestCase):
    """ E counter-check with DEV-Security's audit_offline (from its merge on): exactly one web_sys/gui_pw_set
    line with the call and without the password in data/security/audit_YYYY-MM.jsonl of the test folder """

    def setUp(self):
        if ca._audit_fnc() is None:
            self.skipTest('core.security.audit_file not merged yet (006f3cd0)')
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = self._tmp.name

    def _lines(self):
        folder = os.path.join(self.dir, 'data', 'security')
        rows = []
        for name in sorted(os.listdir(folder)) if os.path.isdir(folder) else ():
            if name.startswith('audit_') and name.endswith('.jsonl'):
                with open(os.path.join(folder, name), encoding='utf-8') as f:
                    text = f.read()
                self.assertNotIn(PW, text)
                rows += [json.loads(ln) for ln in text.splitlines() if ln.strip()]
        return rows

    def test_one_line_per_change(self):
        args = ['--nogui', '--set-password', 'MD2XYZ', '--for', 'web', '--role', 'admin', '--password-stdin']
        res = _run(MAIN, self.dir, args, stdin_text=PW + '\n')
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertNotIn('Warning', res.stdout)
        rows = [r for r in self._lines() if 'MD2XYZ' in json.dumps(r)]
        acts = [json.dumps(r) for r in rows]
        self.assertEqual(sum('gui_pw_set' in a for a in acts), 1, acts)
        self.assertEqual(sum('gui_role_set' in a for a in acts), 1, acts)
        # same role again: only one more password line
        res = _run(MAIN, self.dir, args, stdin_text=PW + '-2\n')
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        acts = [json.dumps(r) for r in self._lines() if 'MD2XYZ' in json.dumps(r)]
        self.assertEqual((sum('gui_pw_set' in a for a in acts), sum('gui_role_set' in a for a in acts)), (2, 1))


class TestEndToEnd(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = self._tmp.name

    def show(self):
        res = _run(SHOW, self.dir)
        line = [ln for ln in res.stdout.splitlines() if ln.startswith('GUI ')][0]
        return json.loads(line[4:])

    def test_set_and_clear_headless(self):
        args = ['--nogui', '--set-password', 'MD2XYZ', '--for', 'web', '--role', 'operator', '--password-stdin']
        res = _run(MAIN, self.dir, args, stdin_text=PW + '\n')
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertNotIn(PW, res.stdout + res.stderr)
        self.assertNotIn(PW, ' '.join(args))                     # never in argv
        self.assertEqual(self.show(), {'role': 'operator', 'hash': True})
        # --clear without a terminal and without --yes: refused, nothing changed
        res = _run(MAIN, self.dir, ['--nogui', '--set-password', 'MD2XYZ', '--for', 'web', '--clear'])
        self.assertEqual(res.returncode, 2, res.stdout + res.stderr)
        self.assertEqual(self.show(), {'role': 'operator', 'hash': True})
        res = _run(MAIN, self.dir, ['--nogui', '--set-password', 'MD2XYZ', '--for', 'web', '--clear', '--yes'])
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertEqual(self.show(), {'role': '', 'hash': False})

    def test_no_role_refused(self):
        res = _run(MAIN, self.dir, ['--nogui', '--set-password', 'MD3NEU', '--for', 'web', '--password-stdin'],
                   stdin_text=PW + '\n')
        self.assertEqual(res.returncode, 2, res.stdout + res.stderr)
        self.assertIn('give --role', res.stdout)

    def test_running_popt_refused(self):
        # D: a running PoPT holds the instance lock -> rc 2, nothing written
        from core.instance_lock import InstanceLock, LOCK_FILE
        os.makedirs(os.path.join(self.dir, 'data'), exist_ok=True)
        lock = InstanceLock(path=os.path.join(self.dir, 'data', LOCK_FILE))
        self.assertTrue(lock.acquire())
        try:
            res = _run(MAIN, self.dir, ['--nogui', '--set-password', 'MD2XYZ', '--for', 'web', '--role', 'admin',
                                        '--password-stdin'], stdin_text=PW + '\n')
        finally:
            lock.release()
        self.assertEqual(res.returncode, 2, res.stdout + res.stderr)
        self.assertEqual(self.show(), {'role': '', 'hash': False})


if __name__ == '__main__':
    unittest.main()
