"""CORE>LOGS-16 case E3: a log folder PoPT cannot open files in (another owner after a start with sudo, a read-only
drive) ended the start with a bare PermissionError traceback at the import of cfg/logger_config. The handlers
built at start (cfg/log_files.handler_at_start) now name the folder once on stderr (German and English), PoPT runs
on, records go through the one-line-a-minute note and the file is opened once it can be. A symlinked log file
still stops the start (SECURITY>LOGS-3)."""
import io
import logging
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

from cfg import log_files as LF


def _deny_in(folder):
    real = os.open

    def fake(path, *args, **kw):
        if os.path.dirname(os.path.abspath(path)) == folder:
            raise PermissionError(13, 'Permission denied', path)
        return real(path, *args, **kw)
    return fake


class StartUnwritableTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='popt_logstart_')
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.stderr = io.StringIO()
        for p in (mock.patch.object(sys, 'stderr', self.stderr), mock.patch.object(LF, '_START_REPORTED', set()),
                  mock.patch.object(logging, 'raiseExceptions', True)):
            p.start()
            self.addCleanup(p.stop)

    def build(self, name, cls=LF.PrivateRotatingFileHandler, **kw):
        h = LF.handler_at_start(cls, os.path.join(self.tmp, name), encoding='utf-8', **kw)
        self.addCleanup(h.close)
        return h

    def test_start_goes_on_with_one_note_per_folder(self):
        with mock.patch('os.open', _deny_in(self.tmp)), mock.patch('builtins.open', side_effect=PermissionError(
                13, 'Permission denied')):
            main = self.build('popt.log', maxBytes=1000, backupCount=1)
            book = self.build('log_book.log', cls=LF.PrivateFileHandler)
        self.assertIsNone(main.stream)
        self.assertIsNone(book.stream)
        out = self.stderr.getvalue()
        self.assertEqual(out.count('PoPT: '), 2, out)                       # one note (DE + EN), not per file
        self.assertIn(f'Logdateien im Ordner {self.tmp} können nicht geöffnet werden (Permission denied)', out)
        self.assertIn('log files in', out)
        self.assertNotIn('Traceback', out)

    def test_records_later_and_the_file_once_it_can_be_opened(self):
        with mock.patch('os.open', _deny_in(self.tmp)), mock.patch('builtins.open', side_effect=PermissionError(
                13, 'Permission denied')):
            h = self.build('popt.log', maxBytes=10000, backupCount=1)
            lg = logging.Logger('e3')
            lg.addHandler(h)
            lg.warning('lost')
        self.assertIn('1 line(s) lost', self.stderr.getvalue())             # handleError, no traceback
        lg.warning('written')                                                # the folder can be written again
        with open(os.path.join(self.tmp, 'popt.log'), encoding='utf-8') as f:
            self.assertEqual(f.read(), 'written\n')

    def test_symlink_still_stops_the_start(self):
        if not hasattr(os, 'symlink') or os.name != 'posix':
            self.skipTest('POSIX symlinks')
        target = os.path.join(self.tmp, 'target.txt')
        with open(target, 'w') as f:
            f.write('keep')
        link = os.path.join(self.tmp, 'popt.log')
        os.symlink(target, link)
        with self.assertRaises(OSError):
            LF.handler_at_start(LF.PrivateRotatingFileHandler, link, maxBytes=100, backupCount=1, encoding='utf-8')

    def test_normal_folder_unchanged(self):
        h = self.build('popt.log', maxBytes=1000, backupCount=1)
        self.assertIsNotNone(h.stream)
        self.assertEqual(self.stderr.getvalue(), '')


if __name__ == '__main__':
    unittest.main()
