"""
PRIO 194 (R82): two PoPT installs in two folders on one machine. update_popt.sh must only see a PoPT of its
own folder as running: a PoPT in folder B must not block the update of folder A, and one in A must block A.
Checked with popt_running_here() taken from the script: the own lock data/popt.lock, a PoPT process started
from the folder (working folder or path on its command line). Linux only (flock, /proc).
"""
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
UPDATE = os.path.join(os.path.dirname(HERE), 'doc', 'Scripts', 'update_popt.sh')


def _function():
    text = open(UPDATE, encoding='utf-8').read()
    m = re.search(r'^popt_running_here\(\) \{.*?^\}', text, re.S | re.M)
    assert m, 'popt_running_here() missing in update_popt.sh'
    return m.group(0)


@unittest.skipUnless(sys.platform.startswith('linux') and shutil.which('flock'), 'needs Linux and flock')
class TestTwoInstalls(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='popt_r82_')
        self.a = os.path.realpath(os.path.join(self.tmp, 'popt_a'))
        self.b = os.path.realpath(os.path.join(self.tmp, 'popt_b'))
        for d in (self.a, self.b):
            os.makedirs(os.path.join(d, 'data'))
        self.procs = []

    def tearDown(self):
        for p in self.procs:
            p.kill()
            p.wait(timeout=10)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _running(self, folder, env=None):
        script = _function() + '\npopt_running_here "$1"\n'
        res = subprocess.run([shutil.which('bash'), '-c', script, 'x', folder], stdin=subprocess.DEVNULL, env=env,
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=30)
        return res.returncode == 0

    def _start(self, argv, cwd):
        p = subprocess.Popen(argv, cwd=cwd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE)
        self.procs.append(p)
        self.assertEqual(p.stdout.readline().strip(), b'ready')
        return p

    def _hold_lock(self, folder):
        code = ('import fcntl,os,sys,time\n'
                'fd=os.open("data/popt.lock",os.O_RDWR|os.O_CREAT,0o644)\n'
                'fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)\n'
                'print("ready",flush=True)\n'
                'time.sleep(60)\n')
        self._start([sys.executable, '-I', '-c', code], folder)

    def _fake_popt(self, folder, cwd):
        path = os.path.join(folder, 'PoPT.py')
        with open(path, 'w', encoding='utf-8') as f:
            f.write('import time\nprint("ready", flush=True)\ntime.sleep(60)\n')
        self._start([sys.executable, '-I', path], cwd)

    def test_nothing_runs(self):
        self.assertFalse(self._running(self.a))
        self.assertFalse(self._running(self.b))

    def test_lock_of_the_other_folder_does_not_block(self):
        self._hold_lock(self.b)
        self.assertFalse(self._running(self.a))
        self.assertTrue(self._running(self.b))

    def _env_without_flock(self):
        # PATH with only the tools the function needs, no flock (minimal systems, SECURITY>PLAN-HEADLESS-30)
        bin_dir = os.path.join(self.tmp, 'bin')
        os.makedirs(bin_dir)
        for tool in ('pgrep', 'readlink', 'tr'):
            os.symlink(shutil.which(tool), os.path.join(bin_dir, tool))
        os.symlink(sys.executable, os.path.join(bin_dir, 'python3'))
        env = dict(os.environ, PATH=bin_dir)
        check = subprocess.run([shutil.which('bash'), '-c', 'command -v flock'], env=env, stdout=subprocess.PIPE)
        self.assertNotEqual(check.returncode, 0)
        return env

    def test_lock_without_flock_tool(self):
        env = self._env_without_flock()
        self._hold_lock(self.b)
        self.assertTrue(self._running(self.b, env))
        self.assertFalse(self._running(self.a, env))

    def test_unreadable_lock_counts_as_running(self):
        lock = os.path.join(self.a, 'data', 'popt.lock')
        open(lock, 'w').close()
        os.chmod(lock, 0)
        if os.access(lock, os.R_OK):
            self.skipTest('runs as root')
        self.assertTrue(self._running(self.a))
        self.assertTrue(self._running(self.a, self._env_without_flock()))

    def test_stale_lock_file_without_holder(self):
        open(os.path.join(self.a, 'data', 'popt.lock'), 'w').close()
        self.assertFalse(self._running(self.a))

    def test_process_by_working_folder(self):
        self._fake_popt(self.b, cwd=self.b)
        self.assertFalse(self._running(self.a))
        self.assertTrue(self._running(self.b))

    def test_process_by_path_service_style(self):
        # as popt.service: working folder elsewhere (/opt/popt/run), code path names the install
        run = os.path.join(self.tmp, 'run')
        os.makedirs(run)
        self._fake_popt(self.a, cwd=run)
        self.assertTrue(self._running(self.a))
        self.assertFalse(self._running(self.b))

    def test_old_global_check_gone(self):
        text = open(UPDATE, encoding='utf-8').read()
        self.assertIn('if popt_running_here "$(pwd -P)" "$unit"; then', text)
        main = text[text.index('main() {'):]
        self.assertNotIn("|| systemctl is-active --quiet popt.service", main)


if __name__ == '__main__':
    unittest.main()
