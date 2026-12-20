"""
Headless S0, review R17 (DEV-Koordination): console tools refuse to run next to a
running PoPT (S2), report failed saves with exit code 2 (S3), write exports with
mode 0600 through a random temp file (S1). N49: a second PoPT start on the same
data directory stops with exit code 2 and a clear message.

End-to-end runs are fresh interpreters in their own temporary working directory,
tkinter blocked. Example values only: MD<n>xxx, RFC 5737 addresses, ports from 10093.
"""
import os
import stat
import subprocess
import sys
import tempfile
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO not in sys.path:
    sys.path.insert(0, REPO)

BLOCKER = r'''
import sys
class _Block:
    def find_spec(self, name, path=None, target=None):
        if name.split('.')[0] in ('tkinter', '_tkinter', 'matplotlib', 'tkintermapview'):
            raise ImportError('blocked for test: ' + name)
        return None
sys.meta_path.insert(0, _Block())
'''

MAIN = BLOCKER + r'''
import PoPT
sys.exit(PoPT.main(sys.argv[1:]))
'''

HOLD_LOCK = BLOCKER + r'''
import sys, time
from cfg.cfg_fnc import init_dir_struct
init_dir_struct()
from core.instance_lock import InstanceLock
lock = InstanceLock()
assert lock.acquire()
print('READY', flush=True)
sys.stdin.readline()        # hold until the test closes stdin
lock.release()
'''

POSIX = os.name == 'posix'
IS_ROOT = POSIX and hasattr(os, 'geteuid') and os.geteuid() == 0


def _env():
    env = dict(os.environ, PYTHONPATH=REPO, PYTHONDONTWRITEBYTECODE='1', POPT_LOG_LEVEL='CRITICAL')
    env.pop('DISPLAY', None)
    env.pop('POPT_NOGUI', None)
    return env


def _run(code, cwd, args=(), stdin_text='', timeout=120):
    return subprocess.run([sys.executable, '-c', code] + list(args), cwd=cwd, env=_env(),
                          capture_output=True, text=True, timeout=timeout, input=stdin_text)


class _Base(unittest.TestCase):

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = self._tmp.name

    def tearDown(self):
        data = os.path.join(self.dir, 'data')
        if os.path.isdir(data):
            os.chmod(data, 0o755)
        self._tmp.cleanup()

    def _ok(self, res):
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertNotIn('Traceback', res.stdout + res.stderr)

    def _setup(self):
        self._ok(_run(MAIN, self.dir, ['--nogui', '--setup', '--call', 'MD1ABC', '--lang', 'EN',
                                       '--add-port', 'AXIP,0.0.0.0,10093']))


@unittest.skipUnless(POSIX, 'flock test on POSIX')
class TestInstanceLock(_Base):

    def test_lock_unit(self):
        from core.instance_lock import InstanceLock
        path = os.path.join(self.dir, 'popt.lock')
        a, b = InstanceLock(path), InstanceLock(path)
        self.assertTrue(a.acquire())
        self.assertTrue(a.acquire())            # again: still held, no error
        self.assertFalse(b.acquire())           # second holder (own open file) refused
        self.assertEqual(b.holder_pid(), str(os.getpid()))
        a.release()
        self.assertTrue(b.acquire())
        b.release()
        self.assertFalse(b.held)

    def test_tool_refused_while_popt_runs(self):
        self._setup()
        holder = subprocess.Popen([sys.executable, '-c', HOLD_LOCK], cwd=self.dir, env=_env(),
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        try:
            self.assertEqual(holder.stdout.readline().strip(), 'READY')
            res = _run(MAIN, self.dir, ['--nogui', '--add-port', 'KISSTCP,192.0.2.20,10094'])
            self.assertEqual(res.returncode, 2, res.stdout + res.stderr)
            self.assertIn('PoPT is running', res.stdout)
            self.assertIn(f'PID {holder.pid}', res.stdout)
            res = _run(MAIN, self.dir, ['--nogui', '--set-password', 'MD2XYZ', '--password-stdin'],
                       stdin_text='lang-genug-123\n')
            self.assertEqual(res.returncode, 2, res.stdout + res.stderr)
        finally:
            holder.stdin.close()
            holder.wait(30)
            holder.stdout.close()
            holder.stderr.close()
        # holder gone -> the tool works
        self._ok(_run(MAIN, self.dir, ['--nogui', '--add-port', 'KISSTCP,192.0.2.20,10094']))


@unittest.skipUnless(POSIX, 'flock test on POSIX')
class TestSecondStart(_Base):
    """ N49: a second PoPT start on the same data directory stops with a clear message """

    def _hold(self):
        holder = subprocess.Popen([sys.executable, '-c', HOLD_LOCK], cwd=self.dir, env=_env(),
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.assertEqual(holder.stdout.readline().strip(), 'READY')
        return holder

    @staticmethod
    def _free(holder):
        holder.stdin.close()
        holder.wait(30)
        holder.stdout.close()
        holder.stderr.close()

    def test_second_start_refused(self):
        self._setup()
        holder = self._hold()
        try:
            res = _run(MAIN, self.dir, ['--nogui'])
            self.assertEqual(res.returncode, 2, res.stdout + res.stderr)
            self.assertIn('PoPT is running on this data directory', res.stdout)
            self.assertIn(f'PID {holder.pid}', res.stdout)
            self.assertIn('second start stops', res.stdout)
            self.assertNotIn('Traceback', res.stdout + res.stderr)
            # also before the console setup: nothing is asked, nothing written
            res = _run(MAIN, self.dir, ['--nogui', '--setup', '--call', 'MD3ABC', '--lang', 'EN'])
            self.assertEqual(res.returncode, 2, res.stdout + res.stderr)
        finally:
            self._free(holder)

    def test_wait_for_restart(self):
        from core.instance_lock import InstanceLock
        import threading
        import time
        path = os.path.join(self.dir, 'popt.lock')
        old, new = InstanceLock(path), InstanceLock(path)
        self.assertTrue(old.acquire())
        t0 = time.monotonic()
        self.assertFalse(new.acquire(wait=0.3, poll=0.05))
        self.assertGreaterEqual(time.monotonic() - t0, 0.3)
        timer = threading.Timer(0.3, old.release)
        timer.start()
        try:
            self.assertTrue(new.acquire(wait=5.0, poll=0.05))     # old process ends during the wait
        finally:
            timer.join()
            new.release()

    def test_gui_start_shows_message_box(self):
        import PoPT
        from unittest import mock
        with mock.patch.object(PoPT, '_show_gui_error') as box, mock.patch('builtins.print'):
            PoPT._refuse_second_start('4711', gui=True)
            PoPT._refuse_second_start('4711', gui=False)
            PoPT._refuse_second_start('4711', tool=True, gui=True)
        box.assert_called_once()
        self.assertIn('PID 4711', box.call_args[0][0])


@unittest.skipUnless(POSIX and not IS_ROOT, 'read-only directory test needs POSIX and no root')
class TestSaveFailure(_Base):

    def test_read_only_data(self):
        self._setup()
        export = os.path.join(self.dir, 'export.json')
        self._ok(_run(MAIN, self.dir, ['--nogui', '--export-cfg', export, '--sections', 'ports']))
        os.chmod(os.path.join(self.dir, 'data'), 0o555)
        for args, stdin_text in (
                (['--nogui', '--set-password', 'MD2XYZ', '--for', 'telnet', '--password-stdin'], 'telnet-pw-123\n'),
                (['--nogui', '--set-password', 'MD2XYZ', '--password-stdin'], 'lang-genug-123\n'),
                (['--nogui', '--add-port', 'KISSTCP,192.0.2.20,10094'], ''),
                (['--nogui', '--import-cfg', export, '--replace'], ''),
        ):
            res = _run(MAIN, self.dir, args, stdin_text=stdin_text)
            self.assertEqual(res.returncode, 2, f'{args}: {res.stdout}{res.stderr}')
            self.assertNotIn('Traceback', res.stdout + res.stderr)
            self.assertIn('not writable', res.stdout)


@unittest.skipUnless(POSIX, 'file mode test on POSIX')
class TestPrivateExport(_Base):

    def test_mode_0600_no_tmp_left(self):
        self._setup()
        for extra in ([], ['--with-secrets']):
            export = os.path.join(self.dir, 'out', 'export{}.json'.format(len(extra)))
            self._ok(_run(MAIN, self.dir, ['--nogui', '--export-cfg', export] + extra))
            self.assertEqual(stat.S_IMODE(os.stat(export).st_mode), 0o600)
        self.assertEqual([f for f in os.listdir(os.path.join(self.dir, 'out')) if f.endswith('.tmp')], [])

    def test_write_private_replaces(self):
        from core.console_files import write_private
        path = os.path.join(self.dir, 'x.json')
        with open(path, 'w') as f:
            f.write('old')
        os.chmod(path, 0o644)
        write_private(path, 'new')
        with open(path) as f:
            self.assertEqual(f.read(), 'new')
        self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)


class TestFileWatch(unittest.TestCase):

    def test_detects_unwritten(self):
        from core.console_files import FileWatch, check_writable
        with tempfile.TemporaryDirectory() as d:
            a, b, c = (os.path.join(d, n) for n in 'abc')
            for p in (a, b):
                with open(p, 'w') as f:
                    f.write('1')
            watch = FileWatch([a, b, c])
            tmp = a + '.new'
            with open(tmp, 'w') as f:
                f.write('2')
            os.replace(tmp, a)                  # atomic rewrite: new inode
            self.assertEqual(watch.not_written(), [b, c])
            self.assertEqual(check_writable(d), '')


if __name__ == '__main__':
    unittest.main()
