"""
KOORDINATION (live v.100 30.12.: the core stood still 15 min after "close GUI only"), run by
tests/test_gui_only_close_tk_del_guard.py in a fresh work folder (cwd): a real PoPTCore with the PRIO 176 test
data; its main window holds Tk variables, images and fonts in a reference cycle a core structure keeps (as a
callback or a subscription would) and is closed with close_gui_only(). Then a core thread lets go of that cycle and
collects - as the automatic GC does after tk_gc.release(). Without the guard each Variable.__del__ there waits about
1 s for a Tk main loop. Then the window is built again ([G] at the console prompt) and a Tk variable it frees in its
own thread is unset in Tcl as before. Prints one line 'RESULT <json>' and ends with os._exit (the core's threads).
Environment: GO_ROOT (code), GO_VARS (Tk variables in the cycle).
"""
import faulthandler
import gc
import json
import os
import sys
import threading
import time

faulthandler.dump_traceback_later(240, exit=True)      # a hang: the stacks for the test's message
ROOT = os.environ['GO_ROOT']
sys.path[:0] = [ROOT, os.path.join(ROOT, 'tests')]

import cli  # noqa: F401,E402  (import order)
from cfg.cfg_fnc import init_dir_struct  # noqa: E402
init_dir_struct()
from cfg.popt_config import POPT_CFG  # noqa: E402
POPT_CFG.set_first_setup(True)
from gui_compare import seed  # noqa: E402
seed.seed_cfg()
from core.popt_core import PoPTCore  # noqa: E402
core = PoPTCore(gui_app=True)

import tkinter as tk  # noqa: E402
import tkinter.font  # noqa: E402
from gui.guiMain.guiMain import PoPT_GUI_Main  # noqa: E402

N_VARS = int(os.environ.get('GO_VARS', '60'))
WINDOWS = []
_orig_mainloop = tk.Tk.mainloop


def _keep_rests(win):
    """ Tk objects of the window in a cycle that a core attribute holds (the shape of the live case) """
    root = win.main_win
    rest = [tk.StringVar(root, value=f'v{i}') for i in range(N_VARS)]
    rest += [tk.IntVar(root), tk.PhotoImage(master=root, width=4, height=4),
             tkinter.font.Font(root=root, family='TkDefaultFont', size=9)]
    rest.append(rest)
    core._gc_test_rest = rest
    # CORE>GUI-57 (1): no cycle - the core thread's last reference alone (reference counting, no GC)
    core._gc_test_plain = [tk.StringVar(root, value=f'p{i}') for i in range(N_VARS)]


def _mainloop(self, n=0):
    if WINDOWS and not getattr(self, '_go_started', False):
        self._go_started = True
        win = WINDOWS[-1]
        if len(WINDOWS) == 1 and not RESULT:
            _keep_rests(win)
        self.after(3000, lambda: win.close_gui_only(ask=lambda *_a: True))
    _orig_mainloop(self, n)


tk.Tk.mainloop = _mainloop


class Probe(PoPT_GUI_Main):
    def __init__(self, c):
        WINDOWS.append(self)
        super().__init__(c, gui_only='ok')


RESULT = {}


def _core_thread_lets_go():
    """ a core thread: the last reference goes, the GC collects here (allocation in plain() on the live station) """
    took = []

    def run():
        t0 = time.monotonic()
        core._gc_test_plain = None          # reference counting only
        took.append(time.monotonic() - t0)
        t0 = time.monotonic()
        core._gc_test_rest = None
        gc.collect()
        took.append(time.monotonic() - t0)
    th = threading.Thread(target=run, name='CoreTasker-gc-test', daemon=True)
    th.start()
    th.join(200)
    return [round(s, 2) for s in took] if len(took) == 2 else None


def _tcl_var_freed_in_tk_thread(win) -> bool:
    """ the window built again: a Tk variable freed in the Tk thread is unset in Tcl (the original __del__ ran) """
    root = win.main_win
    var = tk.StringVar(root, value='x')
    name = str(var)
    before = bool(root.tk.getboolean(root.tk.call('info', 'exists', name)))
    del var
    gc.collect()
    after = bool(root.tk.getboolean(root.tk.call('info', 'exists', name)))
    return before and not after


first = Probe(core)
RESULT['closed1'] = bool(first.gui_only_closed)
del first
WINDOWS.clear()
gc.collect()                            # PoPT._gui_rounds: what is left of the window, in the Tk thread
RESULT['gc_enabled_after_close'] = gc.isenabled()
RESULT['core_thread_s'] = _core_thread_lets_go()
try:
    from gui.guiMain import tk_del_guard
    RESULT['skipped'] = tk_del_guard.SKIPPED[0]
except ImportError:
    RESULT['skipped'] = None
RESULT['core_ended'] = bool(core.get_ph_end())


class Again(Probe):
    def __init__(self, c):
        WINDOWS.append(self)
        PoPT_GUI_Main.__init__(self, c, gui_only='ok')


_orig_after = None


def _check_then_close(self, n=0):
    if WINDOWS and not getattr(self, '_go_checked', False):
        self._go_checked = True
        win = WINDOWS[-1]

        def check():
            RESULT['tcl_unset_in_tk_thread'] = _tcl_var_freed_in_tk_thread(win)
            win.close_gui_only(ask=lambda *_a: True)
        self.after(3000, check)
    _orig_mainloop(self, n)


tk.Tk.mainloop = _check_then_close
second = Again(core)
RESULT['closed2'] = bool(second.gui_only_closed)
print('RESULT ' + json.dumps(RESULT), flush=True)
sys.stdout.flush()
os._exit(0)
