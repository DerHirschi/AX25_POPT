"""
Testwache R82 (coordination 30.12., tk2 times): calibrate Tk time bounds on the measuring host instead of raising
them. calib_factor() times a fixed piece of Tk work (a Treeview filled and emptied, a Canvas drawn, the Python
around it) and divides it by REF_S, the same work on the reference host (vps, free; median of 5 runs). The bounds
of a time test are multiplied with the factor (never below 1). Above MAX_FACTOR the host is too loaded for a
time statement: skip with the reason. A hang of 2 s inside a window stays red at every factor: the per-call bound
(100 ms) times MAX_FACTOR is 400 ms.
POPT_FUNK_TK_CALIB=<factor> sets the factor (counter checks, a host measured apart); calls MD<n>xxx not used here.
"""
import os
import time
import tkinter as tk
from tkinter import ttk

REF_S = 0.031          # median of the work below on vps (Py 3.8, free, 30.12.: 30-32 ms), see calib_work
MAX_FACTOR = 4.0
RUNS = 5


def calib_work(root):
    """ one round of fixed Tk work -> seconds """
    t = time.perf_counter()
    top = tk.Toplevel(root)
    try:
        tree = ttk.Treeview(top, columns=('a', 'b', 'c'), show='headings')
        tree.pack()
        for i in range(800):
            tree.insert('', 'end', values=(f'MD{i % 9 + 1}ABC', i, i * 3))
        top.update()
        tree.delete(*tree.get_children(''))
        canvas = tk.Canvas(top, width=400, height=200)
        canvas.pack()
        for i in range(1200):
            canvas.create_line(i % 400, 0, (i * 7) % 400, 200)
        top.update()
        sum(sorted(str(i * 7919 % 10007) for i in range(20000)) and [0])
    finally:
        top.destroy()
    return time.perf_counter() - t


def measure(root, runs=RUNS):
    """ -> the median seconds of calib_work over runs rounds """
    calib_work(root)                              # warm-up: fonts, styles
    times = sorted(calib_work(root) for _ in range(int(runs)))
    return times[len(times) // 2]


def calib_factor(root):
    """ -> (factor >= 1.0, text for the note/skip) """
    forced = os.environ.get('POPT_FUNK_TK_CALIB', '').strip()
    if forced:
        f = max(1.0, float(forced))
        return f, f'calibration forced x{f:.2f}'
    m = measure(root)
    f = max(1.0, m / REF_S)
    return f, f'calibration {m * 1000:.0f} ms / ref {REF_S * 1000:.0f} ms = x{f:.2f}'


def too_slow(factor):
    return factor > MAX_FACTOR


def judge(name, first, worst, first_limit, call_limit, factor):
    """ the bounds scaled -> list of failures (empty = within) """
    bad = []
    if first > first_limit * factor:
        bad.append(f'{name}: first picture {first * 1000:.0f} ms > {first_limit * 1000:.0f} x{factor:.2f}')
    if worst > call_limit * factor:
        bad.append(f'{name}: Tk call {worst * 1000:.0f} ms > {call_limit * 1000:.0f} x{factor:.2f}')
    return bad
