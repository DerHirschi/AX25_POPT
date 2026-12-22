"""
A5 (gap audit Testwache part 3/5): headless, the System-Web access could not be set - '--for sys' always
failed (N50 not there) but stood in --help, and roles per call were not settable. Now
'--set-password CALL --for sysweb [--role admin|operator|viewer]' goes the way of the user DB window
(rights_manager.set_gui_access: hash, audit 'web_sys'). Example values only (MD<n>xxx).
"""
import io
import json
import os
import tempfile
import unittest
from unittest import mock

import cli  # noqa: F401  (import order)
import core.console_access as ca
from tests.test_core_console_access import BLOCKER, MAIN, _run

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

    def test_roles_match_rights_manager(self):
        from UserDB.rights_manager import GUI_ROLES
        self.assertEqual(ca.SYSWEB_ROLES, GUI_ROLES)
        from PoPT import parse_args
        for role in GUI_ROLES:
            self.assertEqual(parse_args(['--set-password', 'MD2XYZ', '--for', 'sysweb', '--role', role]).pw_role,
                             role)

    def test_goes_through_set_gui_access(self):
        with mock.patch('UserDB.rights_manager.set_gui_access', return_value='') as setter:
            self.assertEqual(ca.set_password('MD2XYZ-3', 'sysweb', 'langes-web-pw', user_db=self.db, role='operator'), '')
        setter.assert_called_once_with('MD2XYZ', 'operator', 'langes-web-pw', user_db=self.db)

    def test_role_kept_or_needed(self):
        with mock.patch('UserDB.rights_manager.get_gui_access', return_value={'role': 'viewer'}), \
                mock.patch('UserDB.rights_manager.set_gui_access', return_value='') as setter:
            self.assertEqual(ca.set_password('MD2XYZ', 'sysweb', 'langes-web-pw', user_db=self.db), '')
        self.assertEqual(setter.call_args[0][1], 'viewer')
        with mock.patch('UserDB.rights_manager.get_gui_access', return_value=None), \
                mock.patch('UserDB.rights_manager.set_gui_access') as setter:
            self.assertIn('give --role', ca.set_password('MD2XYZ', 'sysweb', 'langes-web-pw', user_db=self.db))
        setter.assert_not_called()

    def test_error_keys_as_text(self):
        with mock.patch('UserDB.rights_manager.set_gui_access', return_value='gui_pw_short'):
            self.assertIn('at least 10', ca.set_password('MD2XYZ', 'sysweb', 'kurz', user_db=self.db, role='admin'))

    def test_role_only_with_sysweb(self):
        out = []
        self.assertEqual(ca.run_set_password('MD2XYZ', 'prp', role='admin', out=out.append), ca.EXIT_ERROR)
        self.assertIn('--role only goes with --for sysweb', out[0])

    def test_help_without_sys(self):
        from PoPT import parse_args
        out = io.StringIO()
        with mock.patch('sys.stdout', out), self.assertRaises(SystemExit):
            parse_args(['--help'])
        text = out.getvalue()
        self.assertIn('sysweb', text)
        self.assertNotIn("'sys'", text)
        self.assertNotIn('{prp,sys,telnet}', text)


class TestEndToEnd(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = self._tmp.name

    def test_set_role_and_password_headless(self):
        res = _run(MAIN, self.dir, ['--nogui', '--set-password', 'MD2XYZ', '--for', 'sysweb', '--role', 'operator',
                                    '--password-stdin'], stdin_text='ein-langes-web-pw\n')
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertNotIn('ein-langes-web-pw', res.stdout + res.stderr)
        show = _run(SHOW, self.dir)
        line = [ln for ln in show.stdout.splitlines() if ln.startswith('GUI ')][0]
        self.assertEqual(json.loads(line[4:]), {'role': 'operator', 'hash': True})
        # counter-check: without a role on a call that has none -> refused, nothing stored
        res = _run(MAIN, self.dir, ['--nogui', '--set-password', 'MD3NEU', '--for', 'sysweb', '--password-stdin'],
                   stdin_text='ein-langes-web-pw\n')
        self.assertEqual(res.returncode, 2, res.stdout + res.stderr)
        self.assertIn('give --role', res.stdout)
        self.assertTrue(os.path.isdir(os.path.join(self.dir, 'data')))


if __name__ == '__main__':
    unittest.main()
