"""
B-0481: log files and data/logs only for the owner - folder 0700, files 0600 whatever the umask, also after a
rotation; existing ones are tightened at the start without following symlinks (cfg/log_files.py).
"""
import contextlib
import io
import logging
import os
import shutil
import stat
import tempfile
import unittest

from cfg import log_files as LF

POSIX = os.name == 'posix'


def mode(path):
    return stat.S_IMODE(os.lstat(path).st_mode)


@unittest.skipUnless(POSIX, 'file modes are POSIX only')
class LogFilesTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='popt_logmode_')
        old = os.umask(0o002)                       # the umask of the finding: files would be 0664
        self.addCleanup(os.umask, old)
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.logs = os.path.join(self.tmp, 'logs')

    def touch(self, path, perm=0o664, text='x'):
        with open(path, 'w', encoding='utf-8') as f:
            f.write(text)
        os.chmod(path, perm)
        return path

    # ---------------------------------------------------------------- open_private / handlers
    def test_open_private_new_and_existing(self):
        new = os.path.join(self.tmp, 'new.log')
        with LF.open_private(new, 'a', encoding='utf-8') as f:
            f.write('a\n')
        self.assertEqual(mode(new), 0o600)
        old = self.touch(os.path.join(self.tmp, 'old.log'), 0o644)
        with LF.open_private(old, 'a', encoding='utf-8') as f:
            f.write('b\n')
        self.assertEqual(mode(old), 0o600)
        with open(old, encoding='utf-8') as f:
            self.assertEqual(f.read(), 'xb\n')                       # appended, not truncated
        with LF.open_private(old, 'wb') as f:
            f.write(b'c')
        with open(old, 'rb') as f:
            self.assertEqual(f.read(), b'c')                          # 'w' truncates

    def test_open_private_refuses_a_link(self):
        target = self.touch(os.path.join(self.tmp, 'target.txt'), 0o644, 'keep')
        link = os.path.join(self.tmp, 'link.log')
        os.symlink(target, link)
        err = io.StringIO()
        with self.assertRaises(OSError), contextlib.redirect_stderr(err):
            LF.open_private(link, 'a', encoding='utf-8')
        self.assertIn(f'log file {link} is a symlink - remove it', err.getvalue())
        self.assertIn(f'Die Logdatei {link} ist ein Symlink', err.getvalue())
        self.assertIn('Link löschen', err.getvalue())
        self.assertEqual(mode(target), 0o644)
        with open(target, encoding='utf-8') as f:
            self.assertEqual(f.read(), 'keep')

    def test_handler_on_a_link_says_why_on_stderr(self):
        """ start with a link as log file: fail closed, but with a readable reason (headless start) """
        target = self.touch(os.path.join(self.tmp, 'target.txt'), 0o644)
        link = os.path.join(self.tmp, 'popt.log')
        os.symlink(target, link)
        err = io.StringIO()
        with self.assertRaises(OSError), contextlib.redirect_stderr(err):
            LF.PrivateRotatingFileHandler(link, maxBytes=100, backupCount=1, encoding='utf-8')
        self.assertIn('is a symlink - remove it', err.getvalue())

    def test_other_open_error_no_symlink_text(self):
        err = io.StringIO()
        with self.assertRaises(OSError), contextlib.redirect_stderr(err):
            LF.open_private(os.path.join(self.tmp, 'missing_dir', 'x.log'), 'a')
        self.assertEqual(err.getvalue(), '')

    def test_file_handler_owner_only(self):
        path = os.path.join(self.tmp, 'bbs.log')
        h = LF.PrivateFileHandler(path, mode='a', encoding='utf-8')
        self.addCleanup(h.close)
        h.emit(logging.makeLogRecord({'msg': 'line', 'levelno': logging.INFO, 'levelname': 'INFO'}))
        h.flush()
        self.assertEqual(mode(path), 0o600)

    def test_rotating_handler_owner_only_after_rollover(self):
        path = os.path.join(self.tmp, 'popt.log')
        h = LF.PrivateRotatingFileHandler(path, maxBytes=200, backupCount=2, encoding='utf-8')
        self.addCleanup(h.close)
        lg = logging.getLogger('test_log_files_rot')
        lg.propagate = False
        lg.addHandler(h)
        self.addCleanup(lg.removeHandler, h)
        for i in range(40):
            lg.warning('line %d %s', i, 'x' * 40)
        names = sorted(n for n in os.listdir(self.tmp) if n.startswith('popt.log'))
        self.assertEqual(names, ['popt.log', 'popt.log.1', 'popt.log.2'])
        for n in names:
            self.assertEqual(mode(os.path.join(self.tmp, n)), 0o600, n)

    def test_delay_handler_creates_owner_only_later(self):
        path = os.path.join(self.tmp, 'ft.log')
        h = LF.PrivateRotatingFileHandler(path, maxBytes=1000, backupCount=1, encoding='utf-8', delay=True)
        self.addCleanup(h.close)
        self.assertFalse(os.path.exists(path))
        h.emit(logging.makeLogRecord({'msg': 'x', 'levelno': logging.INFO, 'levelname': 'INFO'}))
        self.assertEqual(mode(path), 0o600)

    # ---------------------------------------------------------------- secure_log_dir (start)
    def test_creates_missing_folder_0700(self):
        self.assertEqual(LF.secure_log_dir(self.logs), 1)
        self.assertEqual(mode(self.logs), 0o700)

    def test_tightens_folder_files_and_sub_folder(self):
        os.mkdir(self.logs)
        os.chmod(self.logs, 0o775)
        a = self.touch(os.path.join(self.logs, 'popt261222-0351.log'), 0o664)
        b = self.touch(os.path.join(self.logs, 'bbs261222.log.1'), 0o644)
        ok = self.touch(os.path.join(self.logs, 'cmd.log'), 0o600)
        sub = os.path.join(self.logs, 'bundles')
        os.mkdir(sub)
        os.chmod(sub, 0o755)
        c = self.touch(os.path.join(sub, 'x.zip'), 0o644)
        self.assertEqual(LF.secure_log_dir(self.logs), 5)             # folder, a, b, sub, c
        self.assertEqual(mode(self.logs), 0o700)
        self.assertEqual(mode(sub), 0o700)
        for p in (a, b, ok, c):
            self.assertEqual(mode(p), 0o600, p)
        self.assertEqual(LF.secure_log_dir(self.logs), 0)             # second start: nothing to do

    def test_links_are_not_followed(self):
        os.mkdir(self.logs)
        outside = self.touch(os.path.join(self.tmp, 'outside.txt'), 0o644)
        outside_dir = os.path.join(self.tmp, 'outside_dir')
        os.mkdir(outside_dir)
        os.chmod(outside_dir, 0o755)
        os.symlink(outside, os.path.join(self.logs, 'evil.log'))
        os.symlink(outside_dir, os.path.join(self.logs, 'evil_dir'))
        LF.secure_log_dir(self.logs)
        self.assertEqual(mode(outside), 0o644)
        self.assertEqual(mode(outside_dir), 0o755)
        self.assertTrue(os.path.islink(os.path.join(self.logs, 'evil.log')))

    def test_linked_log_folder_keeps_target_mode_files_tightened(self):
        real = os.path.join(self.tmp, 'disk2_logs')
        os.mkdir(real)
        os.chmod(real, 0o755)
        f = self.touch(os.path.join(real, 'popt.log'), 0o644)
        os.symlink(real, self.logs)
        LF.secure_log_dir(self.logs)
        self.assertEqual(mode(real), 0o755)                           # the admin's place, not ours to change
        self.assertEqual(mode(f), 0o600)

    def test_fifo_does_not_block(self):
        os.mkdir(self.logs)
        fifo = os.path.join(self.logs, 'pipe.log')
        os.mkfifo(fifo, 0o644)
        LF.secure_log_dir(self.logs)                                  # returns, does not hang on the FIFO
        self.assertEqual(mode(fifo), 0o644)                           # only regular files are changed

    def test_never_raises(self):
        self.assertEqual(LF.secure_log_dir(''), 0)
        self.assertFalse(LF.secure_file(os.path.join(self.tmp, 'missing.log')))


@unittest.skipUnless(POSIX, 'file modes are POSIX only')
class LoggerConfigUsesPrivateHandlers(unittest.TestCase):
    def test_all_file_handlers_of_logger_config(self):
        from cfg import logger_config as lc
        lc.setup_logging('test')                                      # CONFIG-86: the handlers below exist
        self.assertIsNotNone(lc.main_log_handler)
        for name in ('main_log_handler', 'fileHandler', 'fileHandler_bbs', 'fileHandler_prp_admin',
                     'fileHandler_cmd', 'fileHandler_ft', 'fileHandler_netrom', 'fileHandler_aprs_bln'):
            h = getattr(lc, name, None)
            if h is None:
                continue                                              # optional handler not built in this setup
            self.assertIsInstance(h, LF._PrivateOpen, name)

    def test_other_log_writers_use_private_open(self):
        """ every module that writes into data/logs: no plain open()/FileHandler for its log file """
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        for rel in ('core/diag/station_dump.py', 'core/diag/station_debug.py',
                    'core/routing/debug_log.py', 'core/routing/debug_bundle.py', 'core/statistics/audit_export.py',
                    'gui/guiMain/tasker_profile.py'):
            with open(os.path.join(root, rel), encoding='utf-8') as f:
                src = f.read()
            self.assertIn('cfg.log_files import', src, rel)
            self.assertNotIn('logging.handlers.RotatingFileHandler(', src, rel)


if __name__ == '__main__':
    unittest.main()
