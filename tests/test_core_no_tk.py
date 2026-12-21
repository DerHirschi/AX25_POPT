"""
Core without Tk (Cleanup AP-14, DEV-Core C1).

Every check runs in a fresh interpreter, in an empty temporary working directory
(PoPT writes data/ relative to it), with tkinter and the other GUI libraries
blocked: an import of them raises ImportError.
"""
import os
import subprocess
import sys
import tempfile
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ENV_NOGUI = 'POPT_NOGUI'

BLOCKER = r'''
import sys
BLOCKED = ('tkinter', '_tkinter', 'matplotlib', 'tkintermapview', 'PIL.ImageTk')
class _Block:
    def find_spec(self, name, path=None, target=None):
        if name in BLOCKED or name.split('.')[0] in ('tkinter', '_tkinter', 'matplotlib', 'tkintermapview'):
            raise ImportError('blocked for test: ' + name)
        return None
sys.meta_path.insert(0, _Block())
'''

# Modules on the start path without GUI
MODULES = (
    'PoPT',
    'PoPT_core',
    'core.popt_core',
    'core.headless',
    'core.console_setup',
    'core.core_buffers',
    'core.qso_store',
    'core.headless_status',
    'core.console_cfg',
    'core.console_access',
    'core.console_port',
    'core.notify',
    'core.notify.hub',
    'core.notify.targets',
    'core.notify.texts',
    'core.notify.telegram',
    'core.console_notify',
    'cfg.notify_cfg',
)


def _run(code, timeout=120, extra_env=None):
    env = dict(os.environ,
               PYTHONPATH=REPO,
               PYTHONDONTWRITEBYTECODE='1',
               POPT_LOG_LEVEL='CRITICAL')
    env.pop('DISPLAY', None)
    env.pop(ENV_NOGUI, None)
    if extra_env:
        env.update(extra_env)
    with tempfile.TemporaryDirectory() as tmp:
        return subprocess.run([sys.executable, '-c', code],
                              cwd=tmp, env=env, capture_output=True,
                              text=True, timeout=timeout)



class TestCoreNoTk(unittest.TestCase):

    def test_import_without_tk(self):
        code = BLOCKER + (
            "import importlib\n"
            f"for m in {MODULES!r}:\n"
            "    importlib.import_module(m)\n"
            "bad = sorted(m for m in sys.modules if m == 'gui' or m.startswith('gui.')"
            " or m.startswith('setup_wizard'))\n"
            "print('GUI-MODULES', bad)\n"
            "assert not bad, bad\n"
        )
        res = _run(code)
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)

    @unittest.skipIf(sys.platform.startswith('win'), "SIGTERM test on POSIX only")
    def test_start_and_sigterm(self):
        # first start: console setup from the arguments, no ports configured,
        # SIGTERM once the core runs -> clean shutdown, exit code 0.
        # Wait for the event "run_core entered" (signal handler is installed by then),
        # not for a fixed time: under load the start can take longer (returncode -15).
        code = BLOCKER + (
            "import os, signal, threading\n"
            "import PoPT\n"
            "import core.headless as hl\n"
            "started = threading.Event()\n"
            "_orig_run_core = hl.run_core\n"
            "def _run_core(*args, **kwargs):\n"
            "    started.set()\n"
            "    return _orig_run_core(*args, **kwargs)\n"
            "hl.run_core = _run_core\n"
            "def _stopper():\n"
            "    if started.wait(150):\n"
            "        os.kill(os.getpid(), signal.SIGTERM)\n"
            "threading.Thread(target=_stopper, daemon=True).start()\n"
            "rc = PoPT.main(['--nogui', '--call', 'MD1ABC', '--name', 'Test', '--lang', 'EN'])\n"
            "from cfg.popt_config import POPT_CFG\n"
            "assert POPT_CFG.get_first_setup()\n"
            "assert POPT_CFG.get_stat_CFG_fm_call('MD1ABC')\n"
            "alive = [t.name for t in threading.enumerate()"
            " if t is not threading.main_thread() and not t.daemon]\n"
            "print('ALIVE', alive)\n"
            "print('RC', rc)\n"
            "sys.exit(rc)\n"
        )
        res = _run(code, timeout=240)
        out = res.stdout + res.stderr
        self.assertEqual(res.returncode, 0, out)
        self.assertIn('RC 0', out)
        self.assertNotIn('Traceback', out)
        self.assertIn('ALIVE []', out)

    def test_no_setup_without_terminal(self):
        # no setup yet, no --call, stdin not a terminal -> exit code 2, no hang
        code = BLOCKER + (
            "import PoPT\n"
            "sys.exit(PoPT.main(['--nogui']))\n"
        )
        env = dict(os.environ, PYTHONPATH=REPO, PYTHONDONTWRITEBYTECODE='1', POPT_LOG_LEVEL='CRITICAL')
        env.pop('DISPLAY', None)
        with tempfile.TemporaryDirectory() as tmp:
            res = subprocess.run([sys.executable, '-c', code], cwd=tmp, env=env,
                                 stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=120)
        self.assertEqual(res.returncode, 2, res.stdout + res.stderr)


if __name__ == '__main__':
    unittest.main()
