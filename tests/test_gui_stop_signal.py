"""
SIGTERM / SIGHUP / SIGINT with GUI (KOORDINATION>PLAN-HEADLESS-14): PoPT closes like 'close window', without a
question, and saves its data (systemctl stop, reboot, logoff). Before, only --nogui caught the signals and a GUI
PoPT ended at once, losing everything since the last periodic save.

Unit part: the request object, the GUI check and the tasker hook (no Tk). End-to-end part: a real PoPT with GUI
(needs a display, e.g. xvfb-run) in a temp directory, station MD1ABC, no ports; a signal after the start.
"""
import glob
import os
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from types import SimpleNamespace

from core.headless import ShutdownRequest
from tests.display_ok import display_ok


def _repo():
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


REPO = _repo()
MAIN = 'import sys, PoPT\nsys.exit(PoPT.main(sys.argv[1:]))\n'
START_LINE = 'GUI-Main: Start Tasker'


class TestShutdownRequestTag(unittest.TestCase):

    def test_gui_tag_in_the_log(self):
        req = ShutdownRequest(exit_fnc=lambda code: None, tag='GUI')
        with self.assertLogs('PoPT', 'INFO') as logs:
            req.request('SIGTERM')
        self.assertTrue(req.is_set())
        self.assertIn('GUI: stop requested (SIGTERM), closing PoPT', '\n'.join(logs.output))

    def test_default_tag_unchanged(self):
        req = ShutdownRequest(exit_fnc=lambda code: None)
        with self.assertLogs('PoPT', 'INFO') as logs:
            req.request('SIGHUP')
        self.assertIn('Headless: stop requested (SIGHUP)', '\n'.join(logs.output))

    def test_second_signal_exits_at_once(self):
        codes = []
        req = ShutdownRequest(exit_fnc=codes.append, tag='GUI')
        with self.assertLogs('PoPT', 'INFO'):
            req.request('SIGTERM')
            req.request('SIGTERM')
        self.assertEqual(codes, [1])


class TestGuiCheck(unittest.TestCase):
    """ PoPT_GUI_Main.check_stop_request on a stand-in (no Tk) """

    def _gui(self, req, quit_=False):
        from gui.guiMain.guiMain import PoPT_GUI_Main
        calls = []
        gui = SimpleNamespace(_stop_request=req, _quit=quit_, _logTag='GUI-Main: ',
                              _destroy_win=lambda: calls.append('destroy'))
        return (lambda: PoPT_GUI_Main.check_stop_request(gui)), calls

    def test_no_request_object(self):
        check, calls = self._gui(None)
        self.assertFalse(check())
        self.assertEqual(calls, [])

    def test_not_requested(self):
        check, calls = self._gui(ShutdownRequest(exit_fnc=lambda c: None))
        self.assertFalse(check())
        self.assertEqual(calls, [])

    def test_requested_closes_without_asking(self):
        req = ShutdownRequest(exit_fnc=lambda c: None, tag='GUI')
        with self.assertLogs('PoPT', 'INFO'):
            req.request('SIGTERM')
        check, calls = self._gui(req)
        with self.assertLogs('PoPT', 'INFO') as logs:
            self.assertTrue(check())
        self.assertEqual(calls, ['destroy'])
        self.assertIn('closing PoPT without asking', '\n'.join(logs.output))

    def test_already_closing(self):
        req = ShutdownRequest(exit_fnc=lambda c: None)
        req.event.set()
        check, calls = self._gui(req, quit_=True)
        self.assertFalse(check())
        self.assertEqual(calls, [])


class TestTaskerHook(unittest.TestCase):
    """ the GUI tasker asks the root at the start of a round, only while not quitting """

    def _tasker(self, quit_):
        from gui.guiMain.guiMain_Tasker import GuiTasker
        asked = []
        tasker = GuiTasker.__new__(GuiTasker)
        tasker.quit = quit_
        tasker._gui_root = SimpleNamespace(check_stop_request=lambda: asked.append(1) or False)
        tasker._win_gc_tasker = tasker._tk_gc_tick = lambda: None
        tasker._tasker_quit = lambda: True
        tasker._tasker_prio = lambda: None
        tasker._tasker_025_sec = tasker._tasker_1_sec = tasker._tasker_5_sec = lambda: False
        tasker._tasker_queue = lambda t: False
        tasker._profiler = None
        return tasker, asked

    def test_asked_each_round(self):
        tasker, asked = self._tasker(False)
        tasker._tasker_loop()
        self.assertEqual(asked, [1])

    def test_not_asked_while_quitting(self):
        tasker, asked = self._tasker(True)
        self.assertIsNone(tasker._tasker_loop())
        self.assertEqual(asked, [])


def _env():
    env = dict(os.environ, PYTHONPATH=REPO, PYTHONDONTWRITEBYTECODE='1', POPT_LOG_LEVEL='INFO')
    env.pop('POPT_NOGUI', None)
    return env


def _install(tmp):
    """ tmp looks like an installation: program files and the versioned data/help, image, sound linked from the
    repo (paths are relative to the working directory); data/ itself stays the temp one """
    for name in os.listdir(REPO):
        if name in ('data', 'tests', '.git') or name.startswith('.'):
            continue
        os.symlink(os.path.join(REPO, name), os.path.join(tmp, name))
    os.makedirs(os.path.join(tmp, 'data'))
    for name in ('help', 'image', 'sound'):
        src = os.path.join(REPO, 'data', name)
        if os.path.isdir(src):
            os.symlink(src, os.path.join(tmp, 'data', name))


def _log(tmp):
    text = ''
    for path in sorted(glob.glob(os.path.join(tmp, 'data', 'logs', 'popt*.log*'))):
        with open(path, encoding='utf-8', errors='replace') as f:
            text += f.read()
    return text


@unittest.skipUnless(sys.platform.startswith('linux'), 'POSIX signals, Linux test hosts')
@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class TestRealGuiStops(unittest.TestCase):

    def _run(self, sig):
        with tempfile.TemporaryDirectory() as tmp:
            _install(tmp)
            env = _env()
            # setup together with a console tool: the tool ends PoPT (setup alone starts it headless)
            setup = subprocess.run([sys.executable, '-c', MAIN, '--nogui', '--setup', '--call', 'MD1ABC',
                                    '--lang', 'EN', '--notify', 'off'], cwd=tmp, env=dict(env, DISPLAY=''),
                                   stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=120)
            self.assertEqual(setup.returncode, 0, setup.stdout[-2000:] + setup.stderr[-2000:])
            cfg = os.path.join(tmp, 'data', 'popt_cfg.popt')
            proc = subprocess.Popen([sys.executable, '-c', MAIN], cwd=tmp, env=env, stdin=subprocess.DEVNULL,
                                    stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
            try:
                t0 = time.monotonic()
                while START_LINE not in _log(tmp):
                    self.assertIsNone(proc.poll(), f'PoPT ended early (rc {proc.returncode})')
                    self.assertLess(time.monotonic() - t0, 180,
                                    'GUI did not start; log tail:\n' + '\n'.join(_log(tmp).splitlines()[-25:]))
                    time.sleep(0.5)
                time.sleep(1.0)
                mtime = os.path.getmtime(cfg) if os.path.exists(cfg) else 0.0
                proc.send_signal(sig)
                rc = proc.wait(timeout=90)
                err = proc.stderr.read().decode('utf-8', 'replace')
            finally:
                if proc.poll() is None:
                    proc.kill()
                    proc.wait(timeout=30)
                proc.stderr.close()
            log = _log(tmp)
            saved = os.path.exists(cfg) and os.path.getmtime(cfg) > mtime
        return rc, log, err, saved

    def _check(self, sig, name):
        rc, log, err, saved = self._run(sig)
        self.assertEqual(rc, 0, err[-2000:])
        self.assertIn(f'GUI: stop requested ({name}), closing PoPT', log)
        self.assertIn('closing PoPT without asking', log)
        self.assertIn('PH: Closing PoPT', log)
        self.assertIn(': stopped', log)
        self.assertTrue(saved, 'config not saved at the close')
        self.assertNotIn('Traceback', log + err)

    def test_sigterm(self):
        self._check(signal.SIGTERM, 'SIGTERM')

    def test_sighup(self):
        self._check(signal.SIGHUP, 'SIGHUP')


if __name__ == '__main__':
    unittest.main()
