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
- Its settings (shown, countdown, the remembered pick) live in remote_gui.json (connect_model.SETTINGS), never
  the password.
- PRIO 160 / GUI-247: "Start without GUI" (HEADLESS) - a dialog shows where a remote GUI connects (nogui_model),
  warns when the remote GUI is off or would not start, tells how PoPT ends then. PoPT.py then starts the core as
  with --nogui in this process. The pick is remembered: the next countdown starts without GUI, but only when
  ready() says the remote GUI will run (SECURITY>KOORDINATION-719 MUSS 6: switched on as stored, no start problem,
  an admin login, the port free) - else the countdown starts locally WITH GUI and logs why (KOORDINATION>GUI-250 a);
  the countdown never switches the remote GUI on. Greyed while the first setup is missing (the wizard needs the
  window); a remembered pick is ignored then.
- Remote GUI off or not startable: the dialog offers to switch it on for this start only (MUSS 1-5, the layer of
  DEV-Core web/gui_runtime that PoPT.py hands in as choose/choice_problem): at the stored bind address when that
  has no start problem, else only 127.0.0.1; a button is greyed with its reason.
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
from gui.remote_connect import nogui_model as nm

LOCAL = 'local'
REMOTE = 'remote'
HEADLESS = nm.HEADLESS
NOGUI_WRAP = 440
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
    # KOORDINATION>GUI-2-138 (user 29.12.): switched on it comes always, also without a stored connection (local,
    # without GUI, new connection); it is off from the factory (connect_model._start_choice_on)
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


def run_choice(tr, store, factory, remote_start: bool = False, holder: str = '', window=None, nogui=None):
    """ the start choice on a root of its own -> (LOCAL, None), (REMOTE, (client, info, profile)),
        (HEADLESS, None) or None (closed). No display: (LOCAL, None) with a log line. holder: PID text of a local
        PoPT that runs ('' none; PoPT.py asks the instance lock). window: the window class (tests).
        nogui: None (no "start without GUI") or {'info': nogui_model.info_of(...) of the stored listener,
        'setup_missing': bool, 'ready': () -> '' or why (MUSS 6), 'choice_problem': (variant) -> '' or why,
        'choose': (variant) -> '' or why (switches on for this start), 'effective': (variant) -> info};
        the last three may be missing (no runtime layer: no switch on) """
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
        (window or StartChoice)(root, tr, store, factory, got.append, remote_start=remote_start, holder=holder,
                                **({'nogui': nogui} if nogui is not None else {}))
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

    def __init__(self, root, tr, store, factory, done, remote_start=False, holder='', clock=time.monotonic,
                 nogui=None):
        super().__init__(root)
        self._top, self._tr, self._store, self._factory, self._done = root, tr, store, factory, done
        self._holder = holder
        self._ended = False
        self._dialog = None
        self._nogui = nogui                 # PRIO 160: None = no "start without GUI"
        self._nogui_win = None
        self._nogui_ok = nogui is not None and not nogui.get('setup_missing') and not holder
        self.headless_picked = self._nogui_ok and store.setting('start_pick') == HEADLESS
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
        self._nogui_btn = None
        if nogui is not None:
            self._nogui_btn = ttk.Button(page, text=tr('rcon_start_nogui'), command=self.nogui)
            self._nogui_btn.grid(row=3, column=1, sticky='w', padx=(6, 0), pady=(6, 0))
            if not self._nogui_ok:
                self._nogui_btn.state(['disabled'])
                if nogui.get('setup_missing'):
                    Tooltip(self._nogui_btn, tr('rcon_nogui_setup'))
        self._left = ttk.Label(page, text='', wraplength=NOGUI_WRAP // 2)
        self._left.grid(row=3, column=2, sticky='w', padx=(6, 0), pady=(6, 0))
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
        key = 'rcon_start_countdown_nogui' if self.headless_picked else 'rcon_start_countdown'
        text = self._tr(key).format(left) if self.countdown.running else ''
        try:
            self._left.configure(text=text)
        except tk.TclError:
            pass        # window gone

    def _tick(self):
        self._job = None
        if self._ended:
            return
        if self.countdown.due() and self._dialog is None and self._nogui_win is None:
            if not self.headless_picked:
                logger.info('Start choice: nobody chose, starting locally')
                self.local()
                return
            why = nm.ready_of(self._nogui)
            if not why:
                logger.info('Start choice: nobody chose, starting without GUI (remembered)')
                self.headless()
                return
            # MUSS 6 / KOORDINATION>GUI-250 a: an unattended start always runs on - locally with GUI, the pick stays
            logger.warning(f"Start choice: the remembered start without GUI is dropped for this start, the remote "
                           f"GUI would not run ({why}) - starting locally with GUI")
            self._end((LOCAL, None))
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
        self._show_touched = True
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
        if self._ended or self._factory is None or self._nogui_win is not None:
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
        if self._nogui is not None and self._store.setting('start_pick') != nm.LOCAL:
            self._store.set_setting('start_pick', nm.LOCAL)
        self._end((LOCAL, None))

    # -------------------------------------------------------------- PRIO 160: without GUI
    def nogui(self):
        """ the dialog: where the remote GUI connects (or the warning), how PoPT ends, then start or back """
        if self._ended or not self._nogui_ok or self._dialog is not None:
            return None
        if self._nogui_win is not None:
            self._nogui_win.lift()
            return self._nogui_win
        self.countdown.stop()
        self._show_left()
        self._nogui_win = NoGuiDialog(self, self._tr, self._nogui, on_go=self.headless, on_back=self._nogui_back)
        return self._nogui_win

    def _nogui_back(self):
        self._nogui_win = None

    def headless(self):
        if self._ended or not self._nogui_ok:
            return
        if self._store.setting('start_pick') != HEADLESS:
            self._store.set_setting('start_pick', HEADLESS)
        # KOORDINATION>GUI-2-140 (user 29.12.): "without GUI" stores start_choice=True too - the choice comes again
        # at the next start (off from the factory, GUI-2-138); a box the user switched off here stays off
        if not getattr(self, '_show_touched', False) and self._store.setting('start_choice') is not True:
            self._store.set_setting('start_choice', True)
        self._end((HEADLESS, None))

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


class NoGuiDialog(tk.Toplevel):
    """ PRIO 160: before the start without GUI - the remote GUI addresses with TLS / in clear text and a copy
        button, or why it would not run, with "switch on for this start" (stored address / 127.0.0.1) and
        "without GUI anyway"; how PoPT ends """

    def __init__(self, master, tr, nogui, on_go, on_back, interfaces=None, pid=None):
        super().__init__(master)
        self._tr, self._nogui, self._on_go, self._on_back = tr, nogui, on_go, on_back
        self._interfaces, self._pid = interfaces, pid
        self.title(tr('rcon_nogui_title'))
        set_window_icon(self)
        self.resizable(False, False)
        self.transient(master)
        self._page = None
        self.protocol('WM_DELETE_WINDOW', self.back)
        self.bind('<Escape>', lambda _e: self.back())
        self.runtime = ''               # the variant switched on for this start ('' none)
        self.show(nogui['info'], nm.ready_of(nogui))

    def show(self, info, why: str):
        """ (re)build the page: info of the listener as it will run, why it would not run ('' it runs) """
        tr = self._tr
        if self._page is not None:
            self._page.destroy()
        page = self._page = ttk.Frame(self, padding=10)
        page.pack(fill=tk.BOTH, expand=True)
        self.why, self.lines = why, []
        self.switch_btns = {}
        if not why:
            reach = tr('rcon_nogui_reach_' + nm.reach(info))
            self.lines = [f'{a}  ({reach})' for a in nm.addresses(info['host'], info['port'],
                                                                   interfaces=self._interfaces)]
            ttk.Label(page, text=tr('rcon_nogui_addr'), wraplength=NOGUI_WRAP, justify=tk.LEFT).pack(anchor='w')
            box = tk.Text(page, height=len(self.lines), width=44, relief=tk.FLAT, wrap=tk.NONE)
            box.insert('1.0', '\n'.join(self.lines))
            box.configure(state=tk.DISABLED)       # selectable, not editable
            box.pack(anchor='w', fill=tk.X, pady=(4, 6))
            if self.runtime:
                ttk.Label(page, text=tr('rcon_nogui_runtime_note'), wraplength=NOGUI_WRAP,
                          justify=tk.LEFT).pack(anchor='w', pady=(0, 6))
        else:
            ttk.Label(page, text=why_text(tr, why), foreground='#b00000', wraplength=NOGUI_WRAP,
                      justify=tk.LEFT).pack(anchor='w', pady=(0, 6))
            self._switch_row(page, info)
        self.stop_text = tr('rcon_nogui_stop').format(os.getpid() if self._pid is None else self._pid)
        ttk.Label(page, text=self.stop_text, wraplength=NOGUI_WRAP, justify=tk.LEFT).pack(anchor='w')
        row = ttk.Frame(page)
        row.pack(anchor='w', pady=(8, 0))
        self.copy_btn = None
        if not why:
            self.copy_btn = ttk.Button(row, text=tr('rcon_nogui_copy'), command=self.copy)
            self.copy_btn.pack(side=tk.LEFT)
        self.go_btn = ttk.Button(row, text=tr('rcon_nogui_anyway' if why else 'rcon_start_nogui'), command=self.go)
        self.go_btn.pack(side=tk.LEFT, padx=(6, 0))
        ttk.Button(row, text=tr('rcon_nogui_back'), command=self.back).pack(side=tk.LEFT, padx=(6, 0))

    def _switch_row(self, page, info):
        """ MUSS 1-5: only when the stored listener is off or has a start problem and the runtime layer is there;
            the stored address only without a start problem, else 127.0.0.1 only (user F1) """
        problem_of, choose = self._nogui.get('choice_problem'), self._nogui.get('choose')
        if problem_of is None or choose is None or (info.get('on') and not info.get('problem')):
            return
        stored_why = problem_of(nm.STORED)
        variants = [nm.STORED] + ([nm.LOOPBACK] if stored_why and not nm.is_loopback(info.get('host')) else [])
        row = ttk.Frame(page)
        row.pack(anchor='w', pady=(0, 6))
        for variant in variants:
            why = stored_why if variant == nm.STORED else problem_of(variant)
            btn = ttk.Button(row, text=self._tr('rcon_nogui_on_' + variant),
                             command=lambda v=variant: self.switch_on(v))
            btn.pack(side=tk.LEFT, padx=(0, 6))
            if why:
                btn.state(['disabled'])
                Tooltip(btn, why_text(self._tr, why))
            self.switch_btns[variant] = btn

    def switch_on(self, variant: str):
        """ preview of the remote GUI switched on for this start: the addresses it will have. Nothing is switched
            yet - "start without GUI" does it (choose), "back" leaves everything as stored """
        effective = self._nogui.get('effective')
        info = effective(variant) if effective else self._nogui['info']
        self.runtime = variant
        self.show(info, '')

    def copy(self):
        self.clipboard_clear()
        self.clipboard_append('\n'.join(self.lines))

    def _close(self):
        try:
            self.destroy()
        except tk.TclError:
            pass            # gone already

    def back(self):
        self._close()
        self._on_back()

    def go(self):
        if self.runtime:
            why = self._nogui['choose'](self.runtime)      # MUSS 1-5: switched on here, audited by the layer
            if why:
                logger.warning(f'Start choice: remote GUI not switched on for this start ({self.runtime}): {why}')
                self.runtime = ''
                self.show(self._nogui['info'], why)
                return
        self._close()
        self._on_back()
        self._on_go()


def why_text(tr, why: str) -> str:
    """ a reason of nogui_model / the runtime layer for the dialog: own text for the known ones """
    if why in ('', nm.OFF):
        return tr('rcon_nogui_off')
    if why in (nm.NO_ADMIN, nm.PORT_BUSY):
        return tr('rcon_nogui_' + why)
    return tr('rcon_nogui_problem').format(why)
