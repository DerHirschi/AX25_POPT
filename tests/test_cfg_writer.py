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


class _WriterCase(TmpDataDirMixin, unittest.TestCase):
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


class WriterTest(_WriterCase):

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
            with open('data/u.json', encoding='utf-8') as f:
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


class DiscardTest(_WriterCase):
    # CORE>CONFIG-25: data folder gone at the shutdown - pending writes are dropped, the thread ends

    def test_discard_drops_pending_and_ends_the_thread(self):
        gate = _GatedWrite(hold_first=True)
        w = self._writer(gate)
        w.submit('data/a.bin', b'first')
        self.assertTrue(gate.started.wait(WAIT))           # writer busy with a.bin
        w.submit('data/b.bin', b'pending')
        w.submit('data/a.bin', b'newer')
        threading.Timer(0.2, gate.release.set).start()      # the running write ends on its own
        self.assertEqual(sorted(w.discard(WAIT)), ['data/a.bin', 'data/b.bin'])
        self.assertFalse(w._thread.is_alive())
        self.assertEqual(gate.order, ['data/a.bin'])        # only the write that was running
        self.assertEqual(self.read_bytes('data/a.bin'), b'first')
        self.assertFalse(os.path.exists('data/b.bin'))
        self.assertTrue(w.flush(WAIT))
        with self.assertRaises(RuntimeError):
            w.submit('data/c.bin', b'x')

    def test_discard_without_thread(self):
        w = self._writer()
        self.assertEqual(w.discard(WAIT), [])


class ProducerTest(_WriterCase):
    """ Autosave V2 S0: submit_producer(path, fn) - fn() makes the bytes in the writer thread. """

    def test_bytes_made_in_writer_thread(self):
        names = []

        def make():
            names.append(threading.current_thread().name)
            return b'state'

        w = self._writer()
        w.submit_producer('data/r.popt', make)
        self.assertTrue(w.flush(WAIT))
        self.assertEqual(names, ['TestWriter'])
        self.assertEqual(self.read_bytes('data/r.popt'), b'state')
        self.assertEqual((w.written, w.failed), (1, 0))

    def test_newest_request_wins_and_fn_called_once(self):
        gate = _GatedWrite(hold_first=True)
        calls = []
        w = self._writer(gate)
        w.submit('data/block.bin', b'0')
        self.assertTrue(gate.started.wait(WAIT))           # writer busy
        for n in range(3):
            w.submit_producer('data/r.popt', lambda n=n: calls.append(n) or b'v%d' % n)
        w.submit_producer('data/r.popt', lambda: calls.append('last') or b'last', priority=True)
        gate.release.set()
        self.assertTrue(w.flush(WAIT))
        self.assertEqual(calls, ['last'])
        self.assertEqual(self.read_bytes('data/r.popt'), b'last')

    def test_bytes_and_producer_replace_each_other(self):
        gate = _GatedWrite(hold_first=True)
        w = self._writer(gate)
        w.submit('data/block.bin', b'0')
        self.assertTrue(gate.started.wait(WAIT))
        w.submit_producer('data/r.popt', lambda: b'producer')
        w.submit('data/r.popt', b'bytes')
        gate.release.set()
        self.assertTrue(w.flush(WAIT))
        self.assertEqual(self.read_bytes('data/r.popt'), b'bytes')

    def test_none_writes_nothing(self):
        with open('data/r.popt', 'wb') as f:
            f.write(b'old')
        w = self._writer()
        w.submit_producer('data/r.popt', lambda: None)
        self.assertTrue(w.flush(WAIT))
        self.assertEqual(self.read_bytes('data/r.popt'), b'old')
        self.assertEqual((w.written, w.failed), (0, 0))
        self.assertFalse(w.is_pending('data/r.popt'))

    def test_exception_counts_as_failure_and_is_not_repeated(self):
        with open('data/r.popt', 'wb') as f:
            f.write(b'old')
        calls = []

        def broken():
            calls.append(1)
            raise ValueError('dict changed')

        w = self._writer()
        with patch.object(cfg_writer, 'logger') as log:
            for _ in range(cfg_writer.WARN_EVERY):
                w.submit_producer('data/r.popt', broken)
                self.assertTrue(w.flush(WAIT))
            self.assertEqual(log.error.call_count, 1)
            self.assertTrue(log.error.call_args[1].get('exc_info'))
            self.assertEqual(log.warning.call_count, 1)
            self.assertEqual(w.failed, cfg_writer.WARN_EVERY)
            self.assertEqual(w.write_failed_now(), [])          # no bytes made: nothing to rewrite
            self.assertEqual(len(calls), cfg_writer.WARN_EVERY)  # fn not called again
            w.submit_producer('data/r.popt', lambda: b'new')
            self.assertTrue(w.flush(WAIT))
            log.info.assert_called_once()                       # series ended
        self.assertEqual(self.read_bytes('data/r.popt'), b'new')

    def test_wrong_return_type_is_failure(self):
        w = self._writer()
        with patch.object(cfg_writer, 'logger') as log:
            w.submit_producer('data/r.popt', lambda: 'text')
            self.assertTrue(w.flush(WAIT))
            log.error.assert_called_once()
        self.assertFalse(os.path.exists('data/r.popt'))

    def test_failed_write_keeps_produced_bytes_for_shutdown(self):
        gate = _GatedWrite(fail_paths={'data/r.popt'})
        calls = []
        w = self._writer(gate)
        with patch.object(cfg_writer, 'logger'):
            w.submit_producer('data/r.popt', lambda: calls.append(1) or b'made once')
            self.assertTrue(w.flush(WAIT))
            gate.fail_paths.clear()
            self.assertEqual(w.write_failed_now(), [])
        self.assertEqual(calls, [1])                            # rewritten from the kept bytes
        self.assertEqual(self.read_bytes('data/r.popt'), b'made once')

    def test_only_callables_accepted(self):
        w = self._writer()
        with self.assertRaises(TypeError):
            w.submit_producer('data/r.popt', b'bytes')
        w.stop(WAIT)
        with self.assertRaises(RuntimeError):
            w.submit_producer('data/r.popt', lambda: b'x')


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
