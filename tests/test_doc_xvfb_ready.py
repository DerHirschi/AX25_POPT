"""
TestBBS X1/X2 (R43/R44): doc/Scripts/popt_xvfb_ready.py, the ExecStartPost of popt-xvfb.service.
- ready only when the display socket (abstract @/tmp/.X11-unix/X<n>) is an open file of MAINPID;
- a foreign holder of the name (same name, other process) is not ready -> message after the wait;
- an ended process, or one whose files cannot be read any more (dying, X2), -> 'ended', never a traceback;
- wrong call / no MAINPID -> 2; the unit calls the script and has no inline python any more.
Linux only (/proc, abstract sockets). Display numbers far above real ones.
"""
import importlib.util
import os
import socket
import subprocess
import sys
import unittest
from unittest import mock

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(REPO, 'doc', 'Scripts', 'popt_xvfb_ready.py')
UNIT = os.path.join(REPO, 'doc', 'Scripts', 'popt-xvfb.service')


def _load():
    spec = importlib.util.spec_from_file_location('popt_xvfb_ready', SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


xr = _load()
LINUX = sys.platform.startswith('linux') and os.path.exists('/proc/net/unix')


def _display():
    return 9000 + os.getpid() % 900          # not a real X display, one per test process


@unittest.skipUnless(LINUX, 'Linux /proc')
class TestWaitReady(unittest.TestCase):
    def setUp(self):
        self.display = _display()

    def _listen(self):
        s = socket.socket(socket.AF_UNIX)
        s.bind('\0/tmp/.X11-unix/X%d' % self.display)
        s.listen(1)
        self.addCleanup(s.close)
        return s

    def test_own_socket_ready(self):
        self._listen()
        self.assertEqual(xr.wait_ready(self.display, str(os.getpid()), wait_s=1), '')

    def test_socket_of_another_process_not_ready(self):
        self._listen()                         # held by this process ...
        child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)'])
        self.addCleanup(child.wait)
        self.addCleanup(child.kill)
        msg = xr.wait_ready(self.display, str(child.pid), wait_s=0.3, poll=0.05)   # ... not by the child
        self.assertEqual(msg, f'PoPT: Xvfb did not open display :{self.display} within 0.3 s')

    def test_ended_process(self):
        child = subprocess.Popen([sys.executable, '-c', 'pass'])
        child.wait()
        self.assertEqual(xr.wait_ready(self.display, str(child.pid), wait_s=1),
                         f'PoPT: Xvfb :{self.display} ended (display taken?)')

    def test_files_not_readable_any_more_is_ended(self):
        """ X2: the dying Xvfb - /proc/<pid>/fd gives PermissionError: message, no traceback """
        with mock.patch.object(xr.os, 'listdir', side_effect=PermissionError(13, 'Permission denied')):
            self.assertIn('ended (display taken?)', xr.wait_ready(self.display, str(os.getpid()), wait_s=1))

    def test_fd_closed_while_reading(self):
        self._listen()
        real = os.readlink
        calls = []

        def readlink(path):
            if not calls:
                calls.append(path)
                raise FileNotFoundError(path)  # the first fd went away between listdir and readlink
            return real(path)
        with mock.patch.object(xr.os, 'readlink', readlink):
            self.assertEqual(xr.wait_ready(self.display, str(os.getpid()), wait_s=1), '')

    def test_net_unix_not_readable(self):
        self.assertEqual(xr.socket_inodes('@x', net_unix='/nonexistent/net/unix'), set())


class TestMain(unittest.TestCase):
    def test_wrong_call(self):
        for argv in ([], ['x'], ['-1'], ['42', 'y'], ['42', '1', '2']):
            with mock.patch('sys.stderr'):
                self.assertEqual(xr.main(argv, environ={'MAINPID': '1'}), 2, argv)

    def test_no_mainpid(self):
        with mock.patch('sys.stderr'):
            self.assertEqual(xr.main(['42'], environ={}), 2)

    def test_message_and_rc(self):
        with mock.patch.object(xr, 'wait_ready', return_value='PoPT: Xvfb :42 ended (display taken?)'), \
                mock.patch('sys.stderr') as err:
            self.assertEqual(xr.main(['42', '1'], environ={'MAINPID': '123'}), 1)
        self.assertIn('ended', ''.join(c.args[0] for c in err.write.call_args_list))
        with mock.patch.object(xr, 'wait_ready', return_value=''):
            self.assertEqual(xr.main(['42'], environ={'MAINPID': '123'}), 0)

    @unittest.skipUnless(LINUX, 'Linux /proc')
    def test_as_program(self):
        env = dict(os.environ, MAINPID='999999999')
        res = subprocess.run([sys.executable, SCRIPT, str(_display()), '0.2'], env=env,
                             capture_output=True, text=True, timeout=30)
        self.assertEqual(res.returncode, 1)
        self.assertIn('ended (display taken?)', res.stderr)
        self.assertNotIn('Traceback', res.stderr)


class TestUnit(unittest.TestCase):
    def test_unit_calls_the_script(self):
        with open(UNIT, encoding='utf-8') as f:
            text = f.read()
        lines = [ln for ln in text.splitlines() if ln.startswith('ExecStartPost=')]
        self.assertEqual(lines, ['ExecStartPost=/opt/popt/venv/bin/python /opt/popt/doc/Scripts/popt_xvfb_ready.py 42'])
        self.assertIn('ExecStart=/usr/bin/Xvfb :42 ', text)
        self.assertNotIn(' -c ', text)


if __name__ == '__main__':
    unittest.main()
