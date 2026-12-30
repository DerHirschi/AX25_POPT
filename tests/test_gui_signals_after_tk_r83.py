"""R83 Mac-C (KOORDINATION, Mac crash class B): Tk 9 on aqua sets its own SIGINT/SIGTERM handler when a Tk root
is made (TkMacOSXSignalHandler -> Tcl_Exit; the Destroy bindings then ran without the GIL: abort, the config not
saved). PoPT.main installs core.headless.ShutdownRequest before the first root, so the main window and the first
start wizard install the signal handlers again right after their tk.Tk() (ShutdownRequest.install_signals).

A child process makes a root, sends itself SIGTERM and pumps Tk: the request is set and the child ends normally.
On aqua the counter check without install_signals: the child ends at once without PoPT seeing the signal (the
cause; elsewhere both ways see it). The end-to-end test with a real PoPT and the saved config: test_gui_stop_signal.
Needs a display."""
import os
import re
import subprocess
import sys
import unittest

from tests.display_ok import display_ok

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CHILD = r'''
import os, signal, sys, time, tkinter as tk
sys.path.insert(0, sys.argv[2])
from core.headless import ShutdownRequest
req = ShutdownRequest(exit_fnc=lambda code: None, tag='GUI')
req.install()
root = tk.Tk()
if sys.argv[1] == 'again':
    req.install_signals()
root.withdraw()
root.update()
os.kill(os.getpid(), signal.SIGTERM)
end = time.time() + 3.0
while time.time() < end and not req.is_set():
    root.update()
    time.sleep(0.02)
print('SEEN' if req.is_set() else 'NOT_SEEN', root.tk.call('tk', 'windowingsystem'), flush=True)
root.update_idletasks()
root.destroy()
'''


def child(mode):
    return subprocess.run([sys.executable, '-c', CHILD, mode, REPO], capture_output=True, text=True, timeout=60,
                          cwd=REPO)


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class TestSignalsAfterTkRoot(unittest.TestCase):
    def test_sigterm_reaches_popt_after_the_root(self):
        p = child('again')
        self.assertEqual(p.returncode, 0, p.stderr[-500:])
        self.assertTrue(p.stdout.startswith('SEEN'), p.stdout + p.stderr[-500:])

    def test_aqua_takes_the_signals_without_it(self):
        """ the cause, on the Mac only: without install_signals the signal never reaches PoPT """
        p = child('once')
        if 'aqua' not in p.stdout and p.returncode == 0:
            self.skipTest(f'not aqua ({p.stdout.strip()})')
        self.assertFalse(p.stdout.startswith('SEEN'), p.stdout)


class TestEveryOwnRootTakesThemBack(unittest.TestCase):
    def test_main_window_and_wizard(self):
        for path in ('gui/guiMain/guiMain.py', 'gui/wizard/tk_wizard.py'):
            with self.subTest(path=path):
                with open(os.path.join(REPO, path), encoding='utf-8') as f:
                    src = f.read()
                self.assertRegex(src, re.compile(r'= tk\.Tk\(\)\n(?:[^\n]*\n){0,3}[^\n]*install_signals\(\)'))

    def test_install_signals_alone_and_in_install(self):
        from unittest import mock
        from core.headless import ShutdownRequest
        req = ShutdownRequest(exit_fnc=lambda code: None, tag='GUI')
        with mock.patch('core.headless.signal.signal') as sig, \
                mock.patch.object(ShutdownRequest, '_install_win_ctrl_handler') as win:
            req.install_signals()
            names = {c.args[0] for c in sig.call_args_list}
            self.assertIn(__import__('signal').SIGTERM, names)
            self.assertIn(__import__('signal').SIGINT, names)
            win.assert_not_called()                 # the console handler only once (install)
            sig.reset_mock()
            req.install()
            self.assertTrue(sig.call_args_list)


if __name__ == '__main__':
    unittest.main()
