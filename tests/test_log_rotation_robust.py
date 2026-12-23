"""Log rotation under trouble (cfg/log_files.py, LOGS-23 hunt on r42):
- Windows: a log another program holds open cannot be renamed. The stdlib RotatingFileHandler then lost every
  later record and printed a traceback for each; PrivateRotatingFileHandler keeps writing into the current file,
  notes it once in the file and tries again ROTATE_RETRY_S later.
  Simulated with os.rename raising PermissionError (WinError 32 arrives as PermissionError, errno 13).
- One file only (settings 'Number of files' = 1 -> backupCount 0): the stdlib reopened the file at every record
  and it grew without limit; now it starts anew at maxBytes with a note line.
- Disk full: the stdlib printed a traceback (14 lines) on stderr for every lost record; now one short line per
  handler at most every minute with the reason and the number of lost lines. Writing goes on once there is room."""
import io
import logging
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

from cfg import log_files as LF

RETRY_S = getattr(LF, 'ROTATE_RETRY_S', 60.0)

WINERR_32 = 'The process cannot access the file because it is being used by another process'


def _deny(src, dst):
    raise PermissionError(13, WINERR_32, src)


class _Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


class RotationBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='popt_logrot_')
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.path = os.path.join(self.tmp, 'main.log')
        self.clock = _Clock()
        p = mock.patch('time.monotonic', self.clock)
        p.start()
        self.addCleanup(p.stop)
        self.stderr = io.StringIO()
        p = mock.patch.object(sys, 'stderr', self.stderr)
        p.start()
        self.addCleanup(p.stop)

    def handler(self, max_bytes=300, backups=2):
        h = LF.PrivateRotatingFileHandler(self.path, maxBytes=max_bytes, backupCount=backups, encoding='utf-8')
        h.setFormatter(logging.Formatter('%(levelname)s %(name)s: %(message)s'))
        self.addCleanup(h.close)
        lg = logging.Logger('rot_test')
        lg.addHandler(h)
        return h, lg

    def lines(self, name='main.log'):
        with open(os.path.join(self.tmp, name), encoding='utf-8') as f:
            return f.read().splitlines()

    def files(self):
        return sorted(os.listdir(self.tmp))


class RenameRefusedTest(RotationBase):
    def test_records_are_kept_when_the_rename_is_refused(self):
        h, lg = self.handler()
        with mock.patch('os.rename', _deny):
            for i in range(40):
                lg.warning('line %02d %s', i, 'x' * 40)
        text = self.lines()
        self.assertEqual(sum(1 for t in text if ' rot_test: line ' in t), 40)             # stdlib: 5 of 40
        self.assertEqual(self.files(), ['main.log'])
        self.assertNotIn('Logging error', self.stderr.getvalue())               # stdlib: one traceback each
        notes = [t for t in text if 'Log rotation failed' in t]
        self.assertEqual(len(notes), 1, notes)                                  # once, not per record
        self.assertIn(WINERR_32, notes[0])
        self.assertTrue(notes[0].startswith('WARNING PoPT.logfile: '), notes[0])

    def test_rotation_is_tried_again_later_and_works(self):
        h, lg = self.handler()
        tries = []

        def deny_count(src, dst):
            tries.append(src)
            _deny(src, dst)
        with mock.patch('os.rename', deny_count):
            for i in range(20):
                lg.warning('a%02d %s', i, 'x' * 40)
        self.assertEqual(len(tries), 1)                     # not again for every record
        self.clock.now += RETRY_S
        lg.warning('after the lock %s', 'y' * 40)           # the other program let go
        self.assertEqual(self.files(), ['main.log', 'main.log.1'])
        self.assertEqual(sum(1 for t in self.lines('main.log.1') if ' rot_test: a' in t), 20)
        self.assertTrue(any('Log rotation works again (after 1 failed tries)' in t for t in self.lines()),
                        self.lines())
        self.assertTrue(any('after the lock' in t for t in self.lines()))

    def test_note_at_most_every_15_minutes(self):
        h, lg = self.handler()
        with mock.patch('os.rename', _deny):
            for _minute in range(40):
                lg.warning('z %s', 'x' * 60)
                self.clock.now += 60
        notes = [t for t in self.lines() if 'Log rotation failed' in t]
        self.assertEqual(len(notes), 3, notes)              # minute 0, 15, 30
        self.assertIn('(31x)', notes[-1])

    def test_rollover_called_directly_keeps_the_stream(self):
        """ the station dump calls doRollover() itself and then writes to handler.stream """
        h, lg = self.handler()
        lg.warning('first')
        with mock.patch('os.rename', _deny):
            h.doRollover()
        self.assertIsNotNone(h.stream)
        h.stream.write('next\n')
        h.flush()
        self.assertEqual(self.lines()[-1], 'next')



class OneFileOnlyTest(RotationBase):
    def test_one_file_stays_below_the_limit(self):
        h, lg = self.handler(max_bytes=300, backups=0)
        opens = []
        real_open = h._open
        h._open = lambda: opens.append(1) or real_open()
        for i in range(40):
            lg.warning('line %02d %s', i, 'x' * 40)
        self.assertEqual(self.files(), ['main.log'])
        self.assertLessEqual(os.path.getsize(self.path), 300 + 120)          # stdlib: 2000 bytes and growing
        self.assertLess(len(opens), 5)                                       # stdlib: one reopen per record
        text = self.lines()
        self.assertTrue(text[0].startswith('INFO PoPT.logfile: Log file reached 0 kB and starts anew'), text)
        self.assertTrue(text[-1].endswith('line 39 ' + 'x' * 40), text)

    def test_new_file_is_owner_only(self):
        if os.name != 'posix':
            self.skipTest('POSIX modes')
        h, lg = self.handler(max_bytes=200, backups=0)
        for i in range(10):
            lg.warning('line %02d %s', i, 'x' * 40)
        self.assertEqual(os.stat(self.path).st_mode & 0o777, 0o600)



class _FullDisk(io.StringIO):
    """ stands for the file stream: write() fails with ENOSPC while full is True """
    full = True

    def write(self, text):
        if self.full:
            raise OSError(28, 'No space left on device')
        return io.StringIO.write(self, text)


class DiskFullTest(RotationBase):
    def setUp(self):
        super().setUp()
        self.old_raise = logging.raiseExceptions
        logging.raiseExceptions = True          # PoPT default; a test runner may have changed it
        self.addCleanup(setattr, logging, 'raiseExceptions', self.old_raise)

    def full_handler(self, cls):
        h = cls(self.path, encoding='utf-8')
        self.addCleanup(h.close)
        h.setFormatter(logging.Formatter('%(message)s'))
        h.stream.close()
        h.stream = _FullDisk()
        lg = logging.Logger('full_test')
        lg.addHandler(h)
        return h, lg

    def test_one_short_line_per_minute(self):
        for cls in (LF.PrivateFileHandler, LF.PrivateRotatingFileHandler):
            with self.subTest(cls=cls.__name__):
                self.stderr.seek(0)
                self.stderr.truncate()
                h, lg = self.full_handler(cls)
                for _ in range(500):
                    lg.warning('lost line')
                out = self.stderr.getvalue()
                self.assertNotIn('Traceback', out)                      # stdlib: 500 tracebacks, 7000 lines
                self.assertEqual(out.count('\n'), 1, out)
                self.assertIn('No space left on device', out)
                self.assertIn('1 Zeile(n) verloren', out)
                self.clock.now += 61
                lg.warning('lost too')
                self.assertEqual(self.stderr.getvalue().count('\n'), 2)
                self.assertIn('500 line(s) lost', self.stderr.getvalue())   # 499 silent + this one

    def test_writing_goes_on_when_there_is_room_again(self):
        h, lg = self.full_handler(LF.PrivateFileHandler)
        lg.warning('lost')
        h.stream.full = False
        lg.warning('back')
        self.assertEqual(h.stream.getvalue(), 'back\n')

    def test_other_errors_keep_the_traceback(self):
        h, lg = self.handler()
        lg.warning('%d', 'not a number')                    # a programming error must stay visible
        self.assertIn('Traceback', self.stderr.getvalue())


if __name__ == '__main__':
    unittest.main()
