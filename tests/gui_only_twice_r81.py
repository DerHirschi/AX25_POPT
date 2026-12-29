"""
R81 'close GUI only' (PLAN-HEADLESS>GUI-18), run by tests/test_gui_only_close_r81.py in a fresh work folder (cwd):
a real PoPTCore with the PRIO 176 test data, its main window built and closed by close_gui_only() twice in the same
process, the core alive in between. Prints one line 'RESULT <json>' and ends with os._exit (the core's threads).
Environment: GO_ROOT (code).
"""
import faulthandler
import gc
import json
import os
import sys
import threading

faulthandler.dump_traceback_later(200, exit=True)      # a hang: the stacks for the test's message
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
if not callable(getattr(core, 'gui_detached', None)):
    # DEV-Core's part (R81, built apart): until it is there the core lets go of the window as gui_detached will
    def _detached():
        core.set_gui(None)
        core._gui = None                # set_gui(None) unsubscribes only; gui_detached must let go of the window
    core.gui_detached = _detached

import tkinter as tk  # noqa: E402
from gui.guiMain.guiMain import PoPT_GUI_Main  # noqa: E402

CLOSE_AFTER_MS = 4000
WINDOWS = []
_orig_mainloop = tk.Tk.mainloop


def _mainloop(self, n=0):
    if WINDOWS and not getattr(self, '_go_started', False):
        self._go_started = True
        win = WINDOWS[-1]
        self.after(CLOSE_AFTER_MS, lambda: win.close_gui_only(ask=lambda *_a: True))
    _orig_mainloop(self, n)


tk.Tk.mainloop = _mainloop


class Probe(PoPT_GUI_Main):
    def __init__(self, c):
        WINDOWS.append(self)
        super().__init__(c, gui_only='ok')


def _label(obj) -> str:
    import types
    if isinstance(obj, types.ModuleType):
        return 'module:' + obj.__name__
    if isinstance(obj, types.FrameType):
        return f'frame:{obj.f_code.co_name}@{os.path.basename(obj.f_code.co_filename)}:{obj.f_lineno}'
    if isinstance(obj, threading.Thread):
        return 'Thread:' + obj.name
    if isinstance(obj, types.FunctionType):
        return 'function:' + obj.__qualname__
    if isinstance(obj, types.MethodType):
        return 'method:' + obj.__func__.__qualname__
    return type(obj).__qualname__


def root_paths(target, skip, depth=16, limit=4, width=4000):
    """ referrer paths from target back to a module, a thread or a running frame (who keeps the window) """
    import types
    me = sys._getframe()
    seen = set(skip) | {id(target)}
    frontier = [(target, [_label(target)])]
    found = []
    for _d in range(depth):
        nxt = []
        for obj, path in frontier:
            for ref in gc.get_referrers(obj):
                if id(ref) in seen or ref is frontier or ref is nxt or ref is me:
                    continue
                seen.add(id(ref))
                label = _label(ref)
                if isinstance(ref, dict):
                    label += '[' + ','.join(str(k) for k, v in ref.items() if v is obj)[:40] + ']'
                step = path + [label]
                if isinstance(ref, (types.ModuleType, threading.Thread, types.FrameType)):
                    found.append(step)
                    if len(found) >= limit:
                        return found
                elif len(nxt) < width:
                    nxt.append((ref, step))
        frontier = nxt
    return found


def core_paths(win, depth=6, width=20000):
    """ which attribute of the core still leads to the old window (forward search, bounded) """
    import types
    out = []
    starts = [('core.' + k, v) for k, v in vars(core).items()]
    for mod_name, mod in list(sys.modules.items()):
        if mod is not None and mod_name.startswith(('gui', 'cfg', 'fnc', 'core', 'web', 'tkinter')):
            starts += [(mod_name + ':' + k, v) for k, v in list(vars(mod).items())
                       if not isinstance(v, (types.ModuleType, type, types.FunctionType))]
    for name, val in starts:
        seen, frontier = {id(core)}, [(val, name)]
        hit = None
        for _d in range(depth):
            nxt = []
            for obj, path in frontier:
                if obj is win:
                    hit = path
                    break
                if isinstance(obj, (types.ModuleType, type)) or id(obj) in seen:
                    continue
                seen.add(id(obj))
                for ref in gc.get_referents(obj):
                    if len(nxt) < width:
                        label = type(ref).__qualname__
                        nxt.append((ref, path + '.' + label))
            if hit or not nxt:
                break
            frontier = nxt
        if hit:
            out.append(hit)
    return out


def tk_alive() -> int:
    gc.collect()
    alive = [obj for obj in gc.get_objects() if isinstance(obj, tk.Tk)]
    for root in alive:                  # who holds it: two levels of referrers, for the test's message
        for ref in gc.get_referrers(root):
            if ref is alive:
                continue
            outer = [type(r).__name__ + ':' + str(getattr(r, '__name__', ''))[:40] for r in gc.get_referrers(ref)
                     if r is not alive][:6]
            keys = [k for k, v in ref.items() if v is root][:4] if isinstance(ref, dict) else []
            print('HOLDS', type(ref).__name__, keys, outer, flush=True)
    wins = [obj for obj in gc.get_objects() if isinstance(obj, PoPT_GUI_Main)]
    for win in wins[:1]:
        for path in core_paths(win):
            print('ROOTPATH ' + path, flush=True)
    return len(alive)


rounds = []
for _n in range(2):
    closed = Probe(core).gui_only_closed
    WINDOWS.clear()                     # the test's own reference: the window object goes with it
    rounds.append({'closed': closed, 'ended': bool(core.get_ph_end()),
                   'threads': sorted(t.name for t in threading.enumerate()), 'tk': tk_alive()})
print('RESULT ' + json.dumps(rounds), flush=True)
sys.stdout.flush()
os._exit(0)
