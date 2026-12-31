"""
The steps of one side (PRIO 176), in the Tk thread of the main window: for each window key open, settle, take,
close; one JSON file per window in <out>/<side>/. Per window: Tk callback errors, WARNING/ERROR log lines of the
PoPT logger, Tk rounds over SLOW_S (a heartbeat every HEART_S that came late).

Settle: a take every TAKE_S; done when STABLE takes in a row are equal after SETTLE_MIN_S, at the latest after
SETTLE_MAX_S (KOORDINATION>TESTWACHE-132: no fixed waiting time).

Serve mode (keys None): the steps come one by one from <out>/cmd/<n>.key (n = 1, 2, ...), each answered with
<out>/<side>/<n>.done; the key '__quit__' ends (done()). So one core serves a whole test class, one test method
per window (tests/gui_compare/run.Pair).
"""
import json
import logging
import os
import time
import tkinter as tk
import traceback

from gui_compare import snap
from gui_compare.windows import opener

NOTE_NAME = 'gcv20_unread_note'          # gui/guiMain/unread_note.NOTE_NAME (GCV-20)

START_S = float(os.environ.get('GC_START_S', '2'))
SETTLE_MIN_S = float(os.environ.get('GC_SETTLE_MIN_S', '1'))     # run.Pair: 4 s over the slow line
SETTLE_MAX_S = float(os.environ.get('GC_SETTLE_MAX_S', '15'))
TAKE_S = 0.4
STABLE = 2
QUIT = '__quit__'
HEART_S = 0.1
SLOW_S = 0.5
LIVE_STEPS = ('do:hold:', 'do:take:', 'do:press:', 'do:release')
PRESS_S = 5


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


def _band(gui) -> dict:
    """ GUI-2-176: the lost-connection band of a remote main window - packed?, its text and button text """
    link = getattr(gui, 'remote_link', None)
    banner = getattr(link, 'banner', None)
    if banner is None:
        return {}
    try:
        button = str(banner.button.cget('text'))
    except (tk.TclError, AttributeError):
        button = ''
    return {'shown': bool(getattr(banner, 'shown', False)), 'text': str(getattr(banner, 'text', '')),
            'button': button, 'lost': bool(getattr(link, 'lost', False))}


def _alive(w) -> bool:
    try:
        return bool(w.winfo_exists())
    except tk.TclError:
        return False


class Drive:
    def __init__(self, gui, side: str, out: str, keys, done):
        self.gui, self.side, self.done = gui, side, done
        self.serve = keys is None
        self.keys = [] if keys is None else list(keys)
        self.out, self.n = out, 0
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
        self._quiet_dialogs()

    def _quiet_dialogs(self):
        """ a question box would hold the steps (closing an editor): answered 'no' at once and noted """
        from tkinter import messagebox

        def answer(name, value):
            def box(*a, **kw):
                self.note('dialogs', f'{name}: {str(a[:2])[:200]}')
                return value
            return box
        for name in ('askyesno', 'askokcancel', 'askretrycancel', 'askquestion', 'askyesnocancel'):
            setattr(messagebox, name, answer(name, 'no' if name == 'askquestion' else False))
        for name in ('showinfo', 'showwarning', 'showerror'):
            setattr(messagebox, name, answer(name, 'ok'))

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
        if self.serve:
            if self.n:
                open(os.path.join(self.dir, f'{self.n}.done'), 'w').close()
            path = os.path.join(self.out, 'cmd', f'{self.n + 1}.key')
            if not os.path.exists(path):
                self.root.after(100, self._wait_cmd)
                return
            self.n += 1
            with open(path) as fh:
                key = fh.read().strip()
            if key == QUIT:
                self.done()
                return
        else:
            if not self.keys:
                self.done()
                return
            key = self.keys.pop(0)
        self.current = key
        if key.startswith(LIVE_STEPS):
            self._live(key)
            return
        if key.startswith('do:'):
            self._action(key)
            return
        open_fn, page = opener(key)
        before = set(map(str, _toplevels(self.root)))
        t0 = time.monotonic()
        try:
            got = open_fn(self.gui)
        except Exception as ex:
            self.note('errors', f'open: {ex!r}\n{traceback.format_exc()[-1200:]}')
            self._write(key, {'rows': [], 'open_error': repr(ex)})
            self.root.after(200, self._next)
            return
        self.root.after(int(TAKE_S * 1000), lambda: self._settle(key, page, got, before, t0, None, 0))

    # ---- live updates (KOORDINATION>TESTWACHE-204): a window held open over several steps, taken without reopening
    def _live(self, key):
        """ 'do:hold:<key>@<side>' opens <key> (any key of windows.opener) and keeps it after its settle (the take is
            written as usual); 'do:take:<key>@<side>' one take of the held window, at once (no settle); 'do:press:
            <key>@<side>' its save / OK as the button calls it (actions.KEY_SAVE), written 5 s later (the core's answer
            and a dialog in); 'do:release' closes every held window. Without '@<side>' both sides do the step """
        step, _, rest = key[3:].partition(':')
        target, side = rest, ''
        head, at, tail = rest.rpartition('@')
        if at and tail in ('local', 'remote'):
            target, side = head, tail
        if side and side != self.side:
            self._write(key, {'rows': [], 'skipped': True})
            self.root.after(50, self._next)
            return
        held = self.__dict__.setdefault('held', {})
        try:
            if step == 'hold':
                if target in held:
                    self._release_one(target)
                open_fn, page = opener(target)
                before = set(map(str, _toplevels(self.root)))
                t0 = time.monotonic()
                got = open_fn(self.gui)
                held[target] = {'page': page, 'got': got, 'before': before, 'win': None}
                self.root.after(int(TAKE_S * 1000), lambda: self._settle(key, page, got, before, t0, None, 0,
                                                                         keep=target))
                return
            if step == 'take':
                self._write(key, self._take_held(target))
            elif step == 'press':
                self._press_held(key, target)
                return
            elif step == 'release':
                for name in list(held):
                    self._release_one(name)
                self._write(key, {'rows': []})
            else:
                raise KeyError(step)
        except Exception as ex:                        # noqa: BLE001 - goes into the result
            self.note('errors', f'{step} {target}: {ex!r}\n{traceback.format_exc()[-1200:]}')
            self._write(key, {'rows': [], 'live_error': repr(ex)})
        self.current = '_between'
        self.root.after(50, self._next)

    def _take_held(self, target) -> dict:
        h = self.held.get(target)
        if h is None:
            return {'rows': [], 'not_held': True}
        win, part, _new = self._target(h['page'], h['got'], h['before'])
        win = h['win'] or win
        if win is not None and not _alive(win):
            return {'rows': [], 'found': False, 'gone': True, 'title': ''}
        try:
            rows = snap.snapshot(part) if part is not None else []
        except tk.TclError as ex:
            rows = [['.', 'error', repr(ex)]]
        busy = getattr(win, 'busy', None)
        return {'rows': rows, 'found': part is not None, 'at': time.time(),
                'busy': bool(busy()) if callable(busy) else False,
                'title': win.title() if win is not None else '',
                'main_title': self.root.title(), 'band': _band(self.gui)}

    def _press_held(self, key, target):
        from gui_compare.actions import KEY_SAVE
        h = self.held.get(target)
        data = {'at': time.time()}
        if h is None:
            data['error'] = 'not held'
        else:
            win = h['win']
            holders = []
            page = h['page']
            if page and hasattr(win, 'page'):
                holders.append(win.page(page))
            holders.append(win)
            data['pressed'] = 'no save button'
            for holder in holders:
                fnc = next((getattr(holder, m) for m in KEY_SAVE if callable(getattr(holder, m, None))), None)
                if fnc is not None:
                    data['pressed'] = f'{type(holder).__name__}.{fnc.__name__}'
                    fnc()
                    break

        def done():
            self._write(key, {'rows': [], 'data': dict(data, alive=bool(h and h['win'] is not None
                                                                         and _alive(h['win'])))})
            self.current = '_between'
            self.root.after(50, self._next)
        self.root.after(PRESS_S * 1000, done)

    def _release_one(self, target):
        h = self.held.pop(target, None)
        if h is None:
            return
        new = [w for w in _toplevels(self.root) if str(w) not in h['before'] and _alive(w)]
        ws = new or ([h['win']] if h['win'] is not None and _alive(h['win']) else [])
        for w in ws:
            _close(w)
        self.root.after(300, lambda: [w.destroy() for w in ws if _alive(w)])

    def _action(self, key):
        """ 'do:<name>@<side>' (gui_compare/actions.py): the named step on that side, the other side skips """
        from gui_compare import actions, live  # noqa: F401 - live: its triggers into actions.ACTIONS
        name, _, side = key[3:].partition('@')
        if side and side != self.side:
            self._write(key, {'rows': [], 'skipped': True})
            self.root.after(50, self._next)
            return
        before = set(map(str, _toplevels(self.root)))
        state = {'done': False}

        def finish(data):
            if state['done']:
                return
            state['done'] = True
            self._write(key, {'rows': [], 'data': data})
            new = [w for w in _toplevels(self.root) if str(w) not in before]
            for w in new:
                _close(w)
            self.root.after(300, lambda: [w.destroy() for w in new if _alive(w)])
            self.current = '_between'
            self.root.after(300, self._next)
        try:
            actions.ACTIONS[name](self.gui, finish)
        except Exception as ex:                        # noqa: BLE001 - goes into the result
            self.note('errors', f'action {name}: {ex!r}\n{traceback.format_exc()[-1200:]}')
            finish({'error': repr(ex)})
            return
        self.root.after(int(actions.ACTION_S * 1000), lambda: finish({'error': 'action timeout'}))

    def _wait_cmd(self):
        if os.path.exists(os.path.join(self.out, 'cmd', f'{self.n + 1}.key')):
            self._next()
        else:
            self.root.after(100, self._wait_cmd)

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

    def _settle(self, key, page, got, before, t0, last, stable, keep=None):
        """ one take; a failure in it (the window destroyed mid-case: win.title() on a dead window, KOORDINATION>
            TESTWACHE-182) is this case's own error - noted, the case written, the steps go on (before: the exception
            in the after callback stopped the chain, the other side hung and all later cases failed) """
        try:
            self._settle_take(key, page, got, before, t0, last, stable, keep)
        except Exception as ex:                        # noqa: BLE001 - goes into the result
            self.note('errors', f'settle: {ex!r}\n{traceback.format_exc()[-1200:]}')
            self._write(key, {'rows': [], 'found': False, 'title': '', 'settle_error': repr(ex)})
            try:
                new = [w for w in _toplevels(self.root) if str(w) not in before]
            except tk.TclError:
                new = []
            for w in new:
                _close(w)
            self.root.after(300, lambda: [w.destroy() for w in new if _alive(w)])
            self.current = '_between'
            self.root.after(300, self._next)

    def _settle_take(self, key, page, got, before, t0, last, stable, keep=None):
        win, part, new = self._target(page, got, before)
        if win is not None and not _alive(win):        # destroyed during the case: nothing to take, not a crash
            gone = 'window destroyed during the case'
            if gone not in self.notes.get(key, {}).get('errors', []):
                self.note('errors', gone)
            win, part = None, None
        new = [w for w in new if _alive(w)]
        try:
            rows = snap.snapshot(part) if part is not None else []
            # GCV-20: a page of a window (routing tab, settings page): the window's note (unread_note.NOTE_NAME,
            # at its top) belongs to the page's take - the value comparison knows a noted window by it
            note = win.children.get(NOTE_NAME) if part is not None and part is not win and win is not None else None
            if note is not None:
                rows = rows + [[f'.{NOTE_NAME}', 'label', note.cget('text')]]
        except tk.TclError as ex:
            rows = [['.', 'error', repr(ex)]]
        age = time.monotonic() - t0
        stable = stable + 1 if rows == last else 0
        if rows != last:            # build time (value comparison, 30.12.): the take that first showed the end state
            self._built = age
        busy = getattr(win, 'busy', None)
        if callable(busy) and busy():   # GUI-300: a dialog still waiting for its answer (remote: a later round)
            stable = 0
        if (age >= SETTLE_MIN_S and stable >= STABLE - 1) or age >= SETTLE_MAX_S:
            self._write(key, {'rows': rows, 'settle_s': round(age, 1), 'found': part is not None,
                              'built_ms': int(1000 * getattr(self, '_built', age)),
                              'title': win.title() if win is not None and _alive(win) else ''})
            if keep is not None:                # do:hold: the window stays for the takes of the live test
                self.held[keep]['win'] = win
                self.current = '_between'
                self.root.after(50, self._next)
                return
            for w in new or ([win] if win is not None else []):
                _close(w)
            self.root.after(300, lambda ws=list(new or ([win] if win is not None else [])): [
                w.destroy() for w in ws if _alive(w)])
            self.current = '_between'
            self.root.after(300, self._next)
            return
        self.root.after(int(TAKE_S * 1000), lambda: self._settle(key, page, got, before, t0, rows, stable, keep))
