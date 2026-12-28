"""
N200 (user, KOORDINATION; sketch DEV-GUI/berichte/SKIZZE_N200_START_REMOTE.md): the start choice of PoPT - start the
station here (local) or log in to a stored remote PoPT (remote GUI, no core of this process).

- Shown only with GUI, no console tool, no --remote / --start-blocked / --start-local, not as a service, with a
  stored connection and its switch on (wanted()); --remote-start (the menu "end the station and start a remote
  session") shows it always, the connect dialog open at once. Everything else starts locally as before.
- It comes before the instance lock, the wizard and the core: no port is opened before the choice.
- A countdown (default 20 s, 0 = off) starts the station locally when nobody touches the window (autostart);
  any key or click stops it, a cancelled connect dialog starts it again. It never logs in by itself.
- Closing the choice (X, Esc) ends PoPT, nothing is started (F1). A local station that runs already greys
  "Start locally" (F5); the countdown is off then.
- Its two settings (shown, countdown) live in remote_gui.json (connect_model.SETTINGS), never the password.
Python >= 3.8; the model part (wanted, Countdown, profile_text) needs no display.
"""
import math
import os
import sys
import time
import tkinter as tk
from tkinter import ttk

from cfg.logger_config import logger
from gui.gui_classes.guiCL_tooltip import Tooltip
from gui.popt_logo import logo_label, set_window_icon
from gui.remote_connect import connect_dialog
from gui.remote_connect import connect_model as cm

LOCAL = 'local'
REMOTE = 'remote'
TICK_MS = 250


def wanted(args, gui: bool, tool: bool, store, service: bool = False) -> str:
    """ '' when the start choice is shown, else why not (for the log) """
    if not gui:
        return 'no GUI'
    if tool:
        return 'console tool'
    if getattr(args, 'remote', False):
        return '--remote'
    if getattr(args, 'start_local', False):
        return '--start-local'
    if getattr(args, 'start_blocked', False):
        return '--start-blocked'
    if service:
        return 'service'
    if getattr(args, 'remote_start', False):
        return ''
    if not store.profiles:
        return 'no stored connection'
    if not store.setting('start_choice'):
        return 'switched off'
    return ''


def profile_text(store, key: str) -> str:
    """ one stored connection as the choice shows it: call @ host:port, TLS """
    prof = cm.profile_of(store, key)
    call = prof.get('call') or '?'
    return f"{call} @ {key}{'  TLS' if prof.get('tls') else ''}"


class Countdown:
    """ seconds until the local start; 0 = off. clock: time.monotonic (a virtual one in the tests) """

    def __init__(self, seconds: int, clock=time.monotonic):
        self.seconds = max(0, int(seconds))
        self._clock = clock
        self._end = None

    def start(self):
        self._end = self._clock() + self.seconds if self.seconds > 0 else None

    def stop(self):
        self._end = None

    @property
    def running(self) -> bool:
        return self._end is not None

    def left(self) -> int:
        """ whole seconds left (rounded up), 0 when due or stopped """
        if self._end is None:
            return 0
        return max(0, math.ceil(self._end - self._clock()))

    def due(self) -> bool:
        return self._end is not None and self._clock() >= self._end


def under_service(env=None) -> bool:
    """ started by systemd - the same rule as core/restart.under_service (a test keeps both equal; the GUI does not
        import the core, S2) """
    env = os.environ if env is None else env
    return bool(env.get('INVOCATION_ID'))


START_BLOCKED = '--start-blocked'


def blocked_start(argv=None) -> bool:
    """ N200 KANN (DEV-Core): this PoPT was started with --start-blocked (an abbreviation argparse took, too) - a
        restart keeps it and starts the station blocked again, without the start choice (core/restart.next_args;
        a test keeps both equal, the GUI does not import the core, S2) """
    argv = sys.argv if argv is None else argv
    for token in list(argv)[1:]:
        name, eq, _value = str(token).partition('=')
        if not eq and name.startswith('--') and len(name) > len('--start-') and START_BLOCKED.startswith(name):
            return True
    return False


def save_settings(store):
    if not store._set:
        return
    try:
        store.save()
    except OSError as ex:
        logger.warning(f'Start choice: setting not kept ({type(ex).__name__})')


def run_choice(tr, store, factory, remote_start: bool = False, holder: str = '', window=None):
    """ the start choice on a root of its own -> (LOCAL, None), (REMOTE, (client, info, profile)) or None (closed).
        No display: (LOCAL, None) with a log line. holder: PID text of a local PoPT that runs ('' none; PoPT.py
        asks the instance lock). window: the window class (tests) """
    from gui.xft_emoji_guard import apply as xft_guard
    xft_guard()                 # R53: old libXft and colour emoji end the process at the first Tk root
    try:
        root = tk.Tk()
    except tk.TclError as ex:
        logger.warning(f'Start choice: no display ({ex}), starting locally')
        return LOCAL, None
    root.withdraw()
    set_window_icon(root, default=True)     # PRIO 136: the logo also in the dialogs and boxes of this root
    got = []
    try:
        (window or StartChoice)(root, tr, store, factory, got.append, remote_start=remote_start, holder=holder)
        root.mainloop()
    finally:
        connect_dialog._OPEN = None
        try:
            root.destroy()
        except tk.TclError:
            pass                # the root is gone already
        save_settings(store)
    return got[0] if got and got[0] is not None else None


class StartChoice(tk.Toplevel):
    """ the window; done(result) once, then the root's mainloop ends """

    def __init__(self, root, tr, store, factory, done, remote_start=False, holder='', clock=time.monotonic):
        super().__init__(root)
        self._top, self._tr, self._store, self._factory, self._done = root, tr, store, factory, done
        self._holder = holder
        self._ended = False
        self._dialog = None
        self._job = None
        self.title(tr('rcon_start_title'))
        set_window_icon(self)               # PRIO 136: the PoPT logo in the title bar
        self.resizable(False, False)
        seconds = 0 if holder else store.setting('start_countdown_s')
        self.countdown = Countdown(seconds, clock=clock)
        page = ttk.Frame(self, padding=10)
        page.pack(fill=tk.BOTH, expand=True)
        self._keys = list(store.profiles)
        self._texts = [profile_text(store, k) for k in self._keys]
        ttk.Label(page, text=tr('rcon_start_pick')).grid(row=0, column=0, columnspan=3, sticky='w')
        logo = logo_label(page)             # PRIO 136: small in the window, right of the choice
        if logo is not None:
            logo.grid(row=0, column=3, rowspan=4, sticky='ne', padx=(10, 0))
        self._pick = tk.StringVar(self)
        self._box = ttk.Combobox(page, textvariable=self._pick, values=self._texts, state='readonly', width=40)
        self._box.grid(row=1, column=0, columnspan=3, sticky='we', pady=(2, 6))
        if self._keys:
            last = store.last if store.last in self._keys else self._keys[0]
            self._pick.set(self._texts[self._keys.index(last)])
        self._connect_btn = ttk.Button(page, text=tr('rcon_start_connect'), command=self.connect)
        self._connect_btn.grid(row=2, column=0, sticky='w')
        self._new_btn = ttk.Button(page, text=tr('rcon_start_new'), command=self.new)
        self._new_btn.grid(row=2, column=1, sticky='w', padx=(6, 0))
        if factory is None or not self._keys:
            self._connect_btn.state(['disabled'])
        if factory is None:
            self._new_btn.state(['disabled'])
        self._local_btn = ttk.Button(page, text=tr('rcon_start_local'), command=self.local)
        self._local_btn.grid(row=3, column=0, sticky='w', pady=(6, 0))
        self._left = ttk.Label(page, text='')
        self._left.grid(row=3, column=1, columnspan=2, sticky='w', padx=(6, 0), pady=(6, 0))
        if holder:
            self._local_btn.state(['disabled'])
            self._left.configure(text=tr('rcon_start_local_running').format(holder))
        row = ttk.Frame(page)
        row.grid(row=4, column=0, columnspan=3, sticky='w', pady=(6, 0))
        ttk.Label(row, text=tr('rcon_start_countdown_set')).pack(side=tk.LEFT)
        self._secs = tk.StringVar(self, value=str(store.setting('start_countdown_s')))
        spin = ttk.Spinbox(row, from_=0, to=cm.START_COUNTDOWN_MAX_S, increment=5, width=5,
                           textvariable=self._secs)
        spin.pack(side=tk.LEFT, padx=(4, 0))
        Tooltip(spin, tr('rcon_start_countdown_tip'))
        self._secs.trace_add('write', lambda *_a: self._secs_changed())
        self._show = tk.BooleanVar(self, value=bool(store.setting('start_choice')))
        ttk.Checkbutton(page, text=tr('rcon_start_show'), variable=self._show,
                        command=self._show_changed).grid(row=5, column=0, columnspan=3, sticky='w', pady=(4, 0))
        self.protocol('WM_DELETE_WINDOW', self.close)
        self.bind('<Escape>', lambda _e: self.close())
        for seq in ('<ButtonPress>', '<KeyPress>'):
            self.bind(seq, lambda _e: self.touched(), add='+')
        if remote_start:
            self.after_idle(self.connect if self._keys and factory is not None else self.new)
        else:
            self.countdown.start()
        self._tick()

    # -------------------------------------------------------------- countdown
    def touched(self):
        """ a key or a click in the window: the user is there, nothing starts by itself """
        if self.countdown.running:
            self.countdown.stop()
            self._show_left()

    def _show_left(self):
        if self._holder:
            return
        left = self.countdown.left() if self.countdown.running else 0
        text = self._tr('rcon_start_countdown').format(left) if self.countdown.running else ''
        try:
            self._left.configure(text=text)
        except tk.TclError:
            pass        # window gone

    def _tick(self):
        self._job = None
        if self._ended:
            return
        if self.countdown.due() and self._dialog is None:
            logger.info('Start choice: nobody chose, starting locally')
            self.local()
            return
        self._show_left()
        self._job = self.after(TICK_MS, self._tick)

    # -------------------------------------------------------------- settings
    def _secs_changed(self):
        try:
            value = int(self._secs.get().strip())
        except ValueError:
            return
        self._store.set_setting('start_countdown_s', value)
        self.touched()

    def _show_changed(self):
        self._store.set_setting('start_choice', bool(self._show.get()))

    # -------------------------------------------------------------- choices
    def _key(self) -> str:
        text = self._pick.get()
        return self._keys[self._texts.index(text)] if text in self._texts else ''

    def connect(self):
        key = self._key()
        if not key:
            return self.new()
        return self._open(cm.profile_of(self._store, key))

    def new(self):
        return self._open({'host': '', 'port': cm.DEFAULT_PORT, 'tls': False, 'call': ''})

    def _open(self, profile):
        if self._ended or self._factory is None:
            return None
        self.countdown.stop()
        self.withdraw()
        self._dialog = connect_dialog.open_dialog(self._top, self._tr, self._store, factory=self._factory,
                                                  on_connected=self._connected, on_cancel=self._back,
                                                  profile=profile)
        return self._dialog

    def _connected(self, client, info, profile):
        self._dialog = None
        self._end((REMOTE, (client, info, profile)))

    def _back(self):
        """ the connect dialog was cancelled: the choice again, the countdown anew """
        self._dialog = None
        connect_dialog._OPEN = None
        if self._ended:
            return
        try:
            self.deiconify()
        except tk.TclError:
            return
        self.countdown.start()
        self._show_left()

    def local(self):
        if self._holder:
            return
        self._end((LOCAL, None))

    def close(self):
        self._end(None)

    def _end(self, result):
        if self._ended:
            return
        self._ended = True
        if self._job is not None:
            try:
                self.after_cancel(self._job)
            except tk.TclError:
                pass        # ran already
        self._done(result)
        try:
            self.destroy()
        except tk.TclError:
            pass            # gone already
        self._top.quit()
