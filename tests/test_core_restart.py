"""Core restart (bug hunt 'Windows paths', KOORDINATION 22.12.): PoPTCore.request_restart() ends PoPT the normal
way (data saved), PoPT.py starts it again - as a systemd service the service manager does. Before, PRP admin
called os.execl() itself: nothing saved, the exe got its own path as an extra argument (argparse rc 2) and on
Windows a path with spaces was split."""
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest import mock

import PoPT
from core import restart
from core.headless import ShutdownRequest
from core.popt_core import PoPTCore


class TestArgv(unittest.TestCase):
    def test_frozen_exe_is_not_given_twice(self):
        exe = 'C:\\Users\\Jörg Müller\\PoPT\\PoPT.exe'
        argv = restart.restart_argv(frozen=True, executable=exe, argv=[exe, '--nogui'])
        self.assertEqual(argv, [exe, '--nogui'])
        # the options parse again (before: PoPT.exe PoPT.exe --nogui -> argparse error rc 2)
        PoPT.parse_args(argv[1:])

    def test_script_gets_an_absolute_path(self):
        argv = restart.restart_argv(frozen=False, executable='/usr/bin/python3', argv=['PoPT.py', '--nogui'])
        self.assertEqual(argv, ['/usr/bin/python3', os.path.abspath('PoPT.py'), '--nogui'])
        PoPT.parse_args(argv[2:])

    def test_only_run_options_come_back(self):
        """ bug hunt 22.12.: the new start got the whole old command line - '--setup --call ...' ran the console
        setup again (overwrote station data changed since, or waited at the terminal: PoPT never came back) """
        old = ['PoPT.py', '--nogui', '--setup', '--call', 'MD1ABC', '--name', 'X', '--lang', 'DE', '--qth=Y',
               '--start', '--heart', '5', '--cli', 'TNN']
        argv = restart.restart_argv(frozen=False, executable='/usr/bin/python3', argv=old)
        self.assertEqual(argv[2:], ['--nogui', '--start-blocked', '--heartbeat', '5'])
        self.assertEqual(restart.run_options(['--heartbeat=0', '--nogui=1', '--', '-x', 'MD1ABC']),
                         ['--heartbeat=0'])
        # what comes back parses to the same run settings, and no setup
        args = PoPT.parse_args(argv[2:])
        self.assertEqual((args.nogui, args.start_blocked, args.heartbeat, args.setup, args.call),
                         (True, True, 5, False, None))
        for opt in restart.RESTART_KEEP:                      # still options of PoPT.py
            PoPT.parse_args([opt] + ['1'] * restart.RESTART_KEEP[opt])

    def test_service(self):
        self.assertTrue(restart.under_service({'INVOCATION_ID': 'abc'}))
        self.assertFalse(restart.under_service({}))
        self.assertFalse(restart.under_service({'INVOCATION_ID': ''}))


class TestRelaunch(unittest.TestCase):
    def test_windows_uses_popen_with_a_list(self):
        calls = []
        argv = ['C:\\Program Files\\Python38\\python.exe', 'C:\\Users\\Jörg Müller\\PoPT\\PoPT.py', '--nogui']
        execv = mock.Mock(side_effect=AssertionError('no exec on Windows'))
        self.assertTrue(restart.relaunch(argv, os_name='nt', execv=execv,
                                         popen=lambda a, **kw: calls.append((a, kw))))
        self.assertEqual(calls[0][0], argv)         # a list: subprocess quotes the paths with spaces
        # what Windows gets as command line keeps every path in one piece
        self.assertEqual(subprocess.list2cmdline(argv),
                         '"C:\\Program Files\\Python38\\python.exe" "C:\\Users\\Jörg Müller\\PoPT\\PoPT.py" --nogui')

    def test_posix_uses_execv(self):
        execv = mock.Mock()
        restart.relaunch(['/usr/bin/python3', '/opt/po pt/PoPT.py'], os_name='posix', execv=execv)
        execv.assert_called_once_with('/usr/bin/python3', ['/usr/bin/python3', '/opt/po pt/PoPT.py'])

    @unittest.skipIf(os.name != 'posix', 'POSIX execv')
    def test_real_execv_in_a_child(self):
        # end to end in a child process: restart_if_requested replaces the process with the new command line
        with tempfile.TemporaryDirectory(prefix='po pt ä ') as tmp:
            mark = os.path.join(tmp, 'mark')
            new = f"open({mark!r}, 'w', encoding='utf-8').write('new')"
            code = ("import sys; sys.argv=['PoPT.py']; import PoPT; "
                    f"rc = PoPT.restart_if_requested(4, service=False, argv=[sys.executable, '-c', {new!r}]); "
                    "print('NOT REPLACED', rc)")
            res = subprocess.run([sys.executable, '-c', code], cwd=os.getcwd(), capture_output=True, timeout=60)
            info = (res.stdout + res.stderr).decode('utf-8', 'replace')[-1500:]
            self.assertNotIn('NOT REPLACED', info)
            self.assertTrue(os.path.exists(mark), info)
            with open(mark, encoding='utf-8') as f:
                self.assertEqual(f.read(), 'new')


class TestRestartIfRequested(unittest.TestCase):
    def test_other_codes_pass(self):
        relaunch = mock.Mock()
        for rc in (0, 1, 2, 3):
            self.assertEqual(PoPT.restart_if_requested(rc, service=False, argv=['x'], relaunch=relaunch), rc)
        relaunch.assert_not_called()

    def test_service_keeps_the_code(self):
        relaunch = mock.Mock()
        self.assertEqual(PoPT.restart_if_requested(4, service=True, argv=['x'], relaunch=relaunch), 4)
        relaunch.assert_not_called()

    def test_windows_start_ends_with_0(self):
        relaunch = mock.Mock(return_value=True)
        with mock.patch('logging.shutdown'):
            self.assertEqual(PoPT.restart_if_requested(4, service=False, argv=['a', 'b'], relaunch=relaunch), 0)
        relaunch.assert_called_once_with(['a', 'b'])

    def test_failed_start_is_said(self):
        relaunch = mock.Mock(side_effect=FileNotFoundError(2, 'gone'))
        with mock.patch('logging.shutdown'), mock.patch('sys.stderr') as err, \
                self.assertLogs(PoPT.logger, 'CRITICAL'):
            self.assertEqual(PoPT.restart_if_requested(4, service=False, argv=['a'], relaunch=relaunch), 4)
        self.assertTrue(err.write.called)

    def test_exit_guard_runs_it_also_with_a_hanging_thread(self):
        stop = threading.Event()
        th = threading.Thread(target=stop.wait, name='hang', daemon=False)
        th.start()
        self.addCleanup(lambda: (stop.set(), th.join(5)))
        only = [threading.current_thread(), th]
        seen, exits = [], []
        with mock.patch('threading.enumerate', lambda: list(only)), mock.patch('logging.shutdown'), \
                mock.patch.object(PoPT.os, '_exit', exits.append), self.assertLogs(PoPT.logger, 'ERROR'):
            PoPT.exit_guard(4, grace=0.1, final=lambda rc: seen.append(rc) or 0)
        self.assertEqual((seen, exits), ([4], [0]))

    def test_main_guarded_passes_it(self):
        import inspect
        self.assertIn('exit_guard(rc, final=restart_if_requested)', inspect.getsource(PoPT.main_guarded))
        self.assertIn('4  restart requested', PoPT.EXIT_CODES_HELP)


class TestEntryPoints(unittest.TestCase):
    ROOT = os.path.dirname(os.path.abspath(PoPT.__file__))      # PoPT.py lies in the root

    def test_popt_core_entry_uses_main_guarded(self):
        # PoPT_core.py (popt.service, PoPT-Core.exe) called main() directly: no restart, no exit guard
        with open(os.path.join(self.ROOT, 'PoPT_core.py'), encoding='utf-8') as f:
            src = f.read()
        self.assertIn('sys.exit(main_guarded(nogui=True))', src)

    def test_main_guarded_passes_nogui(self):
        with mock.patch.object(PoPT, 'main', return_value=0) as main, \
                mock.patch.object(PoPT, 'exit_guard', side_effect=lambda rc, **_kw: rc):
            self.assertEqual(PoPT.main_guarded(nogui=True), 0)
        main.assert_called_once_with(None, nogui=True)

    def test_service_unit(self):
        with open(os.path.join(self.ROOT, 'doc', 'Scripts', 'popt.service'), encoding='utf-8') as f:
            text = f.read()
        unit, service = text.split('[Service]')[0], text.split('[Service]')[1].split('[Install]')[0]
        self.assertIn('\nRestartForceExitStatus=4\n', service)
        self.assertIn('\nRestart=on-failure\n', service)
        self.assertIn('\nStartLimitIntervalSec=300\n', unit.split('[Unit]')[1])     # [Unit] keys, not [Service]
        self.assertIn('PoPT_core.py', service)


def _core():
    core = PoPTCore.__new__(PoPTCore)
    core._closing, core.restart_by, core._stop_request = False, '', None
    return core


class TestRequestRestart(unittest.TestCase):
    def test_can_restart(self):
        core = _core()
        self.assertFalse(core.can_restart)                  # no stop request attached
        stop = ShutdownRequest(exit_fnc=lambda _c: None, tag='Test')
        core.attach_stop_request(stop)
        self.assertTrue(core.can_restart)
        with self.assertLogs('PoPT', 'INFO'):
            stop.request('SIGTERM')
        self.assertFalse(core.can_restart)                  # PoPT already ends
        core2 = _core()
        core2.attach_stop_request(ShutdownRequest(exit_fnc=lambda _c: None, tag='Test'))
        core2._closing = True
        self.assertFalse(core2.can_restart)

    def test_without_stop_request_refused(self):
        core = _core()
        with self.assertLogs('PoPT', 'ERROR'):
            self.assertFalse(core.request_restart(by='prp'))
        self.assertEqual(core.restart_by, '')

    def test_normal_end_and_audit(self):
        core, exits = _core(), []
        stop = ShutdownRequest(exit_fnc=exits.append, tag='Test')
        core.attach_stop_request(stop)
        sec = mock.Mock()
        with mock.patch('core.security.get_security', return_value=sec), self.assertLogs('PoPT', 'WARNING'):
            self.assertTrue(core.request_restart(by='prp', call='MD1ABC'))
        self.assertTrue(stop.is_set())
        self.assertEqual(stop.reason, 'restart by prp')
        self.assertEqual(core.restart_by, 'prp')
        sec.audit.assert_called_once_with('core', 'restart', call='MD1ABC', by='prp')
        # a second request is ignored: ShutdownRequest would end the process at once
        with self.assertLogs('PoPT', 'WARNING'):
            self.assertFalse(core.request_restart(by='gui'))
        self.assertEqual((exits, core.restart_by), ([], 'prp'))

    def test_not_after_a_stop_signal(self):
        core, exits = _core(), []
        stop = ShutdownRequest(exit_fnc=exits.append, tag='Test')
        core.attach_stop_request(stop)
        with self.assertLogs('PoPT', 'INFO'):
            stop.request('SIGTERM')
        with self.assertLogs('PoPT', 'WARNING'):
            self.assertFalse(core.request_restart(by='prp'))
        self.assertEqual((exits, core.restart_by), ([], ''))

    def test_audit_error_does_not_stop_it(self):
        core = _core()
        core.attach_stop_request(ShutdownRequest(exit_fnc=lambda _c: None, tag='Test'))
        with mock.patch('core.security.get_security', side_effect=RuntimeError('x')), \
                self.assertLogs('PoPT', 'ERROR'):
            self.assertTrue(core.request_restart(by='prp'))

    def test_run_locked_ends_with_restart_code(self):
        import inspect
        src = inspect.getsource(PoPT._run_locked)
        self.assertIn('popt_core.attach_stop_request(shutdown)', src)
        self.assertIn('return RESTART_RC', src)
        self.assertEqual(restart.RESTART_RC, 4)


if __name__ == '__main__':
    unittest.main()
