"""PRIO 28 (KOORDINATION 26.12., R70): leak and load measurement of the side frames and the QSO window with the
method of the MH window (R69) - the real core and the real main window in a fresh data directory (as the GUI
smoke starts them), fed round by round:

* QSO: RX lines into the core's QSO stream of channels 1-3 (the way pump_qso puts them there), the shown
  channel and two in the background; now and then a PRP status line (the CLI-ESC status) and a system line;
* MH: new and known stations into the core's MH list (a rotating set), connect history entries;
* both side frames step through all their pages, the channel switches every SWITCH rounds.

At CHECK rounds a MEASURE line (JSON): traced memory, Python objects, widgets, after callbacks, Tcl images,
QSO text lines (widget and channel vars), new_tags, event subscriptions and their queues, CPU time of the
process per round, the Tk lag (an after(0) delayed), time in limit_ch_vars_output. Then the window quits as in
the smoke. Run: python3 tests/soak/measure_side_qso_r70.py <repo> [rounds] in an empty directory
(tests/test_gui_side_qso_leak_r70.py does that); in tests/soak so that no discover group loads it. Calls MD<n>xxx only."""
import gc
import json
import os
import sys
import time
import tkinter as tk
import tracemalloc

REPO = os.path.abspath(sys.argv[1])
ROUNDS = int(sys.argv[2]) if len(sys.argv) > 2 else 600
ROUND_MS = 40
SWITCH = 15
CHECK = 50
LINES_PER_RX = int(sys.argv[3]) if len(sys.argv) > 3 else 4
TRACE = (sys.argv[4] if len(sys.argv) > 4 else '1') != '0'     # 0: no tracemalloc (it slows every allocation)
sys.path.insert(0, REPO)
sys.path.insert(0, os.path.join(REPO, 'tests'))

from cfg.cfg_fnc import init_dir_struct  # noqa: E402
from cfg.popt_config import POPT_CFG  # noqa: E402
init_dir_struct()
POPT_CFG.set_first_setup(True)
from core.popt_core import PoPTCore  # noqa: E402
core = PoPTCore(gui_app=True)
from gui.guiMain.guiMain import PoPT_GUI_Main  # noqa: E402
from fnc import gui_fnc  # noqa: E402
from gui.guiMain.frames import guiMain_QsoFrame as qf_mod  # noqa: E402

LIMIT = {'n': 0, 's': 0.0}
_real_limit = gui_fnc.limit_ch_vars_output


def _timed_limit(*a, **k):
    t = time.perf_counter()
    try:
        return _real_limit(*a, **k)
    finally:
        LIMIT['n'] += 1
        LIMIT['s'] += time.perf_counter() - t


qf_mod.limit_ch_vars_output = _timed_limit
GUI = []


def widgets(w) -> int:
    return 1 + sum(widgets(c) for c in w.winfo_children())


def rx_line(n: int, ch: int) -> bytes:
    return ''.join(f'MD{ch}QSO line {n:06d}.{k} ' + 'x' * 50 + '\r' for k in range(LINES_PER_RX)).encode()


def add_station(mh, n: int):
    from datetime import datetime, timedelta
    from ax25.ax25_util.ax25Statistics import MyHeard
    db = mh._MH_db.setdefault(0, {})
    call = f'MD{n % 10}S{n % 300:03d}'
    e = db.get(call)
    if e is None:
        e = MyHeard()
        e.own_call, e.port_id, e.port = call, 0, '0'
        e.first_seen = datetime.now() - timedelta(days=1)
        e.route, e.all_routes, e.to_calls = [], [], {}
        e.locator, e.distance, e.pac_n = 'JO40AB', 321, 0
        db[call] = e
    e.last_seen = datetime.now()
    e.pac_n += 1


def add_hist(mh, n: int):
    from datetime import datetime, timedelta
    from cfg.default_config import getNew_ConnHistory_struc
    mh.add_conn_hist(getNew_ConnHistory_struc(
        ch_id=1 + n % 3, port_id=0, from_call=f'MD{n % 10}H{n % 200:03d}', own_call='MD1OWN', via=[],
        locator='JO40AB', distance=12, typ='SYSOP', conn_incoming=bool(n % 2),
        time=datetime(2026, 12, 26, 12, 0) + timedelta(minutes=n), disco=True, inter_connect=False,
        duration=timedelta(seconds=60), tx_bytes_n=n, rx_bytes_n=2 * n, tx_pack_n=1, rx_pack_n=2, image_typ=''))


def subs_info():
    ev = getattr(core, 'ui_events', None)
    subs = list(getattr(ev, '_subs', None) or getattr(ev, 'subs', None) or ())
    queued = 0
    for s in subs:
        queued += len(getattr(s, '_q', ()))
    return len(subs), queued


def measure(gui, rnd, t0, cpu0, lag):
    gc.collect()
    qso = gui.qso_frame.get_qso_txt()
    ch_vars = {ch: gui.get_ch_var(ch_index=ch) for ch in (1, 2, 3)}
    n_subs, queued = subs_info()
    cur, peak = tracemalloc.get_traced_memory()
    row = {
        'round': rnd, 'traced_kb': round(cur / 1024), 'peak_kb': round(peak / 1024),
        'objects': len(gc.get_objects()), 'widgets': widgets(gui.main_win),
        'after': len(gui.main_win.tk.call('after', 'info')), 'images': len(gui.main_win.image_names()),
        'qso_lines': int(qso.index('end-1c').split('.')[0]), 'qso_tags': len(qso.tag_names()),
        'chvar_lines': {ch: v.output_win.count('\n') for ch, v in ch_vars.items()},
        'new_tags': {ch: len(v.new_tags) for ch, v in ch_vars.items()},
        'speech_buf': {ch: len(getattr(v, 't2speech_buf', '')) for ch, v in ch_vars.items()},
        'subs': n_subs, 'sub_queued': queued,
        'cpu_ms_per_round': round((time.process_time() - cpu0) * 1000 / max(1, rnd), 2),
        'wall_s': round(time.monotonic() - t0, 1), 'tk_lag_ms_max': round(max(lag) if lag else 0, 1),
        'limit_calls': LIMIT['n'], 'limit_ms': round(LIMIT['s'] * 1000, 1),
        'mh': len(core.get_MH._MH_db.get(0, {})),
    }
    lag.clear()
    print('MEASURE', json.dumps(row), flush=True)


def script(gui):
    from core.ui_port.streams import streams
    from gui.guiMain import quit_ask
    st = streams(core)
    mh = core.get_MH
    sides = [gui.tabbed_sideFrame, gui.tabbed_sideFrame2]
    pages = [sorted(s._pages) for s in sides]
    state = {'rnd': 0, 'n': 0, 'ch': 1, 't0': 0.0, 'cpu0': 0.0}
    lag = []

    def probe():
        t = time.perf_counter()
        gui.main_win.after(0, lambda: lag.append((time.perf_counter() - t) * 1000))

    def step():
        rnd = state['rnd'] = state['rnd'] + 1
        for ch in (1, 2, 3):
            n = state['n'] = state['n'] + 1
            st.qso_ring(ch).extend([{'dir': 'RX', 'uid': f'u{ch}', 'raw': rx_line(n, ch).hex(), 'time': time.time()}])
            if rnd % 7 == 0:
                st.qso_ring(ch).extend([{'dir': 'PRP_RX', 'uid': f'u{ch}', 'text': f'PRP status {n}',
                                         'time': time.time()}])
            if rnd % 11 == 0:
                st.qso_ring(ch).extend([{'dir': 'SYS', 'uid': f'u{ch}', 'text': f'*** MD{ch}SYS {n}',
                                         'time': time.time()}])
        for k in range(3):
            add_station(mh, rnd * 3 + k)
        add_hist(mh, rnd)
        for side, names in zip(sides, pages):
            side.select_page(names[rnd % len(names)])
        if rnd % SWITCH == 0:
            state['ch'] = state['ch'] % 3 + 1
            gui.switch_channel(state['ch'])
        probe()
        if rnd == 1:
            if TRACE:
                tracemalloc.start()
            state['t0'], state['cpu0'] = time.monotonic(), time.process_time()
        if rnd % CHECK == 0:
            measure(gui, rnd, state['t0'], state['cpu0'], lag)
        if TRACE and rnd == ROUNDS // 2:
            gc.collect()
            state['snap'] = tracemalloc.take_snapshot()
        if rnd == ROUNDS and state.get('snap') is not None:
            gc.collect()
            diff = tracemalloc.take_snapshot().compare_to(state['snap'], 'filename')
            for stat in diff[:15]:
                frame = stat.traceback[0]
                name = os.path.relpath(frame.filename, REPO) if frame.filename.startswith(REPO) else frame.filename
                print('GROWTH', json.dumps({'file': name, 'kb': round(stat.size_diff / 1024),
                                            'count': stat.count_diff}), flush=True)
        if rnd < ROUNDS:
            gui.main_win.after(ROUND_MS, step)
        else:
            quit_ask._askyesno = lambda title, text, parent: True
            print('MEASURE_DONE', flush=True)
            gui.quit_popt()

    gui.main_win.after(4000, step)


_orig_mainloop = tk.Tk.mainloop


def _mainloop(self, n=0):
    script(GUI[0])
    _orig_mainloop(self, n)


tk.Tk.mainloop = _mainloop


class Probe(PoPT_GUI_Main):
    def __init__(self, c):
        GUI.append(self)
        super().__init__(c)


Probe(core)
print('MEASURE_EXIT', flush=True)
os._exit(0)
