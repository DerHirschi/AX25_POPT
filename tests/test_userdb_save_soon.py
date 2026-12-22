"""KOORDINATION (bug hunt 12 000 entries): single sysop changes (rights level, passwords, telnet access, level
editor) saved the whole user DB in the GUI thread, 1.1-1.8 s per click. UserDB.save_data_soon writes from a
background thread within 1 s and merges requests; the end of PoPT saves synchronously."""
import json
import os
import signal
import subprocess
import sys
import time
import unittest
from unittest import mock

from cfg_tmpdir import TmpDataDirMixin
import UserDB.UserDBmain as udbm
from UserDB import rights_manager as rm

LET = 'ABCDEFGHIJKLMNOPQRSTUVWXYZ'
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _fill(db, n):
    for i in range(n):
        db.get_entry('MD%d%s%s%s' % (i % 10, LET[i % 26], LET[(i // 26) % 26], LET[(i // 676) % 26]), add_new=True)


def _wait(cond, timeout=5.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.01)
    return cond()


class SaveSoonTest(TmpDataDirMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.db = udbm.UserDB()
        self.db.save_soon_delay = 0.05
        self.addCleanup(self.db.flush_soon)

    def test_requests_are_merged_into_one_write(self):
        with mock.patch.object(self.db, 'save_data', wraps=self.db.save_data) as save:
            for _ in range(20):
                self.db.save_data_soon()
            self.assertTrue(_wait(lambda: save.call_count >= 1 and not self.db._soon_running))
        self.assertEqual(1, save.call_count)
        self.assertFalse(self.db.save_pending)

    def test_change_is_on_disk_within_a_second(self):
        self.db.save_soon_delay = 5            # clamped to SAVE_SOON_MAX
        ent = self.db.get_entry('MD1ABC', add_new=True)
        ent.Name = 'Neu'
        t0 = time.monotonic()
        self.db.save_data_soon()
        self.assertTrue(_wait(lambda: os.path.exists('data/UserDB.json')
                              and 'Neu' in open('data/UserDB.json').read(), 3))
        self.assertLess(time.monotonic() - t0, udbm.SAVE_SOON_MAX + 0.8)

    def test_flush_writes_a_pending_save_at_once(self):
        self.db.save_soon_delay = 1
        self.db.get_entry('MD2ABC', add_new=True).Name = 'Ende'
        self.db.save_data_soon()
        self.db.flush_soon()                   # end of PoPT / atexit
        with open('data/UserDB.json') as f:
            self.assertEqual('Ende', json.load(f)['MD2ABC']['Name'])
        self.assertFalse(self.db.save_pending)

    def test_save_error_is_logged_and_worker_ends(self):
        self.db.get_entry('MD3ABC', add_new=True)
        with mock.patch.object(udbm, 'write_file_atomic', side_effect=OSError('voll')), \
                self.assertLogs('PoPT', level='ERROR') as logs:
            self.db.save_data_soon()
            self.assertTrue(_wait(lambda: not self.db._soon_running))
        self.assertIn('voll', '\n'.join(logs.output))

    def test_stand_ins_without_save_data_soon_save_at_once(self):
        fake = mock.Mock()
        udbm.save_soon(fake)
        fake.save_data.assert_called_once_with()

    def test_200_rights_changes_do_not_save_200_times(self):
        """ bug hunt: 200x set_rights_level took 227 s at 12 000 entries (a full save per call) """
        _fill(self.db, 2000)
        self.db.save_data()
        sec = mock.Mock()
        calls = sorted(k for k in self.db.db if k != 'ALL')[:200]
        with mock.patch('core.security.get_security', return_value=sec), \
                mock.patch.object(self.db, 'save_data', wraps=self.db.save_data) as save:
            t0 = time.monotonic()
            for call in calls:
                self.assertEqual('', rm.set_rights_level(call, 'basic', self.db))
            took = time.monotonic() - t0
            self.assertTrue(_wait(lambda: not getattr(self.db, '_soon_running', False), 10))
        self.assertLess(took, 3.0)
        self.assertLess(save.call_count, 20)
        with open('data/UserDB.json') as f:
            self.assertEqual('basic', json.load(f)[calls[-1]].get('rights'))


SCRIPT = r'''
import sys, time
sys.path.insert(0, sys.argv[1])
import cli  # noqa: F401
from unittest import mock
import UserDB.UserDBmain as udbm
from UserDB import rights_manager as rm
db = udbm.UserDB()
db.get_entry('MD1ABC', add_new=True)
db.save_data()
with mock.patch('core.security.get_security'):
    print(rm.set_rights_level('MD1ABC', 'basic', db) or 'set', flush=True)
time.sleep(60)
'''


class KillTest(TmpDataDirMixin, unittest.TestCase):
    def test_rights_change_is_on_disk_one_second_after_kill(self):
        """ a sysop change is on disk within 1 s even if PoPT is killed (SIGKILL, no atexit) """
        if not hasattr(signal, 'SIGKILL'):
            self.skipTest('no SIGKILL')
        with open('run.py', 'w') as f:
            f.write(SCRIPT)
        proc = subprocess.Popen([sys.executable, 'run.py', ROOT], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                text=True)
        self.addCleanup(proc.wait)
        try:
            self.assertEqual('set', proc.stdout.readline().strip())
            time.sleep(getattr(udbm, 'SAVE_SOON_MAX', 1.0) + 0.3)    # the deadline plus the write of a one entry DB
        finally:
            proc.send_signal(signal.SIGKILL)
            proc.stdout.close()
        with open('data/UserDB.json') as f:
            self.assertEqual('basic', json.load(f)['MD1ABC']['rights'])


if __name__ == '__main__':
    unittest.main()
