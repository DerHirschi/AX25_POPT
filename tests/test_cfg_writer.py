"""Cleanup AP-12a: cfg/cfg_writer.BackgroundFileWriter (DEV-Config K2 hooks it in)."""
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

from cfg import cfg_writer
from cfg.cfg_fnc import write_file_atomic
from cfg.cfg_writer import BackgroundFileWriter
from cfg_tmpdir import TmpDataDirMixin

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# Upper bound for waiting on the writer thread. The waits return as soon as the event happens,
# so a long bound costs nothing; it is only reached if something hangs (full test runs under
# load made short bounds of 2 s flaky, KOORDINATION>CONFIG-23).
WAIT = 30


class _GatedWrite:
    """ write_fn that records the order and can hold the first write until released. """

    def __init__(self, hold_first=False, fail_paths=()):
        self.order = []
        self.fail_paths = set(fail_paths)
        self.started = threading.Event()
        self.release = threading.Event()
        if not hold_first:
            self.release.set()

    def __call__(self, path, write_fn):
        self.order.append(path)
        self.started.set()
        self.release.wait(WAIT)
        if path in self.fail_paths:
            raise OSError(28, 'No space left on device')
        write_file_atomic(path, write_fn)


class WriterTest(TmpDataDirMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.writers = []

    def tearDown(self):
        for w in self.writers:
            w.stop(WAIT)
        super().tearDown()

    def _writer(self, write_fn=write_file_atomic):
        w = BackgroundFileWriter(name='TestWriter', write_fn=write_fn)
        self.writers.append(w)
        return w

    def test_writes_in_background_thread(self):
        names = []
        gate = _GatedWrite()

        def write(path, fn):
            names.append(threading.current_thread().name)
            gate(path, fn)

        w = self._writer(write)
        w.submit('data/a.popt', b'\x80\x02}q\x00.')
        self.assertTrue(w.flush(WAIT))
        self.assertEqual(self.read_bytes('data/a.popt'), b'\x80\x02}q\x00.')
        self.assertEqual(names, ['TestWriter'])
        self.assertEqual((w.written, w.failed), (1, 0))
        self.assertEqual(sorted(os.listdir('data')), ['a.popt', 'userdata'])

    def test_same_path_is_written_once_with_newest_data(self):
        gate = _GatedWrite(hold_first=True)
        w = self._writer(gate)
        w.submit('data/x.bin', b'first')
        self.assertTrue(gate.started.wait(WAIT))           # writer busy with 'first'
        for n in range(3):
            w.submit('data/x.bin', b'v%d' % n)
        self.assertTrue(w.is_pending('data/x.bin'))
        gate.release.set()
        self.assertTrue(w.flush(WAIT))
        self.assertEqual(gate.order, ['data/x.bin', 'data/x.bin'])
        self.assertEqual(self.read_bytes('data/x.bin'), b'v2')
        self.assertFalse(w.is_pending('data/x.bin'))

    def test_priority_path_written_first(self):
        gate = _GatedWrite(hold_first=True)
        w = self._writer(gate)
        w.submit('data/block.bin', b'0')
        self.assertTrue(gate.started.wait(WAIT))
        w.submit('data/UserDB.json', b'{}')
        w.submit('data/mh_data.popt', b'mh')
        w.submit('data/popt_cfg.popt', b'cfg', priority=True)
        gate.release.set()
        self.assertTrue(w.flush(WAIT))
        self.assertEqual(gate.order, ['data/block.bin', 'data/popt_cfg.popt',
                                      'data/UserDB.json', 'data/mh_data.popt'])

    def test_failure_keeps_old_file_logs_series_and_recovers(self):
        with open('data/u.json', 'w') as f:
            f.write('{"old": 1}')
        gate = _GatedWrite(fail_paths={'data/u.json'})
        w = self._writer(gate)
        with patch.object(cfg_writer, 'logger') as log:
            for n in range(cfg_writer.WARN_EVERY):
                w.submit('data/u.json', b'{"new": %d}' % n)
                self.assertTrue(w.flush(WAIT))
            self.assertEqual(log.error.call_count, 1)           # first failure of the series
            self.assertTrue(log.error.call_args[1].get('exc_info'))
            self.assertEqual(log.warning.call_count, 1)         # then every WARN_EVERY failures
            self.assertEqual(w.failed_paths(), ['data/u.json'])
            with open('data/u.json') as f:
                self.assertEqual(f.read(), '{"old": 1}')        # old file kept
            gate.fail_paths.clear()
            w.submit('data/u.json', b'{"new": 99}')
            self.assertTrue(w.flush(WAIT))
            log.info.assert_called_once()                       # written again
        self.assertEqual(w.failed_paths(), [])
        self.assertEqual(self.read_bytes('data/u.json'), b'{"new": 99}')
        self.assertEqual(sorted(os.listdir('data')), ['u.json', 'userdata'])

    def test_write_failed_now_rewrites_synchronously(self):
        gate = _GatedWrite(fail_paths={'data/c.popt'})
        w = self._writer(gate)
        with patch.object(cfg_writer, 'logger'):
            w.submit('data/c.popt', b'cfg')
            self.assertTrue(w.flush(WAIT))
            self.assertEqual(w.write_failed_now(), ['data/c.popt'])     # still failing
            gate.fail_paths.clear()
            self.assertEqual(w.write_failed_now(), [])
        self.assertEqual(self.read_bytes('data/c.popt'), b'cfg')
        self.assertEqual(w.failed_paths(), [])

    def test_stop_flushes_and_refuses_new_data(self):
        w = self._writer()
        w.submit('data/s.bin', b's')
        self.assertTrue(w.stop(WAIT))
        self.assertEqual(self.read_bytes('data/s.bin'), b's')
        self.assertFalse(w._thread.is_alive())
        with self.assertRaises(RuntimeError):
            w.submit('data/s.bin', b't')

    def test_only_bytes_accepted(self):
        w = self._writer()
        with self.assertRaises(TypeError):
            w.submit('data/x.json', '{}')
        self.assertIsNone(w._thread)

    def test_flush_without_work_returns_at_once(self):
        self.assertTrue(self._writer().flush(0.1))


class CoreWithoutGuiTest(unittest.TestCase):
    def test_no_tkinter_import(self):
        with tempfile.TemporaryDirectory() as tmp:      # importing the logger may create data/
            res = subprocess.run(
                [sys.executable, '-c',
                 'import sys, cfg.cfg_writer; '
                 'bad = [m for m in sys.modules if m.split(".")[0] in ("tkinter", "gui")]; '
                 'assert not bad, bad'],
                cwd=tmp, env=dict(os.environ, PYTHONPATH=REPO, PYTHONDONTWRITEBYTECODE='1',
                                  POPT_LOG_LEVEL='CRITICAL'),
                capture_output=True, text=True, timeout=120)
        self.assertEqual(res.returncode, 0, res.stderr[-2000:])


if __name__ == '__main__':
    unittest.main()
