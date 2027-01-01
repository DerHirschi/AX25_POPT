"""R53 (KOORDINATION): Ctrl+C (SIGINT) in the first start wizard did not end PoPT, only SIGTERM did: the wizard
runs its own Tk mainloop before the stop handler existed, and Tk alone never gives Python the chance to run a
signal handler. Now PoPT installs the stop handler before the wizard (GUI start), the wizard polls it, closes
like cancel (nothing saved, no question) and PoPT ends without starting the core.
Needs a display (skipped without). Calls MD<n>xxx only.
"""
import os
import signal
import threading
import unittest

import tkinter as tk

from core.wizard import first_start
from core.wizard.model import ApplyResult, WizardRun
from tests.display_ok import display_ok


class _Req:
    def __init__(self, set_=False):
        self.reason = 'SIGINT'
        self._set = set_

    def is_set(self):
        return self._set


@unittest.skipUnless(display_ok(), 'no display (use xvfb-run)')
class TestWizardStop(unittest.TestCase):
    def _run(self, stop_request):
        try:
            probe = tk.Tk()
            probe.update_idletasks()   # R83 Mac: an event round before destroy (Tk 9 aqua, showRootWindow)
            probe.destroy()
        except tk.TclError:
            self.skipTest('Tk not available')
        wizard = first_start.build(themes=['clam'], cur_theme='clam', cur_lang=0)
        applied = []
        wizard.apply = lambda state, ctx: applied.append(state) or [ApplyResult(True, 'wz_res_station', ('MD1ABC',))]
        run = WizardRun(wizard)
        closed = []
        from gui.wizard.tk_wizard import WizardWindow
        WizardWindow(run, master=None, lang=0, on_close=closed.append, stop_request=stop_request)   # own mainloop
        return run, closed, applied

    def test_stop_request_closes_like_cancel(self):
        run, closed, applied = self._run(_Req(True))      # returns: mainloop ended by the poll
        self.assertEqual(len(closed), 1)
        self.assertFalse(run.finished)
        self.assertEqual(applied, [])

    def test_real_sigint_ends_the_mainloop(self):
        from core.headless import ShutdownRequest
        req = ShutdownRequest(tag='GUI', exit_fnc=lambda rc: None)       # a second signal must not end the test run
        sigs = [signal.SIGINT, signal.SIGTERM] + ([signal.SIGHUP] if hasattr(signal, 'SIGHUP') else [])
        old = {s: signal.getsignal(s) for s in sigs}
        try:
            req.install()
            timer = threading.Timer(0.5, os.kill, (os.getpid(), signal.SIGINT))
            timer.start()
            run, closed, _ = self._run(req)
            timer.join()
        finally:
            for s, h in old.items():
                signal.signal(s, h)
        self.assertTrue(req.is_set())
        self.assertEqual(req.reason, 'SIGINT')
        self.assertEqual(len(closed), 1)
        self.assertFalse(run.finished)


class TestPoPTStartOrder(unittest.TestCase):
    """ PoPT.py: the GUI start installs the stop handler before the wizard and ends after a stop in it """

    def test_source_order(self):
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        with open(os.path.join(root, 'PoPT.py'), encoding='utf-8') as f:
            src = f.read()
        body = src[src.index('def _run_locked'):]
        install = body.index('shutdown.install()')
        self.assertLess(install, body.index('_first_start_wizard(shutdown)'))
        self.assertIn('if shutdown.is_set():', body[body.index('_first_start_wizard(shutdown)'):][:200])
        self.assertIn('run_first_start(stop_request)', src)


if __name__ == '__main__':
    unittest.main()
