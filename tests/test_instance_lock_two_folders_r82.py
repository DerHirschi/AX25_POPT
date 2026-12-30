"""
PRIO 194 (R82): two PoPT installs on one machine, each started from its own folder. The single-instance lock
(core/instance_lock.py) is data/popt.lock relative to the start folder: a core in folder B must not stop
a core in folder A, a second core in the same folder still must. Each holder runs as its own process.
"""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HOLD = ('import sys,time\n'
        'sys.path.insert(0, sys.argv[1])\n'
        'from core.instance_lock import InstanceLock\n'
        'ok = InstanceLock().acquire()\n'
        'print("got" if ok else "busy", flush=True)\n'
        'time.sleep(60 if ok else 0)\n')


class TestTwoFolders(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='popt_r82_lock_')
        self.dirs = []
        for name in ('popt_a', 'popt_b'):
            d = os.path.join(self.tmp, name)
            os.makedirs(os.path.join(d, 'data'))
            self.dirs.append(d)
        self.procs = []

    def tearDown(self):
        for p in self.procs:
            p.kill()
            p.wait(timeout=10)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _try(self, folder):
        p = subprocess.Popen([sys.executable, '-I', '-c', HOLD, ROOT], cwd=folder,
                             stdin=subprocess.DEVNULL, stdout=subprocess.PIPE)
        self.procs.append(p)
        return p.stdout.readline().strip().decode()

    def test_two_folders_both_get_their_lock(self):
        a, b = self.dirs
        self.assertEqual(self._try(a), 'got')
        self.assertEqual(self._try(b), 'got')
        self.assertTrue(os.path.isfile(os.path.join(a, 'data', 'popt.lock')))
        self.assertTrue(os.path.isfile(os.path.join(b, 'data', 'popt.lock')))

    def test_same_folder_still_refused(self):
        a, _b = self.dirs
        self.assertEqual(self._try(a), 'got')
        self.assertEqual(self._try(a), 'busy')


if __name__ == '__main__':
    unittest.main()
