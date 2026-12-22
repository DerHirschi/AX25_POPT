"""
PRIO 60 S9 / D1 (rule SECURITY>CORE-11): the files of a file pipe lie in data/pipe/<id>/.
Relative names go there; old absolute paths outside data/ still work with one WARNING per pipe and start;
anything else under data/, '..', NUL, a symlink out of the folder and a bad pipe id are refused without
touching a file. Files are opened with O_NOFOLLOW (where the system has it), new RX files 0600.
"""
import os
import stat
import tempfile
import unittest
from unittest import mock

from core.pipe import paths
from core.pipe.backends import file_dev
from core.pipe.backends.file_dev import FileBackend
from core.pipe.paths import PipePathError, resolve
from core.pipe.runtime import make_backend, pipe_dir_id
from fnc.path_fnc import inside
from tests.log_assert import assert_no_logs

PID = '1-MD1ABC'
POSIX = os.name == 'posix'


class _Tmp(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = os.path.realpath(tmp.name)
        self.data = os.path.join(self.root, 'data') + os.sep
        os.makedirs(self.data)
        self.base = os.path.join(self.data, 'pipe', PID)
        self.outside = os.path.join(self.root, 'elsewhere')
        os.makedirs(self.outside)
        cwd = os.getcwd()
        os.chdir(self.root)                                  # PoPT folder = the temp root
        self.addCleanup(os.chdir, cwd)
        p = mock.patch.object(file_dev, '_OLD_WARNED', set())
        p.start()
        self.addCleanup(p.stop)

    def backend(self, tx='', rx='', pipe_id=PID, **kw):
        be = FileBackend(tx_path=tx, rx_path=rx, poll_s=0.5, pipe_id=pipe_id, data_path=self.data, **kw)
        be.open()
        return be


class TestInside(_Tmp):
    def test_basic(self):
        self.assertTrue(inside(self.data, os.path.join(self.data, 'pipe', 'x')))
        self.assertTrue(inside(self.data, self.data))
        self.assertFalse(inside(self.data, self.outside))
        self.assertFalse(inside(self.data, os.path.join(self.data, '..', 'elsewhere')))
        self.assertFalse(inside(self.data, ''))
        self.assertFalse(inside(self.data, self.data + 'a\0b'))
        self.assertFalse(inside('', self.data))

    @unittest.skipUnless(POSIX, 'symlinks')
    def test_symlink_out_is_out(self):
        os.makedirs(self.base)
        link = os.path.join(self.base, 'out')
        os.symlink(self.outside, link)
        self.assertFalse(inside(self.base, os.path.join(link, 'f')))


class TestResolve(_Tmp):
    def test_relative_goes_into_the_pipe_folder(self):
        self.assertEqual(resolve('tx.txt', PID, self.data), (os.path.join(self.base, 'tx.txt'), False))
        self.assertEqual(resolve('in/rx.txt', PID, self.data), (os.path.join(self.base, 'in/rx.txt'), False))

    def test_written_from_the_popt_folder(self):
        path, old = resolve(f'data/pipe/{PID}/tx.txt', PID, self.data)
        self.assertEqual((path, old), (os.path.join(self.base, 'tx.txt'), False))

    def test_dotdot_refused(self):
        for bad in ('../x', 'a/../../x', f'{self.base}/../other/x', '..'):
            with self.assertRaises(PipePathError, msg=bad):
                resolve(bad, PID, self.data)

    def test_nul_refused(self):
        with self.assertRaises(PipePathError):
            resolve('a\0b', PID, self.data)

    def test_absolute_outside_data_is_old(self):
        path = os.path.join(self.outside, 'tx.txt')
        self.assertEqual(resolve(path, PID, self.data), (path, True))

    def test_absolute_in_the_pipe_folder(self):
        path = os.path.join(self.base, 'rx.txt')
        self.assertEqual(resolve(path, PID, self.data), (path, False))

    def test_data_files_refused(self):
        for bad in (os.path.join(self.data, 'popt_cfg.popt'), os.path.join(self.data, 'security', 'bans'),
                    os.path.join(self.data, 'pipe', 'OTHER-ID', 'tx.txt'), 'data/popt_cfg.popt'):
            with self.assertRaises(PipePathError, msg=bad):
                resolve(bad, PID, self.data)

    def test_old_relative_file_in_popt_folder(self):
        with open(os.path.join(self.root, 'old_tx.txt'), 'w') as f:
            f.write('x')
        self.assertEqual(resolve('old_tx.txt', PID, self.data), (os.path.join(self.root, 'old_tx.txt'), True))

    def test_bad_pipe_ids(self):
        for bad in ('a/b', '../x', '', 'a b', None, 'x' * 65, '1-MD1ABC\0'):
            with self.assertRaises(PipePathError, msg=repr(bad)):
                resolve('tx.txt', bad, self.data)

    @unittest.skipUnless(POSIX, 'symlinks')
    def test_symlink_folder_out_refused(self):
        os.makedirs(self.base)
        os.symlink(self.outside, os.path.join(self.base, 'out'))
        with self.assertRaises(PipePathError):
            resolve('out/rx.txt', PID, self.data)

    @unittest.skipUnless(POSIX, 'symlinks')
    def test_symlink_outside_into_data_refused(self):
        link = os.path.join(self.outside, 'cfg')
        os.symlink(os.path.join(self.data, 'popt_cfg.popt'), link)
        with self.assertRaises(PipePathError):
            resolve(link, PID, self.data)


class TestBackend(_Tmp):
    def test_relative_rx_made_in_folder_0600_0700(self):
        be = self.backend(rx='rx.txt')
        self.assertEqual(be.state, 'up')
        self.assertEqual(be.write(b'hello'), 5)
        path = os.path.join(self.base, 'rx.txt')
        with open(path, 'rb') as f:
            self.assertEqual(f.read(), b'hello')
        if POSIX:
            self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)
            self.assertEqual(stat.S_IMODE(os.stat(self.base).st_mode) & 0o077, 0)

    def test_tx_from_the_folder(self):
        be = self.backend(tx='tx.txt')
        with open(os.path.join(self.base, 'tx.txt'), 'wb') as f:
            f.write(b'data')
        be.tick(now=100.0)
        self.assertEqual(be.read(100), b'data')

    def test_refused_touches_nothing(self):
        cfg_file = os.path.join(self.data, 'popt_cfg.popt')
        with open(cfg_file, 'wb') as f:
            f.write(b'CFG')
        with self.assertLogs(file_dev.logger, 'ERROR') as cm:
            be = self.backend(tx=cfg_file, rx=cfg_file)
        self.assertEqual(be.state, 'error')
        self.assertIn('refused', be.last_error)
        self.assertNotIn(cfg_file, cm.output[0])            # the reason, not the path
        be.tick(now=100.0)
        self.assertEqual(be.read(100), b'')
        self.assertEqual(be.write(b'XX'), 0)
        with open(cfg_file, 'rb') as f:
            self.assertEqual(f.read(), b'CFG')
        self.assertFalse(os.path.exists(cfg_file + file_dev.WORK_SUFFIX))

    def test_old_absolute_works_with_one_warning(self):
        rx = os.path.join(self.outside, 'rx.txt')
        with self.assertLogs(file_dev.logger, 'WARNING') as cm:
            be = self.backend(rx=rx)
            be.close()
            be.open()                                       # reconnect: no second line
        self.assertEqual(len([m for m in cm.output if 'outside data/pipe' in m]), 1)
        self.assertEqual(be.write(b'ab'), 2)
        if POSIX:
            self.assertEqual(stat.S_IMODE(os.stat(rx).st_mode), 0o600)

    def test_old_absolute_keeps_size_limit(self):
        rx = os.path.join(self.outside, 'rx.txt')
        with mock.patch.object(file_dev.logger, 'warning'):
            be = self.backend(rx=rx, rx_max_bytes=3)
        self.assertEqual(be.write(b'abcdef'), 3)
        self.assertEqual(be.state, 'error')

    @unittest.skipUnless(POSIX and paths.O_NOFOLLOW, 'O_NOFOLLOW')
    def test_rx_symlink_swapped_after_open_not_followed(self):
        be = self.backend(rx='rx.txt')
        target = os.path.join(self.outside, 'victim')
        with open(target, 'wb') as f:
            f.write(b'KEEP')
        os.symlink(target, os.path.join(self.base, 'rx.txt'))  # swapped in between check and write
        self.assertEqual(be.write(b'EVIL'), 0)
        self.assertEqual(be.state, 'error')
        with open(target, 'rb') as f:
            self.assertEqual(f.read(), b'KEEP')

    @unittest.skipUnless(POSIX and paths.O_NOFOLLOW, 'O_NOFOLLOW')
    def test_tx_symlink_not_read(self):
        be = self.backend(tx='tx.txt')
        secret = os.path.join(self.outside, 'secret')
        with open(secret, 'wb') as f:
            f.write(b'SECRET')
        os.symlink(secret, os.path.join(self.base, 'tx.txt'))
        be.tick(now=100.0)
        self.assertEqual(be.read(100), b'')
        self.assertEqual(be.state, 'error')

    @unittest.skipUnless(POSIX, 'symlinks')
    def test_folder_swapped_for_symlink_after_open(self):
        be = self.backend(rx='in/rx.txt')
        sub = os.path.join(self.base, 'in')
        os.rmdir(sub)
        os.symlink(self.outside, sub)
        self.assertEqual(be.write(b'x'), 0)
        self.assertFalse(os.path.exists(os.path.join(self.outside, 'rx.txt')))

    def test_bad_pipe_id_refused(self):
        with self.assertLogs(file_dev.logger, 'ERROR'):
            be = self.backend(rx='rx.txt', pipe_id='../x')
        self.assertEqual(be.state, 'error')
        self.assertEqual(be.write(b'x'), 0)

    def test_no_own_call_clear_reason(self):
        with self.assertLogs(file_dev.logger, 'ERROR') as cm:
            be = self.backend(rx='rx.txt', pipe_id='')
        self.assertIn('own call missing', be.last_error)
        self.assertIn('own call missing', cm.output[0])

    @unittest.skipUnless(POSIX, 'symlinks')
    def test_old_folder_swapped_into_data_refused(self):
        old_dir = os.path.join(self.outside, 'old')
        os.makedirs(old_dir)
        with mock.patch.object(file_dev.logger, 'warning'):
            be = self.backend(rx=os.path.join(old_dir, 'rx.txt'))
        os.rmdir(old_dir)
        os.symlink(self.data, old_dir)                      # now leads into data/
        self.assertEqual(be.write(b'x'), 0)
        self.assertFalse(os.path.exists(os.path.join(self.data, 'rx.txt')))

    def test_without_pipe_id_as_given(self):
        rx = os.path.join(self.outside, 'rx.txt')
        with assert_no_logs(self, file_dev.logger, 'WARNING'):
            be = FileBackend(rx_path=rx)
            be.open()
        self.assertEqual(be.write(b'x'), 1)


class TestRuntime(unittest.TestCase):
    def test_pipe_dir_id(self):
        self.assertEqual(pipe_dir_id({'pipe_parm_port': 1, 'pipe_parm_own_call': 'MD1ABC'}), '1-MD1ABC')
        self.assertEqual(pipe_dir_id({'pipe_parm_own_call': 'MD1ABC-2'}), '-1-MD1ABC-2')
        self.assertEqual(pipe_dir_id({}), '')

    def test_make_backend_gives_the_id(self):
        be = make_backend({'pipe_parm_backend': 'file', 'pipe_parm_port': 0, 'pipe_parm_own_call': 'MD2XYZ',
                           'pipe_parm_pipe_rx': 'rx.txt'})
        self.assertEqual(be.pipe_id, '0-MD2XYZ')


if __name__ == '__main__':
    unittest.main()
