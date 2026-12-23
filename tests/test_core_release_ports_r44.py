"""
R44 --release-ports (KOORDINATION>CORE-50, sketch SKIZZE_R44_FREIGABE_START_BLOCKED), core part of DEV-Core:
- core/release_request: the request file is taken only if regular, own, 0600, small, newer than the start and a
  valid JSON line; a taken one is removed, a refused one stays (the tool reports 'not taken' and removes it);
  one from before the start is removed.
- PoPTCore.release_request_task: releases the ports once while the start block holds, audit + log; without the
  start block it does not look at the file.
- core_tasker: the 2 s round queues the task.
- PoPT.py: --release-ports runs the tool early, without setup and instance lock, --yes passed on; one tool per call.
Example values only.
"""
import contextlib
import io
import json
import os
import sys
import tempfile
import time
import types
import unittest
from unittest import mock

import cli  # noqa: F401  (import order: avoids circular imports)
from core import release_request as rr
from tests.log_assert import assert_no_logs


def write_request(path, by='console'):
    """ as core/console_release.write_request (DEV-Plan-Headless) writes it """
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, 'O_NOFOLLOW', 0), 0o600)
    os.write(fd, (json.dumps({'by': by, 'time': int(time.time()), 'pid': os.getpid()}) + '\n').encode())
    os.close(fd)


class _Dir(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.path = os.path.join(self._tmp.name, rr.REQUEST_NAME)
        self.start = time.time() - 5
        rr._THROTTLE.reset()


class TestRequestFile(_Dir):
    def test_written_request_is_taken_once(self):
        write_request(self.path)
        self.assertEqual(os.stat(self.path).st_mode & 0o777, 0o600)
        info = rr.take_request(self.start, path=self.path)
        self.assertEqual(info['by'], 'console')
        self.assertEqual(info['pid'], os.getpid())
        self.assertFalse(os.path.exists(self.path))
        self.assertIsNone(rr.take_request(self.start, path=self.path))

    def test_no_request(self):
        with assert_no_logs(self, 'PoPT'):
            self.assertIsNone(rr.take_request(self.start, path=self.path))

    def _refused(self, reason):
        with self.assertLogs('PoPT', 'WARNING') as cm:
            self.assertIsNone(rr.take_request(self.start, path=self.path))
        self.assertIn(reason, '\n'.join(cm.output))
        self.assertTrue(os.path.lexists(self.path))         # left for the tool: it reports 'not taken'

    def test_older_than_start_refused(self):
        write_request(self.path)
        os.utime(self.path, (self.start - 60, self.start - 60))
        self._refused('older than this start')

    @unittest.skipIf(os.name == 'nt', 'POSIX modes')
    def test_readable_by_others_refused(self):
        write_request(self.path)
        os.chmod(self.path, 0o644)
        self._refused('readable or writable by others')

    @unittest.skipIf(os.name == 'nt', 'POSIX links')
    def test_link_refused_target_kept(self):
        target = os.path.join(self._tmp.name, 'target')
        write_request(target)
        os.symlink(target, self.path)
        self._refused('not a regular file')
        self.assertTrue(os.path.exists(target))

    def test_not_json_refused(self):
        fd = os.open(self.path, os.O_WRONLY | os.O_CREAT, 0o600)
        os.write(fd, b'release now\n')
        os.close(fd)
        self._refused('no valid request')

    def test_wrong_fields_refused(self):
        fd = os.open(self.path, os.O_WRONLY | os.O_CREAT, 0o600)
        os.write(fd, json.dumps({'by': 'console', 'pid': 'x'}).encode())
        os.close(fd)
        self._refused('no valid request')

    def test_too_big_refused(self):
        fd = os.open(self.path, os.O_WRONLY | os.O_CREAT, 0o600)
        os.write(fd, b' ' * (rr.MAX_BYTES + 1))
        os.close(fd)
        self._refused('too big')

    def test_other_owner_refused(self):
        write_request(self.path)
        if os.name == 'nt':
            self.skipTest('POSIX owner')
        with mock.patch.object(rr.os, 'getuid', return_value=os.getuid() + 1):
            self._refused('owned by another user')

    def test_discard_at_start(self):
        write_request(self.path)
        with self.assertLogs('PoPT', 'WARNING'):
            self.assertTrue(rr.discard_at_start(path=self.path))
        self.assertFalse(os.path.exists(self.path))
        with assert_no_logs(self, 'PoPT'):
            self.assertFalse(rr.discard_at_start(path=self.path))

    def test_not_removable_not_taken(self):
        write_request(self.path)
        with mock.patch.object(rr.os, 'unlink', side_effect=PermissionError):
            with self.assertLogs('PoPT', 'ERROR'):
                self.assertIsNone(rr.take_request(self.start, path=self.path))


class _Sec:
    def __init__(self):
        self.audits = []

    def incoming_mode(self):
        return 'ignore'

    def audit(self, *args, **kwargs):
        self.audits.append((args, kwargs))


class TestCoreTask(_Dir):
    def _core(self, blocked):
        from core.popt_core import PoPTCore
        core = PoPTCore.__new__(PoPTCore)
        core.port_manager = mock.Mock()
        self.sec = _Sec()
        core.get_security = lambda: self.sec
        core._start_block = blocked
        core._start_wall = self.start
        return core

    def test_release_once_with_audit(self):
        core = self._core(True)
        write_request(self.path)
        with mock.patch.object(rr, 'request_path', lambda path=None: self.path):
            with self.assertLogs('PoPT', 'WARNING') as cm:
                self.assertTrue(core.release_request_task())
            self.assertFalse(core.release_request_task())
            write_request(self.path)
            self.assertFalse(core.release_request_task())     # released already: the file is not looked at
        core.port_manager.unblock_all_ports.assert_called_once_with()
        self.assertIn('saved incoming mode applies: ignore', '\n'.join(cm.output))
        self.assertEqual(len(self.sec.audits), 1)
        args, kwargs = self.sec.audits[0]
        self.assertEqual(args, ('core', 'ports_release'))
        self.assertEqual(kwargs['by'], 'console')
        self.assertEqual(kwargs['mode'], 'ignore')
        self.assertTrue(os.path.exists(self.path))             # the tool removes a request not taken

    def test_without_start_block_no_file_access(self):
        core = self._core(False)
        with mock.patch.object(rr, 'take_request') as take:
            self.assertFalse(core.release_request_task())
        take.assert_not_called()
        core.port_manager.unblock_all_ports.assert_not_called()

    def test_refused_request_keeps_block(self):
        core = self._core(True)
        write_request(self.path)
        os.utime(self.path, (self.start - 60, self.start - 60))
        with mock.patch.object(rr, 'request_path', lambda path=None: self.path):
            with self.assertLogs('PoPT', 'WARNING'):
                self.assertFalse(core.release_request_task())
        core.port_manager.unblock_all_ports.assert_not_called()
        self.assertTrue(core._start_block)
        self.assertEqual(self.sec.audits, [])
        self.assertTrue(os.path.exists(self.path))

    def test_audit_error_does_not_undo(self):
        core = self._core(True)
        self.sec.audit = mock.Mock(side_effect=RuntimeError('audit'))
        write_request(self.path)
        with mock.patch.object(rr, 'request_path', lambda path=None: self.path):
            with self.assertLogs('PoPT', 'WARNING'):
                self.assertTrue(core.release_request_task())
        core.port_manager.unblock_all_ports.assert_called_once_with()

    def test_class_default_is_not_blocked(self):
        from core.popt_core import PoPTCore
        core = PoPTCore.__new__(PoPTCore)
        self.assertFalse(core.release_request_task())


class TestTasker(unittest.TestCase):
    def test_2sec_round_queues_release_task(self):
        from core.core_tasker import PoPTCoreTasker
        t = PoPTCoreTasker.__new__(PoPTCoreTasker)
        queued = []
        t._add_task_to_q = queued.append
        t._bbs = lambda: mock.Mock()
        t._task_timer_2sec = 0
        self.assertTrue(t._2sec_task())
        self.assertIn(t._release_request_task, queued)
        handler = mock.Mock()
        t._popt_handler = handler
        t._release_request_task()
        handler.release_request_task.assert_called_once_with()



class TestDispatcher(unittest.TestCase):
    def setUp(self):
        import PoPT
        self.PoPT = PoPT

    def test_runs_tool_without_setup_and_lock(self):
        fake = types.ModuleType('core.console_release')
        fake.run_release_ports = mock.Mock(return_value=0)
        with mock.patch.dict(sys.modules, {'core.console_release': fake}), \
                mock.patch.object(self.PoPT, 'init_dir_struct', side_effect=AssertionError('setup')), \
                mock.patch.object(self.PoPT, '_log_start'):
            self.assertEqual(self.PoPT.main(['--release-ports']), 0)
        fake.run_release_ports.assert_called_once_with(yes=False)

    def test_tool_exit_code_passed_on(self):
        fake = types.ModuleType('core.console_release')
        fake.run_release_ports = mock.Mock(return_value=2)
        with mock.patch.dict(sys.modules, {'core.console_release': fake}), \
                mock.patch.object(self.PoPT, 'init_dir_struct', side_effect=AssertionError('setup')), \
                mock.patch.object(self.PoPT, '_log_start'):
            self.assertEqual(self.PoPT.main(['--release-ports', '--nogui', '--yes']), 2)
        fake.run_release_ports.assert_called_once_with(yes=True)

    def test_only_one_tool(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err), self.assertRaises(SystemExit) as cm:
            self.PoPT.parse_args(['--release-ports', '--dw-list-devices'])
        self.assertEqual(cm.exception.code, 2)
        self.assertIn('only one console tool', err.getvalue())

    def test_help_names_it(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), self.assertRaises(SystemExit):
            self.PoPT.parse_args(['--help'])
        self.assertIn('--release-ports', out.getvalue())


if __name__ == '__main__':
    unittest.main()
