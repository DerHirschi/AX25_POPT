"""
O17: PRP-Admin Reboot/Shutdown/Restart - erst prüfen, dann antworten; Fehler melden und loggen.
- Reboot/Shutdown prüfen vorab im eigenen Thread (sudo -n -l), Antwort "ok" nur wenn erlaubt
- abgelehnt: Fehlerantwort mit Grund, nichts geplant, ERROR im Log
- Ausführung mit 'sudo -n', Fehler (rc/stderr, OSError) werden als ERROR geloggt
- Restart: Interpreter vorab geprüft, execl-Fehler geloggt statt verschluckt
"""
import subprocess
import threading
import unittest
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: F401  # Must be imported before UserDB/cfg to avoid circular imports.
from prp.prp_admin.prpAdmin_handler import PRPAdminHandler, ADMIN_SUB_OP
from prp.prp_admin.prp_admin_modules import prpAdminMod_system
from prp.prp_admin.prp_admin_modules.prpAdminMod_system import AdminSystemModule
from tests.test_prp_phase1 import _AdminRoot, _last_response

LOGGER = prpAdminMod_system.logger


def _admin():
    root = _AdminRoot()
    root.prp_state_manager = SimpleNamespace(get_own=lambda k: True if k == 'login_ok' else None)
    root.prp_auth = SimpleNamespace(login_valid=lambda: True)     # P5/P6: asked instead of login_ok
    return PRPAdminHandler(root), root


def _join_check_threads():
    for t in threading.enumerate():
        if t.name == 'PRP-Admin-PowerCheck':
            t.join(5)


def _completed(rc, stderr=b''):
    return subprocess.CompletedProcess(args=[], returncode=rc, stdout=b'', stderr=stderr)


def _linux_user():
    """ Linux, kein root: Befehle laufen über 'sudo -n' """
    return mock.patch.multiple(prpAdminMod_system.sys, platform='linux')


class TestPowerCommand(unittest.TestCase):
    def test_linux_user_uses_sudo_non_interactive(self):
        with _linux_user(), mock.patch.object(AdminSystemModule, '_needs_sudo', staticmethod(lambda: True)):
            self.assertEqual(AdminSystemModule.power_command('reboot'), ['sudo', '-n', 'reboot'])
            self.assertEqual(AdminSystemModule.power_command('shutdown'), ['sudo', '-n', 'poweroff'])

    def test_root_without_sudo(self):
        with _linux_user(), mock.patch.object(AdminSystemModule, '_needs_sudo', staticmethod(lambda: False)):
            self.assertEqual(AdminSystemModule.power_command('reboot'), ['reboot'])

    def test_windows(self):
        with mock.patch.multiple(prpAdminMod_system.sys, platform='win32'):
            self.assertEqual(AdminSystemModule.power_command('shutdown'), ['shutdown', '/s', '/t', '1'])


class TestPowerCheck(unittest.TestCase):
    def test_sudo_missing(self):
        with mock.patch('shutil.which', return_value=None):
            self.assertEqual(AdminSystemModule.check_power_command(['sudo', '-n', 'reboot']), 'sudo not found')

    def test_password_required_is_refused(self):
        with mock.patch('shutil.which', return_value='/usr/bin/sudo'), \
                mock.patch.object(prpAdminMod_system.subprocess, 'run',
                                  return_value=_completed(1, b'sudo: a password is required\n')) as run:
            reason = AdminSystemModule.check_power_command(['sudo', '-n', 'reboot'])
        self.assertEqual(run.call_args[0][0], ['sudo', '-n', '-l', 'reboot'])
        self.assertIn('NOPASSWD', reason)
        self.assertIn('password is required', reason)

    def test_permitted(self):
        with mock.patch('shutil.which', return_value='/usr/bin/sudo'), \
                mock.patch.object(prpAdminMod_system.subprocess, 'run', return_value=_completed(0)):
            self.assertIsNone(AdminSystemModule.check_power_command(['sudo', '-n', 'poweroff']))

    def test_check_timeout(self):
        with mock.patch('shutil.which', return_value='/usr/bin/sudo'), \
                mock.patch.object(prpAdminMod_system.subprocess, 'run',
                                  side_effect=subprocess.TimeoutExpired('sudo', 10)):
            self.assertIn('timeout', AdminSystemModule.check_power_command(['sudo', '-n', 'reboot']))

    def test_without_sudo_command_must_exist(self):
        with mock.patch('shutil.which', return_value=None):
            self.assertIn('not found', AdminSystemModule.check_power_command(['reboot']))


class TestPowerRequest(unittest.TestCase):
    """ Ganzer Weg über execute_sub_op: Antwort erst nach der Prüfung """

    def _request(self, name, check_result):
        admin, root = _admin()
        calls = []
        with mock.patch.object(AdminSystemModule, 'check_power_command', classmethod(lambda c, a: check_result)), \
                mock.patch.object(AdminSystemModule, '_run_power_command',
                                  classmethod(lambda c, action: calls.append(action))):
            admin.execute_sub_op('u', ADMIN_SUB_OP[name], b'{}', request_seq=4)
            _join_check_threads()
            admin.task()
        return admin, root, calls

    def test_refused_answers_error_and_schedules_nothing(self):
        with self.assertLogs(LOGGER, level='ERROR') as log:
            admin, root, calls = self._request('REBOOT', "'reboot' not permitted without password")
        resp = _last_response(root)
        self.assertEqual(resp['json'], {'status': 'error', 'reason': "'reboot' not permitted without password"})
        self.assertEqual(resp['seq'], 4)
        self.assertEqual(calls, [])
        self.assertEqual(admin._deferred_actions, [])
        self.assertIn('reboot abgelehnt', log.output[0])

    def test_permitted_answers_ok_then_runs(self):
        for name, action in (('REBOOT', 'reboot'), ('SHUTDOWN', 'shutdown')):
            admin, root, calls = self._request(name, None)
            self.assertEqual(_last_response(root)['json'], {'status': 'ok', 'action': action})
            self.assertEqual(len(root.sent), 1, name)       # genau eine Antwort, nicht zusätzlich leer
            self.assertEqual(calls, [action])


class TestPowerExecution(unittest.TestCase):
    def test_nonzero_rc_logged_as_error(self):
        with _linux_user(), mock.patch.object(AdminSystemModule, '_needs_sudo', staticmethod(lambda: True)), \
                mock.patch.object(prpAdminMod_system.subprocess, 'run',
                                  return_value=_completed(1, b'sudo: a password is required')) as run, \
                self.assertLogs(LOGGER, level='ERROR') as log:
            AdminSystemModule._do_reboot()
        self.assertEqual(run.call_args[0][0], ['sudo', '-n', 'reboot'])
        self.assertIn('rc=1', log.output[0])
        self.assertIn('password is required', log.output[0])

    def test_oserror_logged_as_error(self):
        with mock.patch.object(prpAdminMod_system.subprocess, 'run', side_effect=OSError('no such file')), \
                self.assertLogs(LOGGER, level='ERROR') as log:
            AdminSystemModule._do_shutdown()
        self.assertIn('no such file', log.output[0])

    def test_restart_goes_through_core_after_tx(self):
        """ CORE>PRP-6/-7: after the answer went out the core restarts PoPT (saving, DISC, right argv) """
        admin, root = _admin()
        admin.execute_sub_op('u', ADMIN_SUB_OP['RESTART_POPT'], b'{}', request_seq=5)
        self.assertEqual(_last_response(root)['json'], {'status': 'ok', 'action': 'restart'})
        self.assertEqual(root.port_handler.restarts, [])             # not before the answer is out
        admin.task()
        self.assertEqual(root.port_handler.restarts, [('prp', 'MD2SAW')])

    def test_no_own_exec_left(self):
        """ the module never execs PoPT itself any more (no save, exe argv, Windows quoting) """
        import inspect
        src = inspect.getsource(prpAdminMod_system)
        for word in ('execl', 'execv', 'execve', 'os.exec'):
            self.assertNotIn(word, src)

    def test_restart_refused_without_core_way(self):
        """ fail-closed: no core.request_restart or can_restart not True -> error answer, nothing scheduled """
        for core in (None, object(), SimpleNamespace(request_restart=lambda **_kw: True, can_restart=False),
                     SimpleNamespace(request_restart=lambda **_kw: True)):
            with self.subTest(core=core):
                admin, root = _admin()
                root.port_handler = core
                with self.assertLogs(LOGGER, level='ERROR'):
                    admin.execute_sub_op('u', ADMIN_SUB_OP['RESTART_POPT'], b'{}', request_seq=5)
                resp = _last_response(root)
                self.assertEqual(resp['json']['status'], 'error')
                self.assertIn('restart not possible', resp['json']['reason'])
                self.assertEqual(admin._deferred_actions, [])

    def test_core_refusal_logged(self):
        admin, root = _admin()
        root.port_handler.result = False
        admin.execute_sub_op('u', ADMIN_SUB_OP['RESTART_POPT'], b'{}', request_seq=5)
        with self.assertLogs(LOGGER, level='ERROR') as log:
            admin.task()
        self.assertIn('not started', log.output[0])

if __name__ == '__main__':
    unittest.main()
