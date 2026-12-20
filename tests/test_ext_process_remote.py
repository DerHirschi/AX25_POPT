"""
Tests for core/ext_process/remote.py (DEV-Direwolf S5, P-11): remote-safe
status (no paths), start/stop/restart by name only, never blocking.
"""
import threading
import unittest

from core.ext_process import remote as rm
from core.ext_process.remote import (ExtProcessRemote, clean_text, filter_status, format_status_lines,
                                     get_remote, RESULT_BUSY, RESULT_NO_MGR, RESULT_STARTED,
                                     RESULT_UNKNOWN, STATUS_FIELDS)
from tests.ext_process_mgr_fake import FakeExtManager, run_inline


class TestCleanText(unittest.TestCase):
    def test_errno_path_removed(self):
        txt = "[Errno 2] No such file or directory: '/usr/local/bin/direwolf'"
        self.assertEqual(clean_text(txt), '[Errno 2] No such file or directory:')

    def test_unquoted_and_windows_paths(self):
        out = clean_text(r'conf /home/md1abc/dw.conf and C:\dw\direwolf.exe missing')
        self.assertNotIn('/', out)
        self.assertNotIn('\\', out)
        self.assertEqual(out, 'conf and missing')

    def test_double_quotes(self):
        self.assertEqual(clean_text('bad "x y z" value'), 'bad value')

    def test_shortened(self):
        out = clean_text('a' * 200, limit=20)
        self.assertEqual(len(out), 20)
        self.assertTrue(out.endswith('...'))

    def test_empty(self):
        self.assertEqual(clean_text(None), '')
        self.assertEqual(clean_text(''), '')


class TestFilterStatus(unittest.TestCase):
    def test_only_fixed_fields(self):
        mgr = FakeExtManager({'dw1': 'running'})
        snap = mgr.snapshot()[0]
        snap['argv'] = ['/usr/bin/direwolf', '-c', '/x.conf']
        snap['conf'] = '/x.conf'
        st = filter_status(snap)
        self.assertEqual(tuple(st), STATUS_FIELDS)
        self.assertNotIn('argv', st)
        self.assertNotIn('ready_port', st)
        self.assertNotIn('autostart', st)

    def test_note_and_error_cleaned(self):
        mgr = FakeExtManager({'dw1': 'failed'})
        mgr.set_text('dw1', note='see /var/log/x', last_error="[Errno 13] Permission denied: '/opt/dw'")
        st = filter_status(mgr.snapshot()[0])
        self.assertEqual(st['note'], 'see')
        self.assertEqual(st['last_error'], '[Errno 13] Permission denied:')

    def test_numbers_rounded(self):
        st = filter_status(dict(name='a', uptime=12.3456, next_restart_in='x'))
        self.assertEqual(st['uptime'], 12.3)
        self.assertIsNone(st['next_restart_in'])


class TestRemote(unittest.TestCase):
    def setUp(self):
        self.mgr = FakeExtManager({'dw2': 'stopped', 'dw1': 'running'})
        self.rem = ExtProcessRemote(self.mgr, spawn=run_inline)

    def test_list_sorted_with_busy(self):
        out = self.rem.list_status()
        self.assertEqual([s['name'] for s in out], ['dw1', 'dw2'])
        self.assertIs(out[0]['busy'], False)

    def test_status(self):
        self.assertEqual(self.rem.status('dw1')['state'], 'running')
        self.assertIsNone(self.rem.status('nope'))
        self.assertIsNone(self.rem.status(None))
        self.assertIsNone(self.rem.status(['dw1']))

    def test_actions(self):
        self.assertEqual(self.rem.stop('dw1'), RESULT_STARTED)
        self.assertEqual(self.rem.start('dw2'), RESULT_STARTED)
        self.assertEqual(self.rem.restart('dw1'), RESULT_STARTED)
        self.assertEqual(self.mgr.calls, [('stop', 'dw1'), ('start', 'dw2'), ('restart', 'dw1')])
        self.assertEqual(self.rem.status('dw2')['state'], 'running')

    def test_unknown_name_no_call(self):
        for name in ('nope', '', None, 5, 'x' * 100, '/usr/bin/direwolf'):
            self.assertEqual(self.rem.start(name), RESULT_UNKNOWN)
        self.assertEqual(self.mgr.calls, [])

    def test_resolve_name(self):
        mgr = FakeExtManager({'DW1': 'running', 'dw2': 'stopped', 'Dw2': 'stopped'})
        rem = ExtProcessRemote(mgr, spawn=run_inline)
        self.assertEqual(rem.resolve_name('dw1'), 'DW1')
        self.assertEqual(rem.resolve_name('dw2'), 'dw2')            # exact wins
        self.assertIsNone(rem.resolve_name('DW2'))                   # two case-insensitive hits
        self.assertIsNone(rem.resolve_name('/usr/bin/direwolf'))
        self.assertIsNone(rem.resolve_name(None))
        self.assertIsNone(ExtProcessRemote(None).resolve_name('dw1'))

    def test_unknown_action(self):
        with self.assertRaises(ValueError):
            self.rem.control('set_path', 'dw1')

    def test_no_manager(self):
        rem = ExtProcessRemote(None)
        self.assertFalse(rem.available)
        self.assertEqual(rem.list_status(), [])
        self.assertIsNone(rem.status('dw1'))
        self.assertEqual(rem.stop('dw1'), RESULT_NO_MGR)

    def test_error_logged_and_busy_cleared(self):
        self.mgr.fail.add('dw1')
        with self.assertLogs(rm.logger, 'ERROR'):
            self.assertEqual(self.rem.stop('dw1'), RESULT_STARTED)
        self.assertFalse(self.rem.is_busy('dw1'))

    def test_spawn_error_clears_busy(self):
        def bad_spawn(_t, _n):
            raise RuntimeError('no threads')
        rem = ExtProcessRemote(self.mgr, spawn=bad_spawn)
        with self.assertLogs(rm.logger, 'ERROR'):
            with self.assertRaises(RuntimeError):
                rem.stop('dw1')
        self.assertFalse(rem.is_busy('dw1'))

    def test_busy_while_running(self):
        """ real thread: a second action for the same name is refused until the first is done """
        gate = threading.Event()
        entered = threading.Event()
        mgr = self.mgr
        orig = mgr.stop

        def slow_stop(name, timeout=None):
            entered.set()
            gate.wait(5)
            return orig(name)
        mgr.stop = slow_stop
        rem = ExtProcessRemote(mgr)
        self.assertEqual(rem.stop('dw1'), RESULT_STARTED)
        self.assertTrue(entered.wait(5))
        self.assertTrue(rem.is_busy('dw1'))
        self.assertTrue(rem.status('dw1')['busy'])
        self.assertEqual(rem.restart('dw1'), RESULT_BUSY)
        self.assertEqual(rem.start('dw2'), RESULT_STARTED)     # other instance not blocked
        gate.set()
        for _ in range(500):
            if not rem.is_busy('dw1') and not rem.is_busy('dw2'):
                break
            threading.Event().wait(0.01)
        self.assertFalse(rem.is_busy('dw1'))
        self.assertEqual(rem.status('dw1')['state'], 'stopped')


class TestGetRemote(unittest.TestCase):
    def test_shared_per_manager(self):
        a, b = FakeExtManager({'x': 'stopped'}), FakeExtManager()
        self.assertIs(get_remote(a), get_remote(a))
        self.assertIsNot(get_remote(a), get_remote(b))
        self.assertFalse(get_remote(None).available)


class TestFormat(unittest.TestCase):
    def test_empty(self):
        self.assertEqual(format_status_lines([]), ['no managed programs'])

    def test_lines(self):
        mgr = FakeExtManager({'dw1': 'running', 'dw2': 'failed'})
        mgr.set_text('dw2', last_error="[Errno 2] No such file: '/usr/bin/direwolf'")
        lines = format_status_lines(ExtProcessRemote(mgr).list_status())
        self.assertEqual(len(lines), 4)
        self.assertIn('dw1', lines[1])
        self.assertIn('4242', lines[1])
        self.assertIn('12s', lines[1])
        self.assertIn('error: [Errno 2] No such file:', lines[3])
        for ln in lines:
            self.assertNotIn('/', ln)
            self.assertTrue(ln.isascii())
            self.assertLessEqual(len(ln), 79)

    def test_long_times(self):
        self.assertEqual(rm._fmt_secs(3725), '1h02m')
        self.assertEqual(rm._fmt_secs(75), '1m15s')
        self.assertEqual(rm._fmt_secs(None), '-')


if __name__ == '__main__':
    unittest.main()
