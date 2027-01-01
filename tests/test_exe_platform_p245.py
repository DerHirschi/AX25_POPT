"""
Exe build (Cleanup part 3, KOORDINATION>CORE-27):
P2 requirements.txt installable on Python 3.8 (Pillow with environment markers),
P4 the frozen exe works in its own folder (visible message if it cannot write there),
P5 is_windows() was True on macOS ('darwin' contains 'win').
"""
import io
import os
import re
import shutil
import signal
import stat
import subprocess
import tempfile
import unittest
from contextlib import redirect_stderr
from unittest import mock

from core import frozen_workdir as fw
from fnc import os_fnc

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class TestP5IsWindows(unittest.TestCase):
    def test_platforms(self):
        for plat, want in (('win32', True), ('darwin', False), ('linux', False), ('cygwin', False)):
            with mock.patch.object(os_fnc.sys, 'platform', plat):
                self.assertIs(os_fnc.is_windows(), want, plat)

    def test_headless_signals_on_macos(self):
        # before: macOS took the Windows branch (SIGBREAK, console handler via ctypes.windll) and had no SIGHUP
        from core import headless
        req = headless.ShutdownRequest()
        installed = []
        # a Windows test computer has no signal.SIGHUP: the macOS one is played there (create=True)
        hup = getattr(signal, 'SIGHUP', 1)
        with mock.patch.object(os_fnc.sys, 'platform', 'darwin'), \
                mock.patch.object(headless.signal, 'SIGHUP', hup, create=True), \
                mock.patch.object(headless.signal, 'signal', side_effect=lambda s, h: installed.append(s)), \
                mock.patch.object(headless.ShutdownRequest, '_install_win_ctrl_handler') as win:
            req.install()
        self.assertIn(hup, installed)
        win.assert_not_called()


class TestP4ExeFolder(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='popt_exe_')
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.exe = os.path.join(self.tmp, 'PoPT.exe')

    def test_script_start_unchanged(self):
        chdir = mock.Mock()
        self.assertEqual(fw.enter_exe_folder(frozen=False, chdir=chdir), '')
        chdir.assert_not_called()
        self.assertEqual(fw.exe_folder(frozen=False), '')

    def test_frozen_goes_to_its_folder(self):
        chdir = mock.Mock()
        self.assertEqual(fw.enter_exe_folder(frozen=True, executable=self.exe, chdir=chdir), '')
        chdir.assert_called_once_with(self.tmp)
        self.assertEqual(os.listdir(self.tmp), [])              # the write probe is gone again

    def test_folder_not_writable_gives_message(self):
        if hasattr(os, 'geteuid') and os.geteuid() == 0:
            self.skipTest('root can write anywhere')
        if os.name == 'nt':
            # Windows: chmod does not stop writing into a folder, an ACL does (like C:\\Program Files for a user):
            # deny the own user the write right, the real write probe of enter_exe_folder must see it
            user = os.environ.get('USERNAME', '')
            res = subprocess.run(['icacls', self.tmp, '/deny', f'{user}:(OI)(CI)(W)'], capture_output=True)
            if not user or res.returncode != 0:
                self.skipTest(f'icacls deny failed: {res.returncode}')
            self.addCleanup(subprocess.run, ['icacls', self.tmp, '/remove:d', user], capture_output=True)
        else:
            os.chmod(self.tmp, stat.S_IRUSR | stat.S_IXUSR)
            self.addCleanup(os.chmod, self.tmp, stat.S_IRWXU)
        text = fw.enter_exe_folder(frozen=True, executable=self.exe, chdir=mock.Mock())
        self.assertIn(self.tmp, text)
        self.assertIn('PermissionError', text)
        self.assertIn('Schreibrechte', text)
        self.assertIn('write access', text)

    def test_chdir_error_gives_message(self):
        text = fw.enter_exe_folder(frozen=True, executable=self.exe, chdir=mock.Mock(side_effect=OSError('gone')))
        self.assertIn('gone', text)

    def test_show_and_exit_without_display(self):
        err = io.StringIO()
        with redirect_stderr(err), mock.patch('tkinter.Tk', side_effect=RuntimeError('no display')), \
                self.assertRaises(SystemExit) as cm:
            fw.show_and_exit('TEXT')
        self.assertEqual(cm.exception.code, 2)
        self.assertIn('TEXT', err.getvalue())

    def test_popt_enters_before_the_first_cfg_import(self):
        with open(os.path.join(ROOT, 'PoPT.py'), encoding='utf-8') as f:
            src = f.read()
        first_cfg = re.search(r'^from (cfg|fnc|core\.(?!frozen_workdir))', src, re.M).start()
        self.assertLess(src.index('_WORKDIR_ERROR = enter_exe_folder()'), first_cfg)

    def test_frozen_workdir_needs_no_popt_module(self):
        with open(fw.__file__, encoding='utf-8') as f:
            src = f.read()
        imports = re.findall(r'^(?:from|import) (\w+)', src, re.M)
        self.assertEqual(sorted(set(imports)), ['os', 'sys'])


class TestP2Requirements(unittest.TestCase):
    def setUp(self):
        with open(os.path.join(ROOT, 'requirements.txt'), encoding='utf-8') as f:
            self.lines = [ln.strip() for ln in f if ln.strip() and not ln.lstrip().startswith('#')]

    def test_pillow_by_python_version(self):
        pillow = sorted(ln for ln in self.lines if ln.lower().startswith('pillow'))
        self.assertEqual(pillow, ['pillow>=10.4.0; python_version < "3.10"',
                                  'pillow>=12.1.1; python_version >= "3.10"'])

    def test_markers_cover_every_python(self):
        try:
            from packaging.markers import Marker
        except ImportError:
            self.skipTest('packaging not installed')
        marks = [Marker(ln.split(';', 1)[1]) for ln in self.lines if ln.lower().startswith('pillow')]
        for ver in ('3.8', '3.9', '3.10', '3.12', '3.14'):
            self.assertEqual(sum(m.evaluate({'python_version': ver}) for m in marks), 1, ver)

    def test_header_says_38(self):
        with open(os.path.join(ROOT, 'requirements.txt'), encoding='utf-8') as f:
            self.assertIn('Python 3.8 or higher (3.10+ recommended)', f.readline())

    def test_no_pin_above_what_38_can_install(self):
        # lower bounds known to have a 3.8 release (PyPI requires_python, 22.12.2026)
        ok38 = {'pyserial~=3.4', 'aprslib~=0.7.2', 'matplotlib>=3.7.1', 'networkx~=3.1', 'tkintermapview~=1.29',
                'requests>=2.32.3', 'pillow>=10.4.0; python_version < "3.10"',
                'pillow>=12.1.1; python_version >= "3.10"'}
        self.assertEqual(set(self.lines) - ok38, set(), 'new pin: check that it installs on Python 3.8')


if __name__ == '__main__':
    unittest.main()
