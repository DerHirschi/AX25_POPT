"""
The steps of one side (PRIO 176), in the Tk thread of the main window: for each window key open, settle, take,
close; one JSON file per window in <out>/<side>/. Per window: Tk callback errors, WARNING/ERROR log lines of the
PoPT logger, Tk rounds over SLOW_S (a heartbeat every HEART_S that came late).

Settle: a take every TAKE_S; done when two takes after SETTLE_MIN_S are equal, at the latest after SETTLE_MAX_S.
"""
import json
import logging
import os
import time
import tkinter as tk
import traceback

from gui_compare import snap
from gui_compare.windows import WINDOWS

START_S = float(os.environ.get('GC_START_S', '4'))
SETTLE_MIN_S = 3.0
SETTLE_MAX_S = float(os.environ.get('GC_SETTLE_MAX_S', '25'))
TAKE_S = 1.0
HEART_S = 0.1
SLOW_S = 0.5


class _LogTap(logging.Handler):
    def __init__(self, drive):
        super().__init__(logging.WARNING)
        self.drive = drive

    def emit(self, record):
        try:
            self.drive.note('logs', f'{record.levelname} {record.module}: {record.getMessage()}'[:400])
        except Exception:       # never let the tap break logging
            pass


def _toplevels(root) -> list:
    out, stack = [], [root]
    while stack:
        w = stack.pop()
        for c in w.winfo_children():
            if c.winfo_class() == 'Toplevel':
                out.append(c)
            stack.append(c)
    return out


def _close(win):
    try:
        cmd = win.tk.call('wm', 'protocol', win._w, 'WM_DELETE_WINDOW')
        if cmd:
            win.tk.eval(cmd)
            return
    except tk.TclError:
        pass
    try:
        win.destroy()
    except tk.TclError:
        pass


class Drive:
    def __init__(self, gui, side: str, out: str, keys, done):
        self.gui, self.side, self.keys, self.done = gui, side, list(keys), done
        self.root = gui.main_win
        self.dir = os.path.join(out, side)
        os.makedirs(self.dir, exist_ok=True)
        self.current = '_start'
        self.notes = {}
        self._beat = None
        old = self.root.report_callback_exception

        def report(exc, val, tb):
            self.note('errors', ''.join(traceback.format_exception(exc, val, tb))[-1500:])
            old(exc, val, tb)
        self.root.report_callback_exception = report
        logging.getLogger('PoPT').addHandler(_LogTap(self))

    def note(self, what, text):
        self.notes.setdefault(self.current, {}).setdefault(what, []).append(text)

    def _heart(self):
        now = time.monotonic()
        if self._beat is not None and now - self._beat - HEART_S > SLOW_S:
            self.note('slow', round(now - self._beat - HEART_S, 2))
        self._beat = now
        self.root.after(int(HEART_S * 1000), self._heart)

    def start(self):
        self.root.after(int(HEART_S * 1000), self._heart)
        self.root.after(int(START_S * 1000), self._next)

    def _write(self, key, data):
        with open(os.path.join(self.dir, key.replace(':', '_') + '.json'), 'w', encoding='utf-8') as fh:
            json.dump(dict(data, key=key, side=self.side, **self.notes.get(key, {})), fh, indent=1)

    def _next(self):
        self._write('_start', {'rows': []}) if self.current == '_start' else None
        if not self.keys:
            self.done()
            return
        key = self.keys.pop(0)
        self.current = key
        opener, page = WINDOWS[key]
        before = set(map(str, _toplevels(self.root)))
        t0 = time.monotonic()
        try:
            got = opener(self.gui)
        except Exception as ex:
            self.note('errors', f'open: {ex!r}\n{traceback.format_exc()[-1200:]}')
            self._write(key, {'rows': [], 'open_error': repr(ex)})
            self.root.after(200, self._next)
            return
        self.root.after(int(TAKE_S * 1000), lambda: self._settle(key, page, got, before, t0, None, 0))

    def _target(self, page, got, before):
        new = [w for w in _toplevels(self.root) if str(w) not in before]
        win = got if isinstance(got, tk.Misc) else (new[0] if new else None)
        part = win
        if page is not None and win is not None:
            show = getattr(win, 'show_tab', None)
            if callable(show):
                show(page)
            get_page = getattr(win, 'page', None)
            part = get_page(page) if callable(get_page) else None
        return win, part, new

    def _settle(self, key, page, got, before, t0, last, stable):
        win, part, new = self._target(page, got, before)
        try:
            rows = snap.snapshot(part) if part is not None else []
        except tk.TclError as ex:
            rows = [['.', 'error', repr(ex)]]
        age = time.monotonic() - t0
        stable = stable + 1 if rows == last else 0
        if (age >= SETTLE_MIN_S and stable >= 1) or age >= SETTLE_MAX_S:
            self._write(key, {'rows': rows, 'settle_s': round(age, 1), 'found': part is not None,
                              'title': win.title() if win is not None else ''})
            for w in new or ([win] if win is not None else []):
                _close(w)
            self.current = '_between'
            self.root.after(500, self._next)
            return
        self.root.after(int(TAKE_S * 1000), lambda: self._settle(key, page, got, before, t0, rows, stable))
