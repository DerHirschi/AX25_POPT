"""DEV-Rechte, rights gap check R42 L-R1/L-R3 (KOORDINATION 22.12., SECURITY>RECHTE-12: openings only with --yes): take back access and lock remote control
without GUI - PoPT.py --set-password CALL --for prp|telnet --clear, --telnet-mode, --block, --remote-lock
(core/console_rights.py). Saved at once, audited with audit_offline, own calls never blocked.

End-to-end runs are fresh interpreters in their own temporary working directory (like test_core_console_access),
tkinter blocked. Example values only: calls MD<n>xxx.
"""
import glob
import json
import os
import re
import tempfile
import unittest

from test_core_console_access import BLOCKER, MAIN, REPO, _run, _value

SHOW = BLOCKER + r'''
import json
from UserDB.UserDBmain import USER_DB
from core.security.remote_lock import lock_state
def one(call):
    e = USER_DB.db.get(call)
    return dict(prp=bool(getattr(e, 'prp_pw_sha256', None)) if e else False,      # N169: the PRP secret
                tn_hash=bool(getattr(e, 'telnet_pw_hash', None)) if e else False,
                tn_access=getattr(e, 'telnet_access', '') if e else '',
                blocked=bool(getattr(e, 'blocked', False)) if e else False)
print('USER', json.dumps({c: one(c) for c in ('MD2XYZ', 'MD2XYZ-5', 'MD1ABC')}))
print('LOCK', json.dumps(lock_state()['locked']))
'''


class HeadlessRevokeTest(unittest.TestCase):

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = self._tmp.name
        self.addCleanup(self._tmp.cleanup)
        # --setup alone would start PoPT: together with the first console tool it only sets up
        self._ok(self.main('--setup', '--call', 'MD1ABC', '--lang', 'EN', '--set-password', 'MD2XYZ', '--for', 'prp',
                           '--password-stdin', stdin='geheim-und-lang\n'))
        self._ok(self.main('--set-password', 'MD2XYZ', '--for', 'telnet', '--password-stdin',
                           stdin='telnet-pw-123\n'))

    def main(self, *args, stdin=None):
        return _run(MAIN, self.dir, ['--nogui'] + list(args), stdin_text=stdin)

    def _ok(self, res):
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertNotIn('Traceback', res.stdout + res.stderr)

    def _refused(self, res, text):
        self.assertEqual(res.returncode, 2, res.stdout + res.stderr)
        self.assertIn(text, res.stdout + res.stderr)          # option errors come from argparse (stderr)

    def show(self):
        res = _run(SHOW, self.dir)
        self._ok(res)
        return _value(res.stdout, 'USER'), _value(res.stdout, 'LOCK')

    def audit(self):
        lines = []
        for path in glob.glob(os.path.join(self.dir, 'data', 'security', 'audit_*.jsonl')):
            with open(path, encoding='utf-8') as f:
                lines += [json.loads(line) for line in f if line.strip()]
        return [(ln.get('service'), ln.get('action'), ln.get('call')) for ln in lines]

    def test_clear_prp_and_telnet_password(self):
        self.assertEqual(self.show()[0]['MD2XYZ'], dict(prp=True, tn_hash=True, tn_access='password', blocked=False))
        # no terminal and no --yes: nothing changes
        self._refused(self.main('--set-password', 'MD2XYZ', '--for', 'prp', '--clear'), 'needs --yes')
        self.assertTrue(self.show()[0]['MD2XYZ']['prp'])
        self._ok(self.main('--set-password', 'MD2XYZ-3', '--for', 'prp', '--clear', '--yes'))   # base call
        self._ok(self.main('--set-password', 'MD2XYZ', '--for', 'telnet', '--clear', '--yes'))
        self.assertEqual(self.show()[0]['MD2XYZ'], dict(prp=False, tn_hash=False, tn_access='off', blocked=False))
        # nothing left to remove
        self._refused(self.main('--set-password', 'MD2XYZ', '--for', 'prp', '--clear', '--yes'), 'no PRP password')
        self._refused(self.main('--set-password', 'MD2XYZ', '--for', 'telnet', '--clear', '--yes'),
                      'no Telnet password')
        self.assertIn(('rights', 'prp_pw_removed', 'MD2XYZ'), self.audit())
        self.assertIn(('rights', 'tn_pw_removed', 'MD2XYZ'), self.audit())

    def test_telnet_mode(self):
        self._ok(self.main('--telnet-mode', 'MD2XYZ', 'off'))
        self.assertEqual(self.show()[0]['MD2XYZ']['tn_access'], 'off')
        res = self.main('--telnet-mode', 'MD2XYZ', 'call', '--dry-run')
        self._ok(res)
        self.assertIn('dry run', res.stdout)
        self.assertEqual(self.show()[0]['MD2XYZ']['tn_access'], 'off')      # dry run wrote nothing
        # SECURITY>RECHTE-12: an opening needs --yes (or a 'y' at a terminal): without, rc 2, nothing, no audit
        self._refused(self.main('--telnet-mode', 'MD2XYZ', 'call'), 'needs --yes')
        self._refused(self.main('--telnet-mode', 'MD2XYZ', 'password'), 'needs --yes')     # from off
        self.assertEqual(self.show()[0]['MD2XYZ']['tn_access'], 'off')
        self.assertEqual(len([a for a in self.audit() if a[1] == 'tn_mode_set']), 1)
        res = self.main('--telnet-mode', 'MD2XYZ', 'call', '--yes')
        self._ok(res)
        self.assertIn('needs no password', res.stdout)
        self.assertEqual(self.show()[0]['MD2XYZ']['tn_access'], 'call')
        self._ok(self.main('--telnet-mode', 'MD2XYZ', 'password'))   # call -> password narrows: no question
        self._refused(self.main('--telnet-mode', 'MD2XYZ', 'open'), 'unknown Telnet mode')
        self._refused(self.main('--telnet-mode', 'MD3NEW', 'password'), 'no Telnet password')
        modes = [a for a in self.audit() if a[1] == 'tn_mode_set']
        self.assertEqual(len(modes), 3)

    def test_block(self):
        self._ok(self.main('--block', 'MD2XYZ', 'on', '--dry-run'))
        self.assertFalse(self.show()[0]['MD2XYZ']['blocked'])
        self._ok(self.main('--block', 'MD2XYZ', 'on'))
        users = self.show()[0]
        self.assertTrue(users['MD2XYZ']['blocked'])
        self.assertTrue(users['MD2XYZ']['prp'])                            # blocking keeps the passwords
        # an SSID unblocked on its own stays blocked through its base call: the console says so
        res = self.main('--block', 'MD2XYZ-5', 'off')
        self._ok(res)
        self.assertIn('stays blocked by its base call', res.stdout)
        # never an own call (also not one of its SSIDs)
        self._refused(self.main('--block', 'MD1ABC-7', 'on'), 'own call')
        self.assertFalse(self.show()[0]['MD1ABC']['blocked'])
        self._refused(self.main('--block', 'MD2XYZ', 'off'), 'needs --yes')        # an opening
        self.assertTrue(self.show()[0]['MD2XYZ']['blocked'])
        self._ok(self.main('--block', 'MD2XYZ', 'off', '--yes'))
        self.assertFalse(self.show()[0]['MD2XYZ']['blocked'])
        self._refused(self.main('--block', 'MD2XYZ', 'maybe'), '--block CALL on|off')
        self._refused(self.main('--block', 'NOT/A/CALL', 'on'), 'invalid call')
        self.assertEqual([a for a in self.audit() if a[1] == 'call_block_set'],
                         [('rights', 'call_block_set', 'MD2XYZ')] * 2)

    def test_remote_lock(self):
        lock_file = os.path.join(self.dir, 'data', 'security', 'remote_lock.json')
        self._ok(self.main('--remote-lock', 'on', '--dry-run'))
        self.assertFalse(os.path.exists(lock_file))
        self.assertFalse(self.show()[1])
        self._ok(self.main('--remote-lock', 'on'))
        self.assertTrue(self.show()[1])
        with open(lock_file, encoding='utf-8') as f:
            self.assertEqual(json.load(f)['by'], 'console')
        res = self.main('--remote-lock', 'on')
        self._ok(res)
        self.assertIn('already', res.stdout)
        self._refused(self.main('--remote-lock', 'off'), 'needs --yes')            # an opening
        self.assertTrue(self.show()[1])
        self._ok(self.main('--remote-lock', 'off', '--dry-run'))                    # a dry run never asks
        self.assertTrue(self.show()[1])
        self._ok(self.main('--remote-lock', 'off', '--yes'))
        self.assertFalse(self.show()[1])
        actions = [a[1] for a in self.audit() if a[0] == 'security']
        self.assertEqual(actions, ['remote_lock_on', 'remote_lock_off'])

    def test_option_rules(self):
        self._refused(self.main('--block', 'MD2XYZ', 'on', '--remote-lock', 'on'), 'only one console tool')
        self._refused(self.main('--set-password', 'MD2XYZ', '--for', 'prp', '--clear', '--dry-run'),
                      'has no trial run')
        self._refused(self.main('--set-password', 'MD2XYZ', '--for', 'prp', '--clear', '--role', 'admin', '--yes'),
                      '--clear only goes with')
        self.assertTrue(self.show()[0]['MD2XYZ']['prp'])


class ConfirmTest(unittest.TestCase):
    """ the question before an opening: --yes, a 'y' at a terminal; never without a terminal """

    def test_confirm(self):
        import io
        from core.console_rights import confirm

        class _Tty(io.StringIO):
            def isatty(self):
                return True
        out = []
        self.assertTrue(confirm('q?', yes=True, out=out.append, stdin=io.StringIO()))
        self.assertFalse(confirm('q?', out=out.append, stdin=io.StringIO(), ask=lambda q: 'y'))     # no terminal
        self.assertIn('needs --yes', out[-1])
        self.assertTrue(confirm('q?', out=out.append, stdin=_Tty(), ask=lambda q: 'j'))
        self.assertFalse(confirm('q?', out=out.append, stdin=_Tty(), ask=lambda q: ''))
        self.assertFalse(confirm('q?', out=out.append, stdin=_Tty(), ask=lambda q: (_ for _ in ()).throw(EOFError)))


class LocalOnlyTest(unittest.TestCase):
    """ like console_access: the module is imported by PoPT.py alone (never by a connection path) """

    def test_only_popt_imports_it(self):
        users = []
        for root, _dirs, files in os.walk(REPO):
            if os.sep + 'tests' in root or os.sep + '.' in root:
                continue
            for name in files:
                if name.endswith('.py'):
                    path = os.path.join(root, name)
                    with open(path, encoding='utf-8', errors='replace') as f:
                        if re.search(r'console_rights', f.read()):
                            users.append(os.path.relpath(path, REPO))
        self.assertEqual(users, ['PoPT.py'])


if __name__ == '__main__':
    unittest.main()
