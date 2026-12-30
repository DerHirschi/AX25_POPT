"""
H1 (gap audit R42 part 4): System-Web and BBS-Web could not be switched on headless. Now
'--web sys|bbs on|off [--web-port N]' (core/console_web.py, interface CORE>WEB-7) stores the switch through
POPT_CFG.set_web_listener (DEV-Config), audits web_sys|web_bbs enabled|disabled and leaves host, TLS,
allow_plain and allowed_hosts alone. Example values only (MD<n>xxx, ports from 10093).
"""
import io
import json
import os
import re
import tempfile
import unittest
from unittest import mock

import cli  # noqa: F401  (import order)
import core.console_web as cw
from tests.test_core_console_access import BLOCKER, MAIN, _run

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PW = 'ein-langes-web-pw'

SHOW = BLOCKER + r'''
import json
from cfg.popt_config import POPT_CFG
web = POPT_CFG.get_web_cfg()
print('WEB', json.dumps({a: {k: web[a].get(k) for k in ('enabled', 'port', 'host', 'allow_plain', 'tls_cert',
                                                        'allowed_hosts')} for a in ('sys', 'bbs')}))
'''


class FakeCfg:
    def __init__(self, ok=True):
        self.ok = ok
        self.calls = []
        self.web = {'sys': {'enabled': False, 'host': '127.0.0.1', 'port': 10082},
                    'bbs': {'enabled': False, 'host': '127.0.0.1', 'port': 10081}}

    def set_web_listener(self, area, enabled=None, port=None):
        self.calls.append((area, enabled, port))
        if not self.ok:
            return False
        if enabled is not None:
            self.web[area]['enabled'] = enabled
        if port is not None:
            self.web[area]['port'] = port
        return True

    def get_web_cfg(self):
        return self.web

    def save_MAIN_CFG_to_file(self):
        pass

    def flush_saves(self, timeout):
        return True


class TestUnits(unittest.TestCase):
    def setUp(self):
        watch = mock.Mock()
        watch.return_value.not_written.return_value = []
        for p in (mock.patch.object(cw, 'FileWatch', watch), mock.patch.object(cw, 'check_writable', return_value='')):
            p.start()
            self.addCleanup(p.stop)
        self.audit = []

        def spy(*a, **kw):
            self.audit.append((a, kw))
            return True
        p = mock.patch.object(cw, '_audit_fnc', return_value=spy)
        p.start()
        self.addCleanup(p.stop)
        self.out = []

    def run_web(self, cfg, *args, login=True, busy=False, **kw):
        return cw.run_web(cfg, *args, out=self.out.append, login_exists=lambda: login, in_use=lambda h, p: busy, **kw)

    def test_areas_match_cfg(self):
        from cfg.web_cfg import ALL_AREAS, GUI_AREA
        self.assertEqual(sorted(cw.AREAS), sorted(ALL_AREAS))         # R67: the remote GUI listener 'gui' too
        self.assertEqual(cw.GUI_AREA, GUI_AREA)

    def test_on_off_through_setter_and_audited(self):
        cfg = FakeCfg()
        self.assertEqual(self.run_web(cfg, 'bbs', 'on', port=10094), 0)
        self.assertEqual(self.run_web(cfg, 'bbs', 'off'), 0)
        self.assertEqual(cfg.calls, [('bbs', True, 10094), ('bbs', False, None)])
        self.assertEqual([(a[:2], kw['by'], kw['port']) for a, kw in self.audit],
                         [(('web_bbs', 'enabled'), 'console', 10094), (('web_bbs', 'disabled'), 'console', 10094)])
        self.assertIn('next PoPT start', self.out[0])

    def test_bad_values_rc2_nothing_changed(self):
        for args, kw in ((('www', 'on'), {}), (('sys', 'an'), {}), (('sys', 'on'), {'port': 70000})):
            with self.subTest(args=args, kw=kw):
                cfg = FakeCfg(ok='port' not in kw)
                self.assertEqual(self.run_web(cfg, *args, **kw), 2)
                self.assertFalse(cfg.web['sys']['enabled'])
        self.assertIn('--web-port: must be 1-65535', self.out[-1])                # the cause: the port
        cfg = FakeCfg(ok=False)                                                      # another cause
        self.assertEqual(self.run_web(cfg, 'sys', 'on', port=10094), 2)
        self.assertIn('not stored (web settings refused', self.out[-1])
        self.assertNotIn('port', self.out[-1].split('not stored')[1])
        from cfg.web_cfg import RANGES
        self.assertEqual((cw.PORT_MIN, cw.PORT_MAX), RANGES['port'])
        self.assertEqual(self.audit, [])

    def test_browser_blocked_port_refused(self):
        """ E11.89 (handbook: stored only if the listener could start so): --web bbs|sys on --web-port N alone
            (set_web_listener) stored a port browsers block; the start only said 'not started' """
        for area, port in (('bbs', 10080), ('sys', 6667), ('bbs', None)):
            with self.subTest(area=area, port=port):
                cfg = FakeCfg()
                if port is None:
                    cfg.web['bbs']['port'] = 10080                # stored before: 'on' alone is checked too
                self.assertEqual(self.run_web(cfg, area, 'on', port=port), 2)
                self.assertIn('blocked by browsers', self.out[-1])
                self.assertIn('nothing changed', self.out[-1])
                self.assertEqual(cfg.calls, [])
        cfg = FakeCfg()
        cfg.web['bbs']['port'] = 10080
        self.assertEqual(self.run_web(cfg, 'bbs', 'off'), 0)            # off: as before
        self.assertEqual(self.run_web(cfg, 'bbs', 'on', port=10094), 0)  # counter-check: another port
        self.assertEqual(cfg.calls, [('bbs', False, None), ('bbs', True, 10094)])
        self.assertEqual(self.audit[-1][1]['port'], 10094)

    def test_not_written_rc2(self):
        cfg = FakeCfg()
        with mock.patch.object(cfg, 'flush_saves', return_value=False):
            self.assertEqual(self.run_web(cfg, 'sys', 'on'), 2)
        self.assertEqual(self.audit, [])

    def test_notes_on_switching_on(self):
        cfg = FakeCfg()
        self.assertEqual(self.run_web(cfg, 'sys', 'on', login=False, busy=True), 0)
        text = '\n'.join(self.out)
        self.assertIn('--set-password CALL --for web --role admin', text)
        self.assertIn('in use', text)
        # counter-check: with a login and a free port no note; switching off never notes
        self.out.clear()
        self.assertEqual(self.run_web(cfg, 'sys', 'on'), 0)
        self.assertEqual(len(self.out), 1)
        self.out.clear()
        self.assertEqual(self.run_web(cfg, 'sys', 'off', login=False, busy=True), 0)
        self.assertEqual(len(self.out), 1)
        # BBS web: no System-Web login hint
        self.out.clear()
        self.run_web(cfg, 'bbs', 'on', login=False)
        self.assertNotIn('--set-password', '\n'.join(self.out))

    def test_sys_outside_loopback_noted(self):
        cfg = FakeCfg()
        cfg.web['sys']['host'] = '192.0.2.10'
        self.run_web(cfg, 'sys', 'on')
        self.assertIn('this computer only', '\n'.join(self.out))

    def test_audit_error_never_stops(self):
        for fnc in (mock.Mock(side_effect=OSError('disk')), mock.Mock(return_value=False), None):
            with self.subTest(fnc=fnc), mock.patch.object(cw, '_audit_fnc', return_value=fnc):
                self.out.clear()
                self.assertEqual(self.run_web(FakeCfg(), 'bbs', 'on'), 0)
                self.assertIn(cw.AUDIT_NOT_WRITTEN, self.out)

    def test_sys_login_exists(self):
        from types import SimpleNamespace as NS
        db = mock.Mock()
        db.get_database.return_value = {'MD2XYZ': NS(gui_role='admin', gui_pw_hash=None),
                                        'MD3ABC': NS(gui_role='', gui_pw_hash='x')}
        with mock.patch('UserDB.rights_manager.gui_role_of', return_value='admin'):
            self.assertFalse(cw.sys_login_exists(db))
            db.get_database.return_value['MD4DEF'] = NS(gui_role='viewer', gui_pw_hash='h')
            self.assertTrue(cw.sys_login_exists(db))
        with mock.patch('UserDB.rights_manager.gui_role_of', return_value=''):     # blocked
            self.assertFalse(cw.sys_login_exists(db))

    def test_parse_args(self):
        from PoPT import parse_args, has_console_tool
        args = parse_args(['--web', 'sys', 'on', '--web-port', '10095'])
        self.assertEqual((args.web, args.web_port), (['sys', 'on'], 10095))
        self.assertTrue(has_console_tool(args))
        err = io.StringIO()
        with mock.patch('sys.stderr', err), self.assertRaises(SystemExit) as cm:   # alone: refused, never ignored
            parse_args(['--web-port', '10095'])
        self.assertEqual(cm.exception.code, 2)
        self.assertIn('--web-port only goes with --web', err.getvalue())
        self.assertFalse(has_console_tool(parse_args([])))
        err = io.StringIO()
        with mock.patch('sys.stderr', err), self.assertRaises(SystemExit) as cm:
            parse_args(['--web', 'sys', 'on', '--web-port', 'x'])
        self.assertEqual(cm.exception.code, 2)


class TestOnlyLocal(unittest.TestCase):
    """ console_web is imported by PoPT.py alone """

    def test_import_scan(self):
        pattern = re.compile(r'^\s*(from\s+core(\.console_web|\s+import\s+[^\n]*\bconsole_web\b)|'
                             r'import\s+core\.console_web)', re.M)
        found = []
        for top in ('cli', 'web', 'prp', 'ax25', 'core', 'UserDB', 'gui', 'fnc', 'cfg', 'bbs', 'ax25aprs'):
            for folder, _dirs, files in os.walk(os.path.join(ROOT, top)):
                for name in files:
                    if name.endswith('.py'):
                        path = os.path.join(folder, name)
                        with open(path, encoding='utf-8') as f:
                            if pattern.search(f.read()):
                                found.append(os.path.relpath(path, ROOT))
        self.assertEqual(found, [])
        with open(os.path.join(ROOT, 'PoPT.py'), encoding='utf-8') as f:
            self.assertRegex(f.read(), r'from core\.console_web import')


class TestEndToEnd(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = self._tmp.name

    def show(self):
        res = _run(SHOW, self.dir)
        line = [ln for ln in res.stdout.splitlines() if ln.startswith('WEB ')][0]
        return json.loads(line[4:])

    def audit_rows(self):
        folder = os.path.join(self.dir, 'data', 'security')
        rows = []
        for name in sorted(os.listdir(folder)) if os.path.isdir(folder) else ():
            if name.startswith('audit_') and name.endswith('.jsonl'):
                with open(os.path.join(folder, name), encoding='utf-8') as f:
                    rows += [json.loads(ln) for ln in f.read().splitlines() if ln.strip()]
        return [json.dumps(r) for r in rows if 'web_sys' in json.dumps(r) or 'web_bbs' in json.dumps(r)]

    def test_switch_headless_and_back(self):
        before = self.show()
        self.assertFalse(before['bbs']['enabled'])
        res = _run(MAIN, self.dir, ['--nogui', '--web', 'bbs', 'on', '--web-port', '10096'])
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        after = self.show()
        self.assertEqual((after['bbs']['enabled'], after['bbs']['port']), (True, 10096))
        for key in ('host', 'allow_plain', 'tls_cert', 'allowed_hosts'):     # untouched
            self.assertEqual(after['bbs'][key], before['bbs'][key], key)
        self.assertEqual(after['sys'], before['sys'])
        res = _run(MAIN, self.dir, ['--nogui', '--web', 'bbs', 'off'])
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertEqual((self.show()['bbs']['enabled'], self.show()['bbs']['port']), (False, 10096))
        if cw._audit_fnc() is not None:
            acts = self.audit_rows()
            self.assertEqual((sum('enabled' in a for a in acts), sum('disabled' in a for a in acts)), (1, 1), acts)

    def test_sys_without_login_noted(self):
        res = _run(MAIN, self.dir, ['--nogui', '--web', 'sys', 'on'])
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertIn('--set-password CALL --for web --role admin', res.stdout)
        self.assertTrue(self.show()['sys']['enabled'])
        # counter-check: with a System-Web login no note
        res = _run(MAIN, self.dir, ['--nogui', '--set-password', 'MD2XYZ', '--for', 'web', '--role', 'admin',
                                    '--password-stdin'], stdin_text=PW + '\n')
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        res = _run(MAIN, self.dir, ['--nogui', '--web', 'sys', 'on'])
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertNotIn('--set-password', res.stdout)

    def test_bad_values_and_running_popt_refused(self):
        before = self.show()
        for args in (['--web', 'sys', 'on', '--web-port', '70000'], ['--web', 'www', 'on'],
                     ['--web-port', '10097']):
            res = _run(MAIN, self.dir, ['--nogui'] + args)
            self.assertEqual(res.returncode, 2, (args, res.stdout + res.stderr))
        self.assertEqual(self.show(), before)
        from core.instance_lock import InstanceLock, LOCK_FILE
        os.makedirs(os.path.join(self.dir, 'data'), exist_ok=True)
        lock = InstanceLock(path=os.path.join(self.dir, 'data', LOCK_FILE))
        self.assertTrue(lock.acquire())
        try:
            res = _run(MAIN, self.dir, ['--nogui', '--web', 'sys', 'on'])
        finally:
            lock.release()
        self.assertEqual(res.returncode, 2, res.stdout + res.stderr)
        self.assertEqual(self.show(), before)


if __name__ == '__main__':
    unittest.main()
