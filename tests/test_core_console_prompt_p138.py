"""
PRIO 138 (B7): console prompt of a core without GUI - [B] quit, [G] start GUI, [S] status, --no-prompt,
desktop detection, console log level while the prompt runs.
"""
import io
import logging
import os
import sys
import threading
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core import console_prompt as cp           # noqa: E402
from core.headless import ShutdownRequest, run_core     # noqa: E402


class _Tty(io.StringIO):
    def __init__(self, tty=True):
        super().__init__()
        self._tty = tty

    def isatty(self):
        return self._tty


def _shutdown():
    return ShutdownRequest(exit_fnc=lambda code: None)


def _prompt(answers, **kw):
    it = iter(answers)

    def inp(_text):
        try:
            return next(it)
        except StopIteration:
            raise EOFError

    out = []
    kw.setdefault('desktop', True)
    kw.setdefault('loggers', ())
    sd = kw.pop('shutdown', None) or _shutdown()
    return cp.ConsolePrompt(sd, inp=inp, out=out.append, **kw), sd, out


class TestDesktop(unittest.TestCase):
    def test_linux_display(self):
        self.assertTrue(cp.has_desktop({'DISPLAY': ':0'}, 'linux'))
        self.assertTrue(cp.has_desktop({'WAYLAND_DISPLAY': 'wayland-0'}, 'linux'))
        self.assertFalse(cp.has_desktop({}, 'linux'))
        self.assertFalse(cp.has_desktop({'DISPLAY': ''}, 'linux'))

    def test_macos_ssh(self):
        self.assertTrue(cp.has_desktop({}, 'darwin'))
        self.assertFalse(cp.has_desktop({'SSH_CONNECTION': '192.0.2.1 50000 192.0.2.2 22'}, 'darwin'))

    def test_windows_service_and_ssh(self):
        self.assertFalse(cp.has_desktop({'SESSIONNAME': 'Services'}, 'win32'))
        self.assertFalse(cp.has_desktop({'SSH_CLIENT': '192.0.2.1 50000 22'}, 'win32'))


class TestAllowed(unittest.TestCase):
    def test_tty_only(self):
        self.assertTrue(cp.prompt_allowed(False, _Tty(), _Tty()))
        self.assertFalse(cp.prompt_allowed(False, _Tty(False), _Tty()))
        self.assertFalse(cp.prompt_allowed(False, _Tty(), _Tty(False)))
        with mock.patch.object(cp.sys, 'stdin', None):     # None = sys.stdin; a console window (Windows) is a tty
            self.assertFalse(cp.prompt_allowed(False, None, _Tty()))

    def test_no_prompt(self):
        self.assertFalse(cp.prompt_allowed(True, _Tty(), _Tty()))

    def test_parse_arg(self):
        import PoPT
        self.assertTrue(PoPT.parse_args(['--nogui', '--no-prompt']).no_prompt)
        self.assertFalse(PoPT.parse_args(['--nogui']).no_prompt)

    def test_restart_keeps_no_prompt(self):
        from core import restart
        self.assertIn('--no-prompt', restart.RESTART_KEEP)


class TestAnswers(unittest.TestCase):
    def test_quit_asks_first(self):
        p, sd, out = _prompt(['n'])
        p.handle('b')
        self.assertFalse(sd.is_set())
        self.assertIn("Not stopped.", out)
        p, sd, _out = _prompt(['j'])
        p.handle('B')
        self.assertTrue(sd.is_set())
        self.assertEqual(sd.reason, 'console prompt')

    def test_quit_eof_does_not_stop(self):
        p, sd, _out = _prompt([])
        p.handle('b')
        self.assertFalse(sd.is_set())

    def test_status(self):
        p, _sd, out = _prompt([], status=lambda: 'up 1 min')
        p.handle('s')
        self.assertEqual(out, ['up 1 min'])

    def test_status_error_keeps_prompt(self):
        def bad():
            raise RuntimeError('x')
        p, _sd, out = _prompt([], status=bad)
        with self.assertLogs('', level='WARNING'):
            p.handle('s')
        self.assertTrue(out)

    def test_gui_hidden_without_desktop(self):
        started = []
        p, _sd, out = _prompt([], gui_start=lambda: started.append(1), desktop=False)
        self.assertNotIn('[G]', p.prompt_text())
        p.handle('g')
        self.assertEqual(started, [])
        self.assertTrue(out)

    def test_gui_hidden_without_starter(self):
        p, _sd, _out = _prompt([], gui_start=None, desktop=True)
        self.assertNotIn('[G]', p.prompt_text())

    def test_gui_offered(self):
        started = []
        p, _sd, _out = _prompt([], gui_start=lambda: started.append(1), desktop=True)
        self.assertIn('[G]', p.prompt_text())
        p.handle('g')
        self.assertEqual(started, [1])

    def test_unknown(self):
        p, sd, out = _prompt([])
        p.handle('x')
        self.assertFalse(sd.is_set())
        self.assertEqual(out, ["Unknown answer."])


class TestLoop(unittest.TestCase):
    def test_console_level_and_back(self):
        lg = logging.getLogger('p138_test')
        h = logging.StreamHandler(io.StringIO())
        h.setLevel(logging.DEBUG)
        fh = logging.FileHandler(os.devnull)
        fh.setLevel(logging.DEBUG)
        lg.addHandler(h)
        lg.addHandler(fh)
        try:
            gate = threading.Event()

            def inp(_t):
                gate.wait(2)
                raise EOFError
            p = cp.ConsolePrompt(_shutdown(), inp=inp, out=lambda t: None, desktop=False, loggers=(lg,))
            p.start()
            self.assertEqual(h.level, logging.WARNING)
            self.assertEqual(fh.level, logging.DEBUG)      # the log file keeps everything
            p.stop()
            gate.set()
            self.assertEqual(h.level, logging.DEBUG)
        finally:
            lg.removeHandler(h)
            lg.removeHandler(fh)
            fh.close()

    def test_run_core_quit_over_prompt(self):
        class Core:
            is_running = True
            closed = False

            def close_popt(self):
                Core.closed = True
        sd = _shutdown()
        answers = iter(['b', 'y'])
        p = cp.ConsolePrompt(sd, inp=lambda _t: next(answers), out=lambda t: None, desktop=False, loggers=())
        run_core(Core(), sd, poll=0.05, prompt=p)
        self.assertTrue(Core.closed)
        self.assertTrue(sd.done.is_set())
        self.assertEqual(sd.reason, 'console prompt')


if __name__ == '__main__':
    unittest.main()
