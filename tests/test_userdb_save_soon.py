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
        self.assertFalse(self.db._soon_pending)

    def test_change_is_on_disk_within_a_second(self):
        self.db.save_soon_delay = 5            # clamped to SAVE_SOON_MAX
        ent = self.db.get_entry('MD1ABC', add_new=True)
        ent.Name = 'Neu'
        t0 = time.monotonic()
        self.db.save_data_soon()
        self.assertTrue(_wait(lambda: os.path.exists('data/UserDB.json')
                              and 'Neu' in open('data/UserDB.json', encoding='utf-8').read(), 3))
        self.assertLess(time.monotonic() - t0, udbm.SAVE_SOON_MAX + 0.8)

    def test_flush_writes_a_pending_save_at_once(self):
        self.db.save_soon_delay = 1
        self.db.get_entry('MD2ABC', add_new=True).Name = 'Ende'
        self.db.save_data_soon()
        self.db.flush_soon()                   # end of PoPT / atexit
        with open('data/UserDB.json', encoding='utf-8') as f:
            self.assertEqual('Ende', json.load(f)['MD2ABC']['Name'])
        self.assertFalse(self.db._soon_pending)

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
        for ent in self.db.db.values():
            ent.rights = 'guest'               # guest -> basic: grants (a lower level is saved at once)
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
        with open('data/UserDB.json', encoding='utf-8') as f:
            self.assertEqual('basic', json.load(f)[calls[-1]].get('rights'))


class FlushWaitsForRunningWriteTest(TmpDataDirMixin, unittest.TestCase):
    """ SECURITY>USERDB-20 MUSS 1: the worker clears 'pending' before it writes; flush_soon at the end of PoPT
        found nothing pending and returned while the daemon worker was still writing (ended mid-write) """

    def test_flush_waits_and_writes(self):
        import threading
        db = udbm.UserDB()
        db.save_soon_delay = 0
        db.get_entry('MD1ABC', add_new=True).Name = 'Alt'
        real = udbm.write_file_atomic
        in_write, go = threading.Event(), threading.Event()

        def slow_write(*a, **k):
            if threading.current_thread().name == 'UserDBSaveSoon' and not go.is_set():
                in_write.set()
                go.wait(5)
            return real(*a, **k)
        with mock.patch.object(udbm, 'write_file_atomic', slow_write):
            db.save_data_soon()
            self.assertTrue(in_write.wait(5))                   # the worker is writing, pending is clear
            db.get_entry('MD1ABC', add_new=False).Name = 'Neu'  # changed meanwhile (not in that snapshot)
            flusher = threading.Thread(target=db.flush_soon)
            flusher.start()
            flusher.join(0.3)
            self.assertTrue(flusher.is_alive())                 # waits for the running write
            go.set()
            flusher.join(5)
        with open('data/UserDB.json', encoding='utf-8') as f:
            self.assertEqual('Neu', json.load(f)['MD1ABC']['Name'])


class RevokeSavesAtOnceTest(TmpDataDirMixin, unittest.TestCase):
    """ SECURITY>USERDB-21: a change that takes a right away is on disk when the setter returns; grants may wait.
        save_data_soon does nothing here, so only an immediate write reaches the file. """

    def setUp(self):
        super().setUp()
        self.db = udbm.UserDB()
        self.ent = self.db.get_entry('MD1ABC', add_new=True)
        self.sec = mock.patch('core.security.get_security')
        self.sec.start()
        self.addCleanup(self.sec.stop)
        soon = mock.patch.object(udbm.UserDB, 'save_data_soon')
        self.soon = soon.start()
        self.addCleanup(soon.stop)

    def disk(self):
        with open('data/UserDB.json', encoding='utf-8') as f:
            return json.load(f)['MD1ABC']

    def test_lower_level_at_once_higher_level_later(self):
        self.ent.rights = 'admin'
        self.assertEqual('', rm.set_rights_level('MD1ABC', 'basic', self.db))
        self.assertEqual('basic', self.disk()['rights'])
        self.soon.assert_not_called()
        self.assertEqual('', rm.set_rights_level('MD1ABC', 'extended', self.db))
        self.soon.assert_called_once_with()
        self.assertEqual('basic', self.disk()['rights'])        # the grant waits for the background write

    def test_unknown_level_counts_as_lowered(self):
        self.ent.rights = 'admin'
        self.assertEqual('', rm.set_rights_level('MD1ABC', 'basic', self.db))
        self.assertTrue(rm.level_lowered('custom', 'admin'))
        self.assertTrue(rm.level_lowered('admin', 'friends'))
        self.assertFalse(rm.level_lowered('basic', 'admin'))

    def test_gui_role_removed_or_lowered_at_once(self):
        self.assertEqual('', rm.set_gui_access('MD1ABC', 'admin', password='Lang-Genug-99', user_db=self.db))
        self.soon.assert_called_once_with()                     # a grant
        self.assertEqual('', rm.set_gui_access('MD1ABC', 'viewer', user_db=self.db))
        self.assertEqual('viewer', self.disk()['gui_role'])
        self.assertEqual('', rm.clear_gui_password('MD1ABC', user_db=self.db))
        self.assertIsNone(self.disk().get('gui_pw_hash'))
        self.assertEqual('', rm.set_gui_access('MD1ABC', '', user_db=self.db))
        self.assertEqual('', self.disk()['gui_role'])

    def test_telnet_and_prp_revocations_at_once(self):
        from types import SimpleNamespace
        r = rm.PRPRightsManager(SimpleNamespace(userDB=self.db))
        self.assertEqual('', r.set_telnet_access('MD1ABC', 'call'))
        self.soon.assert_called_once_with()                     # a grant
        self.assertEqual('', r.set_telnet_access('MD1ABC', 'off'))
        self.assertEqual('off', self.disk()['telnet_access'])
        r.set_auth_password('MD1ABC', 'erstes-pw-1')            # a first password: grant
        self.assertEqual(2, self.soon.call_count)
        r.set_auth_password('MD1ABC', 'zweites-pw-2')           # replaces the old one: at once
        self.assertEqual('zweites-pw-2', self.disk()['auth_password'])
        r.clear_sys_login_password('MD1ABC')                    # N169: the SYS field (PRP: prp_pw_sha256)
        self.assertIsNone(self.disk().get('auth_password'))



class StaleTempFilesTest(TmpDataDirMixin, unittest.TestCase):
    """ bug hunt pi1: a save killed in the middle left '.UserDB.json.<random>.tmp' (the whole DB) for good """

    def test_old_temp_files_go_at_load_new_ones_stay(self):
        os.makedirs('data', exist_ok=True)
        old = os.path.join('data', '.UserDB.json.abc123.tmp')
        new = os.path.join('data', '.UserDB.json.def456.tmp')
        other = os.path.join('data', '.MH.json.abc123.tmp')
        for name in (old, new, other):
            with open(name, 'w') as f:
                f.write('{}')
        past = time.time() - getattr(udbm, 'STALE_TEMP_AGE', 60) - 5
        os.utime(old, (past, past))
        os.utime(other, (past, past))
        udbm.UserDB()                                       # load
        self.assertFalse(os.path.exists(old))
        self.assertTrue(os.path.exists(new))                # may belong to a save running now
        self.assertTrue(os.path.exists(other))              # not ours


REVOKE_SCRIPT = r'''
import sys
sys.path.insert(0, sys.argv[1])
import cli  # noqa: F401
from unittest import mock
import UserDB.UserDBmain as udbm
from UserDB import rights_manager as rm
db = udbm.UserDB()
db.get_entry('MD1ABC', add_new=True).rights = 'admin'
db.save_data()
with mock.patch('core.security.get_security'):
    print(rm.set_rights_level('MD1ABC', 'basic', db) or 'set', flush=True)
import time
time.sleep(60)
'''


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
        with open('data/UserDB.json', encoding='utf-8') as f:
            self.assertEqual('basic', json.load(f)['MD1ABC']['rights'])


    def test_revocation_is_on_disk_when_killed_at_once(self):
        """ KOORDINATION/SECURITY>USERDB-21: a lowered level, SIGKILL right after the setter returns - the
            lowered level is in the file (no background wait for revocations) """
        if not hasattr(signal, 'SIGKILL'):
            self.skipTest('no SIGKILL')
        with open('revoke.py', 'w') as f:
            f.write(REVOKE_SCRIPT)
        proc = subprocess.Popen([sys.executable, 'revoke.py', ROOT], stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL, text=True)
        self.addCleanup(proc.wait)
        try:
            self.assertEqual('set', proc.stdout.readline().strip())
        finally:
            proc.send_signal(signal.SIGKILL)
            proc.stdout.close()
        with open('data/UserDB.json', encoding='utf-8') as f:
            self.assertEqual('basic', json.load(f)['MD1ABC']['rights'])


if __name__ == '__main__':
    unittest.main()
