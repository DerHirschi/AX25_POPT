"""GUI long-run measurement (PRIO 28, switch-over TNN/BBS: GUI open for days). Not a unit test.

Starts PoPT core + main GUI in a fresh data/ like AGENTS/tools/gui_smoke.py (run it in the root of a scratch copy,
under Xvfb; tests/soak_gui_longrun.py does that through suite.sh) and drives the windows a node/BBS sysop keeps open:

  mon1, mon2   10 000 monitor frames each through the real path (PoPTCore.update_monitor -> GUI tasker ->
               monitor text + monitor table); mon2 runs with everything already at its cap: growth there is a leak
  mh           500 different stations into the MH (core) while the MH window is open
  win          open and close the long-lived windows N times (MH, schema + detail schemas, BBS, routing, ...)
  ch           switch the channels (connection tabs) 500 times

After each phase: tracemalloc, RSS, Python objects, Tk widgets, Tcl commands (Python callbacks left behind), pending
after() jobs, monitor lines/rows, MH rows, open toplevel objects. Lines 'SOAK <phase> key=value ...'; at the end the
largest tracemalloc growth of mon2 and win ('SOAKTOP'). Calls MD<n>xxx only, no real data.
"""
import gc
import os
import sys
import threading
import time
import tkinter as tk
import tracemalloc

sys.path.insert(0, os.getcwd())
from cfg.cfg_fnc import init_dir_struct           # noqa: E402
from cfg.popt_config import POPT_CFG             # noqa: E402

init_dir_struct()
POPT_CFG.set_first_setup(True)
from core.popt_core import PoPTCore              # noqa: E402

core = PoPTCore(gui_app=True)
from ax25.ax25_l2.ax25dec_enc import AX25Frame   # noqa: E402
from gui.guiMain.guiMain import PoPT_GUI_Main    # noqa: E402

FRAMES = int(os.environ.get('SOAK_FRAMES', '10000'))
STATIONS = int(os.environ.get('SOAK_STATIONS', '500'))
CYCLES = int(os.environ.get('SOAK_CYCLES', '20'))
SWITCHES = int(os.environ.get('SOAK_SWITCHES', '500'))
CHUNK, CHUNK_MS = 200, 300           # below the GUI drain rate (80 frames / 100 ms); the core buffer holds 2000
GUI = []
results = []
snap_cmds = {}
# where each Tcl command's Python function was written (file:line), for the leftover-command report
_SITES = {}
_orig_register = tk.Misc._register


def _register(self, func, subst=None, needcleanup=1):
    name = _orig_register(self, func, subst, needcleanup)
    code = getattr(func, '__code__', None) or getattr(getattr(func, '__func__', None), '__code__', None)
    if code is not None:
        _SITES[name] = f'{os.path.relpath(code.co_filename)}:{code.co_firstlineno}'
    return name


tk.Misc._register = _register
tk.Misc.register = _register        # alias made at class creation: patch it as well (validatecommand etc.)
_orig_var_register = tk.Variable._register


def _var_register(self, callback):
    name = _orig_var_register(self, callback)
    code = getattr(callback, '__code__', None) or getattr(getattr(callback, '__func__', None), '__code__', None)
    if code is not None:
        _SITES[name] = f'trace {os.path.relpath(code.co_filename)}:{code.co_firstlineno} var={self._name}'
    return name


tk.Variable._register = _var_register    # trace_add: the command lives as long as the variable


def call(n: int, ssid: int = 0) -> str:
    return f'MD{n % 9 + 1}{chr(65 + n // 676 % 26)}{chr(65 + n // 26 % 26)}{chr(65 + n % 26)}' + \
           (f'-{ssid}' if ssid else '')


def frame_conf(n: int, port_conf: dict) -> dict:
    fr = AX25Frame(dict(from_call_str=call(n % 300), to_call_str=call(n % 7 + 1000),
                        via_calls=[call(2000 + n % 3)] if n % 4 == 0 else [], axip_add=('', 0)))
    fr.ctl_byte.UIcByte()
    fr.pid_byte.text()
    fr.payload = f'soak frame {n} ' .encode() + b'x' * (n % 120)
    fr.encode_ax25frame()
    conf = fr.get_frame_conf()
    conf['tx'] = n % 5 == 0
    conf['port'] = 0
    conf['port_conf'] = port_conf
    return conf


def widgets(w) -> int:
    n = 1
    for child in w.winfo_children():
        n += widgets(child)
    return n


def rss_kb() -> int:
    try:
        with open('/proc/self/status') as fh:
            for line in fh:
                if line.startswith('VmRSS:'):
                    return int(line.split()[1])
    except OSError:
        pass
    return -1


def count(fnc, default=-1):
    try:
        return fnc()
    except Exception:
        return default


def measure(gui, phase: str):
    gc.collect()
    root = gui.main_win
    tops = [w for w in gc.get_objects() if isinstance(w, tk.Toplevel)]
    live_tops = sum(1 for w in tops if count(w.winfo_exists, 0))
    row = dict(
        phase=phase,
        traced_kb=tracemalloc.get_traced_memory()[0] // 1024,
        rss_kb=rss_kb(),
        py_objects=len(gc.get_objects()),
        widgets=widgets(root),
        tcl_cmds=len(root.tk.call('info', 'commands')),
        after_jobs=len(root.tk.call('after', 'info')),
        toplevel_objs=len(tops),
        toplevel_dead=len(tops) - live_tops,
        mon_lines=count(lambda: int(gui.monFrame.mon_txt.index('end-1c').split('.')[0])),
        mon_tags=count(lambda: len(gui.monFrame.mon_txt.tag_names())),
        mon_rows=count(lambda: len(gui.mon_tree_frame._mon_tree.get_children())),
        mon_pack_buff=count(lambda: len(gui.mon_tree_frame.mon_pack_buff)),
        threads=threading.active_count(),
        tops=','.join(sorted(type(t).__name__ + ('' if count(t.winfo_exists, 0) else '(dead)') for t in tops)),
    )
    snap_cmds[phase] = set(root.tk.call('info', 'commands'))
    results.append(row)
    print('SOAK', ' '.join(f'{k}={v}' for k, v in row.items()), flush=True)
    return row


def who_holds(obj, depth=0) -> list:
    """Names of the holders of a destroyed window: 'Owner.attr', 'list', 'cell <function>' ..."""
    out = []
    for ref in gc.get_referrers(obj):
        if ref is results or type(ref).__name__ == 'frame':
            continue
        if isinstance(ref, dict):
            keys = [k for k, v in ref.items() if v is obj][:2]
            owners = [o for o in gc.get_referrers(ref) if getattr(o, '__dict__', None) is ref]
            if owners:
                out.append(f'{type(owners[0]).__name__}.{keys}')
            elif keys:
                out.append(f'dict{keys}')
        elif type(ref).__name__ == 'cell':
            fns = [f for f in gc.get_referrers(ref) if callable(f)]
            out.append('cell ' + ','.join(getattr(f, '__qualname__', type(f).__name__) for f in fns[:2]))
        elif type(ref).__name__ == 'method':
            out.append(f'bound method {ref.__func__.__qualname__}')
        elif isinstance(ref, list) and depth < 2:
            holders = []
            for o in gc.get_referrers(ref):
                if isinstance(o, dict):
                    keys = [k for k, v in o.items() if v is ref][:2]
                    own = [x for x in gc.get_referrers(o) if getattr(x, '__dict__', None) is o]
                    holders.append((type(own[0]).__name__ + '.' if own else 'dict') + str(keys))
                elif type(o).__name__ not in ('frame', 'list') or o is not results:
                    holders.append(type(o).__name__)
            out.append(f'list(len={len(ref)}) in ' + ','.join(holders[:4]))
        else:
            out.append(type(ref).__name__)
    return out[:8]


def script(gui):
    w = gui.main_win
    tm = gui.toplevel_manager
    snaps = {}
    port_conf = {'parm_PortNr': 0, 'parm_PortName': 'SOAK', 'parm_PortTyp': 'KISSTCP'}
    if 0 not in gui.mon_port_on_vars:
        gui.mon_port_on_vars[0] = tk.BooleanVar(w, value=True)
    steps = []

    def run(fnc, *args):
        try:
            fnc(*args)
        except Exception as ex:          # a failing step is part of the result, the run goes on
            print('SOAKERR', fnc.__name__, repr(ex), flush=True)

    # ---------------------------------------------------------------- monitor
    def feed(start, end, then):
        def chunk(i):
            for n in range(i, min(i + CHUNK, end)):
                core.update_monitor(frame_conf(n, port_conf))
            if i + CHUNK < end:
                w.after(CHUNK_MS, chunk, i + CHUNK)
            else:
                w.after(CHUNK_MS, drained, time.monotonic() + 60)

        def drained(deadline):
            left = count(lambda: core._monitor_buffer.length() if callable(core._monitor_buffer.length)
                         else core._monitor_buffer.length, 0)
            if left and time.monotonic() < deadline:
                w.after(200, drained, deadline)
                return
            w.after(1500, then)          # the tasker's last batches and the table update
        chunk(start)

    # ---------------------------------------------------------------- MH
    def mh_phase(then):
        run(tm.open_MH_win)
        mh = core.get_MH() if callable(core.get_MH) else core.get_MH
        for n in range(STATIONS):
            conf = frame_conf(n * 7 + 3, port_conf)
            conf['from_call_str'] = call(5000 + n)
            conf['from_call'] = call(5000 + n)
            run(mh.mh_input, conf, 0, False)
        w.after(4000, then)

    # ---------------------------------------------------------------- windows
    def toplevel_names():
        return {str(t) for t in w.winfo_children() if isinstance(t, tk.Toplevel)}

    def owner_of(win):
        """Windows that are no Toplevel themselves (RoutingWindow keeps one in _window): close them, not it."""
        for obj in list(vars(tm).values()):
            if getattr(obj, '_window', None) is win and callable(getattr(obj, 'close', None)):
                return obj
        return win

    def close_new(before):
        for name in toplevel_names() - before:
            try:
                win = owner_of(w.nametowidget(name))
            except KeyError:
                continue
            for attr in ('close', 'destroy_win', '_destroy_win', '_close'):
                if callable(getattr(win, attr, None)):
                    run(getattr(win, attr))
                    break
            else:
                run(win.destroy)

    openers = [
        ('mh', tm.open_MH_win),
        ('schema', lambda: tm.open_window('system_schema')),
        ('detail_router', lambda: tm.open_schema_detail('router')),
        ('detail_converse', lambda: tm.open_schema_detail('converse')),
        ('detail_mcast', lambda: tm.open_schema_detail('mcast')),
        ('routing', lambda: tm.open_RoutingTab_win('operation', 'nodes')),
        ('bbs_fwd_q', lambda: tm.open_window('pms_fwq_q')),
        ('bbs_msg_center', lambda: tm.open_window('pms_msg_center')),
        ('port_group', lambda: tm.open_window('port_group')),
        ('converse', tm.open_converse_win),
    ]

    def win_phase(then):
        def cycle(i, k):
            if i >= CYCLES:
                w.after(2000, then)
                return
            if k >= len(openers):
                w.after(50, cycle, i + 1, 0)
                return
            before = toplevel_names()
            run(openers[k][1])

            def shut():
                close_new(before)
                w.after(150, cycle, i, k + 1)
            w.after(700, shut)           # let the window draw once and its tasker run
        cycle(0, 0)

    # ---------------------------------------------------------------- channels
    def ch_phase(then):
        switch = getattr(gui, 'switch_channel', None)

        def step(i):
            if i >= SWITCHES or switch is None:
                w.after(1500, then)
                return
            run(switch, i % 10 + 1)
            w.after(20, step, i + 1)
        step(0)

    def guard(fnc):
        def inner(*args):
            try:
                fnc(*args)
            except Exception as ex:
                print('SOAKERR', fnc.__name__, repr(ex), flush=True)
                w.after(200, run, gui._destroy_win)
        inner.__name__ = fnc.__name__
        return inner

    # ---------------------------------------------------------------- order
    @guard
    def p_base():
        tracemalloc.start(1)
        measure(gui, 'base')
        snaps['base'] = tracemalloc.take_snapshot()
        feed(0, FRAMES, p_mon1)

    @guard
    def p_mon1():
        measure(gui, 'mon1')
        snaps['mon1'] = tracemalloc.take_snapshot()
        feed(FRAMES, 2 * FRAMES, p_mon2)

    @guard
    def p_mon2():
        measure(gui, 'mon2')
        snaps['mon2'] = tracemalloc.take_snapshot()
        mh_phase(p_mh)

    @guard
    def p_mh():
        measure(gui, 'mh')
        close_new(set())                 # every window closed before the window cycles
        snaps['mh'] = tracemalloc.take_snapshot()
        measure(gui, 'win0')
        snaps['win0'] = tracemalloc.take_snapshot()
        win_phase(p_win)

    @guard
    def p_win():
        measure(gui, 'win')
        snaps['win'] = tracemalloc.take_snapshot()
        ch_phase(p_ch)

    @guard
    def p_ch():
        measure(gui, 'ch')
        gc.collect()
        for t in [o for o in gc.get_objects() if isinstance(o, tk.Toplevel)]:
            if not count(t.winfo_exists, 0):
                print('SOAKREF', type(t).__name__, who_holds(t)[1:], flush=True)
        for a, b in (('win0', 'win'), ('win', 'ch')):
            new = snap_cmds[b] - snap_cmds[a]
            names = {}
            for c in new:
                if c.startswith('.'):
                    key = 'widget ' + c.split('.')[1].lstrip('!').rstrip('0123456789')
                else:
                    key = _SITES.get(c, c.lstrip('0123456789') or c)
                names[key] = names.get(key, 0) + 1
            print('SOAKCMD', f'{a}->{b}', len(new), sorted(names.items(), key=lambda x: -x[1])[:25], flush=True)
        snaps['ch'] = tracemalloc.take_snapshot()
        for a, b in (('mon1', 'mon2'), ('win0', 'win'), ('win', 'ch')):
            for stat in snaps[b].compare_to(snaps[a], 'lineno')[:12]:
                if stat.size_diff > 0:
                    print('SOAKTOP', f'{a}->{b}', f'{stat.size_diff // 1024}kB', f'n={stat.count_diff}',
                          stat.traceback.format()[0].strip(), flush=True)
        tracemalloc.stop()
        w.after(200, run, gui._destroy_win)

    w.after(5000, p_base)                # boot and first tasker rounds


orig_mainloop = tk.Tk.mainloop


def mainloop(self, n=0):
    script(GUI[0])
    orig_mainloop(self, n)


tk.Tk.mainloop = mainloop


class Probe(PoPT_GUI_Main):
    def __init__(self, c):
        GUI.append(self)
        super().__init__(c)


Probe(core)
print('SOAK_DONE', len(results), flush=True)
