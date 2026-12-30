import cli  # noqa: F401  (import order: avoids circular imports)
"""Cleanup AP-2: atomic saving of the file layer (cfg_fnc, UserDB.save_data, MH.save_mh_data).

A failing dump must leave the old file untouched and no temp file behind. The content of a
successful save is pinned byte for byte by DEV-Config's K1 tests (test_cfg_fnc_save.py).
"""
import json
import os
import pickle
import stat
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from cfg import cfg_fnc
from cfg.cfg_fnc import write_file_atomic
from cfg_tmpdir import TmpDataDirMixin


class _Unpicklable:
    def __reduce__(self):
        raise TypeError('not picklable')


class _Exploding:
    """ pickling raises something save_to_pickle_file does not handle (like a dict
    changing size while it is dumped from another thread) """
    def __reduce__(self):
        raise RuntimeError('dictionary changed size during iteration')


class WriteFileAtomicTest(TmpDataDirMixin, unittest.TestCase):
    def test_text_and_binary(self):
        write_file_atomic('data/a.json', lambda f: json.dump({'k': 'ä'}, f), binary=False)
        write_file_atomic('data/b.bin', lambda f: f.write(b'\x00\xff'))
        with open('data/a.json', encoding='utf-8') as f:
            self.assertEqual(f.read(), json.dumps({'k': 'ä'}))
        self.assertEqual(self.read_bytes('data/b.bin'), b'\x00\xff')

    def test_error_keeps_old_file_and_removes_temp(self):
        write_file_atomic('data/a.bin', lambda f: f.write(b'old'))

        def half_written(f):
            f.write(b'new, but')
            raise ValueError('boom')

        with self.assertRaises(ValueError):
            write_file_atomic('data/a.bin', half_written)
        self.assertEqual(self.read_bytes('data/a.bin'), b'old')
        self.assertEqual(sorted(os.listdir('data')), ['a.bin', 'userdata'])

    def test_file_mode_new_and_existing(self):
        write_file_atomic('data/x.json', lambda f: f.write('{}'), binary=False)
        self.assertEqual(stat.S_IMODE(os.stat('data/x.json').st_mode), 0o666 & ~cfg_fnc._UMASK)
        os.chmod('data/x.json', 0o640)
        write_file_atomic('data/x.json', lambda f: f.write('{}'), binary=False)
        self.assertEqual(stat.S_IMODE(os.stat('data/x.json').st_mode), 0o640)   # existing mode kept

    def test_missing_directory_raises_file_not_found_as_before(self):
        with self.assertRaises(FileNotFoundError):
            write_file_atomic('data/nodir/x.popt', lambda f: f.write(b'x'))


class ReplaceRetryTest(TmpDataDirMixin, unittest.TestCase):
    """ Windows: os.replace() raises PermissionError while another program has the target open. """
    _real_replace = staticmethod(os.replace)

    def _flaky_replace(self, failures, exc=PermissionError):
        calls = []

        def replace(src, dst):
            calls.append(dst)
            if len(calls) <= failures:
                raise exc(13, 'locked by another process')
            self._real_replace(src, dst)
        return replace, calls

    def test_retries_until_replace_works(self):
        write_file_atomic('data/a.bin', lambda f: f.write(b'old'))
        replace, calls = self._flaky_replace(failures=2)
        with patch.object(cfg_fnc.os, 'replace', side_effect=replace), \
                patch.object(cfg_fnc.time, 'sleep') as sleep:
            write_file_atomic('data/a.bin', lambda f: f.write(b'new'))
        self.assertEqual(len(calls), 3)
        self.assertEqual(sleep.call_count, 2)
        sleep.assert_called_with(cfg_fnc._REPLACE_DELAY)
        self.assertEqual(self.read_bytes('data/a.bin'), b'new')
        self.assertEqual(sorted(os.listdir('data')), ['a.bin', 'userdata'])

    def test_gives_up_after_attempts_old_file_kept(self):
        cfg_fnc.save_to_pickle_file('cfg.popt', {'ok': True})
        replace, calls = self._flaky_replace(failures=99)
        with patch.object(cfg_fnc.os, 'replace', side_effect=replace), \
                patch.object(cfg_fnc.time, 'sleep'):
            with self.assertRaises(PermissionError):    # not handled by save_to_pickle_file, as before
                cfg_fnc.save_to_pickle_file('cfg.popt', {'ok': False})
        self.assertEqual(len(calls), cfg_fnc._REPLACE_ATTEMPTS)
        self.assertEqual(cfg_fnc.load_fm_pickle_file('cfg.popt'), {'ok': True})
        self.assertEqual(sorted(os.listdir('data')), ['cfg.popt', 'userdata'])

    def test_other_os_errors_are_not_retried(self):
        replace, calls = self._flaky_replace(failures=99, exc=IsADirectoryError)
        with patch.object(cfg_fnc.os, 'replace', side_effect=replace), \
                patch.object(cfg_fnc.time, 'sleep') as sleep:
            with self.assertRaises(IsADirectoryError):
                write_file_atomic('data/a.bin', lambda f: f.write(b'x'))
        self.assertEqual(len(calls), 1)
        sleep.assert_not_called()
        self.assertEqual(sorted(os.listdir('data')), ['userdata'])


class PickleSaveErrorTest(TmpDataDirMixin, unittest.TestCase):
    def test_handled_error_keeps_old_file(self):
        cfg_fnc.save_to_pickle_file('cfg.popt', {'ok': True})
        with patch.object(cfg_fnc, 'logger') as log:
            cfg_fnc.save_to_pickle_file('cfg.popt', {'bad': _Unpicklable()})     # logged, not raised
        log.error.assert_called_once()
        self.assertNotIn('bad', log.error.call_args[0][0])          # no config dump in the log
        self.assertEqual(cfg_fnc.load_fm_pickle_file('cfg.popt'), {'ok': True})
        self.assertEqual(sorted(os.listdir('data')), ['cfg.popt', 'userdata'])

    def test_unhandled_error_still_raised_but_old_file_kept(self):
        cfg_fnc.save_to_pickle_file('cfg.popt', {'ok': True})
        with self.assertRaises(RuntimeError):
            cfg_fnc.save_to_pickle_file('cfg.popt', {'bad': _Exploding()})
        self.assertEqual(cfg_fnc.load_fm_pickle_file('cfg.popt'), {'ok': True})
        self.assertEqual(sorted(os.listdir('data')), ['cfg.popt', 'userdata'])

    def test_no_preload_of_old_file(self):
        cfg_fnc.save_to_pickle_file('cfg.popt', {'ok': True})
        with patch.object(cfg_fnc, 'load_fm_pickle_file') as load:
            cfg_fnc.save_to_pickle_file('cfg.popt', {'ok': False})
        load.assert_not_called()


class JsonSaveErrorTest(TmpDataDirMixin, unittest.TestCase):
    def test_failure_keeps_old_file_and_raises(self):
        cfg_fnc.save_to_json_file('u.json', {'a': 1})
        with self.assertRaises(TypeError):
            cfg_fnc.save_to_json_file('u.json', {'a': object()})
        self.assertEqual(cfg_fnc.load_fm_json_file('u.json'), {'a': 1})
        self.assertEqual(sorted(os.listdir('data')), ['u.json', 'userdata'])


class UserDBSaveErrorTest(TmpDataDirMixin, unittest.TestCase):
    """ Since 8335f2c0 (USERDB-30) save_data dumps a snapshot outside the lock and only falls back to
        cleanup_obj_dict under the lock when the dump hits a value changed meanwhile: both dumps must keep
        the old file when they fail. """
    def _old_file(self):
        with open('data/UserDB.json', 'w') as f:
            f.write('{"OLD": {}}')

    def _check_old_file(self):
        with open('data/UserDB.json', encoding='utf-8') as f:
            self.assertEqual(f.read(), '{"OLD": {}}')
        self.assertEqual(sorted(os.listdir('data')), ['UserDB.json', 'userdata'])

    def test_failing_dump_keeps_old_userdb_file(self):
        from UserDB.UserDBmain import USER_DB
        self._old_file()
        with patch('UserDB.UserDBmain._entry_snapshot', return_value={'X': object()}), \
                patch.object(USER_DB, 'db', {'MD1ABC': SimpleNamespace(last_conn=None)}):
            USER_DB.save_data()                     # error is logged as before, not raised
        self._check_old_file()

    def test_failing_retry_under_the_lock_keeps_old_userdb_file(self):
        from UserDB.UserDBmain import USER_DB
        self._old_file()
        with patch('UserDB.UserDBmain.json.dumps', side_effect=[RuntimeError('changed'), TypeError('x')]), \
                patch.object(USER_DB, 'db', {'MD1ABC': SimpleNamespace(last_conn=None)}):
            USER_DB.save_data()
        self._check_old_file()


class MHSaveErrorTest(TmpDataDirMixin, unittest.TestCase):
    def test_failing_dump_keeps_old_mh_file(self):
        from ax25.ax25_util.ax25Statistics import MH
        with open('data/mh_data.popt', 'wb') as f:
            f.write(pickle.dumps({0: {}}, pickle.HIGHEST_PROTOCOL))
        old = self.read_bytes('data/mh_data.popt')
        mh = MH.__new__(MH)
        mh._lock = threading.Lock()
        mh._MH_db = {0: {}}
        with patch.object(mh, '_save_to_cfg', create=True), \
                patch('ax25.ax25_util.ax25MHList.cleanup_obj_dict', return_value={'X': _Exploding()}):
            with self.assertRaises(RuntimeError):   # not handled there, as before
                mh.save_mh_data()
        self.assertEqual(self.read_bytes('data/mh_data.popt'), old)
        self.assertEqual(sorted(os.listdir('data')), ['mh_data.popt', 'userdata'])


if __name__ == '__main__':
    unittest.main()
