"""Splash window at PoPT exit and port reinit (GUI-71, plan GUI-Ausbau §4).

The data come from gui/splash_model.py (Tk-free, thread safe). The listener on the core's ShutdownCoordinator
and ``add_line`` run in worker threads and only write into the model; the windows read it with ``after()`` in
the Tk thread (thread rule, AGENTS/wissen/GUI_LEITFADEN.md).

* Exit: ``SplashController.start_exit()`` (from guiMain._destroy_win) opens the window at once; it shows what
  PoPT closes ("Closing BBS" ...) and which service it waits for, with the time left. It goes with the main
  window.
* Port reinit: a small window opens only while a service makes the reinit wait (e.g. a BBS forward), and closes
  itself shortly after.
* GUI-90: start and exit splash look alike: PoPT logo on the left, no window frame (the frame showed an empty
  app icon), a 1 px edge in the text colour of the theme. Without the logo only the text; where the window
  manager refuses a frameless window it keeps its frame. Reinit windows keep their frame (they come up while
  the user works and name the port in the title bar).
  Never '-topmost' (review R25A): a frameless window on top of every program could neither be moved nor
  minimised, and at start it could hide a dialog. The exit window is transient to the main window and is lifted
  every LIFT_MS (X11 ignores transient for frameless windows; lift() takes no focus). If the shutdown hangs it
  closes itself after the disconnect time limit + EXIT_EXTRA_S (way out, R25A MUSS-1).
"""
import functools
import time
import tkinter as tk
from tkinter import ttk

from cfg.logger_config import logger
from cfg.popt_config import POPT_CFG
from fnc.str_fnc import get_strTab
from gui.popt_logo import logo_image, SPLASH_SIZE
from gui.splash_model import SplashState, ReinitWatch

POLL_MS = 200
WATCH_MS = 500
WRAP = 420
LIFT_MS = 2000
EXIT_EXTRA_S = 60           # exit window: closes itself this long after the disconnect time limit


def never_raises(fn):
    """Review R17b: the splash must never stop PoPT from closing or starting. Any error is logged, the caller goes
    on (default result None)."""
    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except Exception as ex:
            logger.error(f"Splash: {fn.__qualname__} failed: {ex!r}", exc_info=True)
            return None
    return wrapper


def _tr(key: str) -> str:
    return get_strTab(key, POPT_CFG.get_guiCFG_language())


def frameless(win) -> bool:
    """ No window frame (GUI-90). Call before the window is mapped (macOS needs that). A 1 px edge in the
    theme's text colour sets the window off from what lies behind it, light and dark. True when it took. """
    try:
        win.overrideredirect(True)
    except tk.TclError:
        return False
    try:
        style = ttk.Style(win)
        edge = style.lookup('TLabel', 'foreground') or style.lookup('.', 'foreground') or 'black'
        win.configure(background=edge)
    except tk.TclError:
        pass
    return True


def add_logo(parent, win):
    """ PoPT logo on the left of parent; None (and nothing shown) when it cannot be loaded. """
    image = logo_image(win, SPLASH_SIZE)
    if image is not None:
        ttk.Label(parent, image=image).pack(side='left', anchor='n', padx=(0, 16))
    return image


def exit_max_s(owner=None) -> float:
    """ How long the exit window may stay: the disconnect time limit (Settings > General) + EXIT_EXTRA_S.
        owner: the main window, its config mirror (R65 S2; without: the local mirror) """
    try:
        from gui.settings.general_model import shutdown_timeout
        from gui.guiMain.ui_access import mirror_of
        return float(shutdown_timeout(mirror_of(owner).get_CFG_by_key('shutdown_cfg'))) + EXIT_EXTRA_S
    except Exception:
        return 10.0 + EXIT_EXTRA_S


class SplashWin(tk.Toplevel):
    """Small window without buttons; reads a SplashState every POLL_MS."""

    def __init__(self, master, title: str, state: SplashState, plain: bool = False, max_s: float = None,
                 clock=time.monotonic):
        """plain: the look of the start splash - logo, no frame (GUI-90; the exit window).
        max_s: the window closes itself after that many seconds (way out when the shutdown hangs)."""
        super().__init__(master)
        self._state = state
        self._version = -1
        self._after = None
        self._clock = clock
        self._end = None if max_s is None else clock() + max_s
        self._next_lift = 0.0
        self.title(title)
        self.resizable(False, False)
        self.is_frameless = frameless(self) if plain else False
        try:
            self.transient(master)
        except tk.TclError:
            pass
        self.protocol('WM_DELETE_WINDOW', lambda: None)        # closes itself
        outer = ttk.Frame(self, padding=14)
        outer.pack(fill='both', expand=True, padx=1 if self.is_frameless else 0, pady=1 if self.is_frameless else 0)
        self.logo = add_logo(outer, self) if plain else None
        body = ttk.Frame(outer)
        body.pack(side='left', fill='both', expand=True)
        ttk.Label(body, text=title, font=(None, 12, 'bold')).pack(anchor='w')
        self._lines_var = tk.StringVar(self, value='')
        self._lines_lbl = ttk.Label(body, textvariable=self._lines_var, justify='left', wraplength=WRAP)
        self._lines_lbl.pack(anchor='w', pady=(8, 4))
        self._wait_var = tk.StringVar(self, value='')
        self._wait_lbl = ttk.Label(body, textvariable=self._wait_var, justify='left', wraplength=WRAP)
        self._wait_lbl.pack(anchor='w', pady=(8, 0))
        # always 'determinate': the bar's own Tcl timer (start()) outlives a window the main window takes with it
        self._bar = ttk.Progressbar(body, orient='horizontal', length=WRAP, mode='determinate', maximum=1000)
        self._bar.pack(fill='x', pady=(8, 0))
        self._spin = 0              # running value while there is no deadline to show
        self._center(master)
        self._poll()

    @property
    def state(self) -> SplashState:
        return self._state

    def _center(self, master):
        try:
            self.update_idletasks()
            w, h = self.winfo_reqwidth(), self.winfo_reqheight()
            x = master.winfo_rootx() + max(0, (master.winfo_width() - w) // 2)
            y = master.winfo_rooty() + max(0, (master.winfo_height() - h) // 3)
            self.geometry(f'+{x}+{y}')
            self.lift()
        except tk.TclError:
            pass

    def _poll(self):
        self._after = None
        try:
            now = self._clock()
            if self._end is not None and now >= self._end:
                self.destroy()                      # the shutdown hangs: do not stay in front for ever
                return
            if self.is_frameless and now >= self._next_lift:
                self._next_lift = now + LIFT_MS / 1000
                self.lift()                         # above the main window on X11 too; takes no focus
            self.show(self._state.snapshot())
            self._after = self.after(POLL_MS, self._poll)
        except tk.TclError:
            pass                                    # window is gone

    def show(self, snap: dict):
        if snap['fraction'] is None or not snap['waiting']:
            self._spin = (self._spin + 50) % 1050          # "still working" without a time to show
            self._bar.configure(value=self._spin)
        if snap['version'] == self._version:
            return
        self._version = snap['version']
        self._lines_var.set('\n'.join(snap['lines']))
        if snap['lines']:
            self._lines_lbl.pack(anchor='w', pady=(8, 4), before=self._wait_lbl)
        else:
            self._lines_lbl.pack_forget()      # reinit: no lines, no empty gap
        wait = []
        if snap['waiting']:
            head = _tr('splash_wait')
            if snap['remaining'] is not None:
                head += ' ' + _tr('splash_left').format(int(round(snap['remaining'])))
            wait.append(head)
            wait.extend('• ' + t for t in snap['waiting'])
        if snap['forced']:
            wait.append(_tr('splash_forced').format(', '.join(snap['forced'])))
        self._wait_var.set('\n'.join(wait))
        if snap['fraction'] is not None and snap['waiting']:
            self._bar.configure(value=int(snap['fraction'] * 1000))

    def destroy(self):
        if self._after is not None:
            try:
                self.after_cancel(self._after)
            except tk.TclError:
                pass
            self._after = None
        super().destroy()


class StartSplash:
    """Start of the GUI (GUI-71): the main window is withdrawn while it is built (about 2-6 s, mostly icons);
    this small window says what happens. Built before the main loop runs, so it is drawn with
    update_idletasks() only (no events are processed during the init)."""

    @never_raises
    def __init__(self, main_win, version: str = ''):
        self._win = None
        self._step_var = None
        self.logo = None
        self.is_frameless = False
        try:
            win = tk.Toplevel(main_win)
            win.title(_tr('splash_start_title'))
            win.resizable(False, False)
            self.is_frameless = frameless(win)            # GUI-90: no frame with an empty app icon
            frame = ttk.Frame(win, padding=16)
            frame.pack(fill='both', expand=True, padx=1 if self.is_frameless else 0,
                       pady=1 if self.is_frameless else 0)
            # PRIO 33: the logo on the left (small copy, see gui/popt_logo.py); without it only the text
            self.logo = add_logo(frame, win)
            body = ttk.Frame(frame)
            body.pack(side='left', fill='both', expand=True)
            ttk.Label(body, text=_tr('splash_start_title'), font=(None, 12, 'bold')).pack(anchor='w')
            if version:
                ttk.Label(body, text=version).pack(anchor='w')
            self._step_var = tk.StringVar(win, value='')
            ttk.Label(body, textvariable=self._step_var, width=40).pack(anchor='w', pady=(10, 0))
            win.update_idletasks()
            x = max(0, (win.winfo_screenwidth() - win.winfo_reqwidth()) // 2)
            y = max(0, (win.winfo_screenheight() - win.winfo_reqheight()) // 3)
            win.geometry(f'+{x}+{y}')
            win.lift()
            self._win = win
            self._draw()
        except tk.TclError as ex:
            logger.debug(f"Splash: start window failed: {ex!r}")

    def _draw(self):
        try:
            self._win.update_idletasks()
        except (tk.TclError, AttributeError):
            pass

    @never_raises
    def step(self, text_key: str):
        if self._win is None:
            return
        self._step_var.set(_tr(text_key))
        self._draw()

    @never_raises
    def close(self):
        if self._win is not None:
            try:
                self._win.destroy()
            except tk.TclError:
                pass
            self._win = None


class SplashController:
    """One per main window: listener on the shutdown coordinator, exit window, reinit windows."""

    def __init__(self, main_win, coordinator=None, owner=None):
        self._main_win = main_win
        self._owner = owner         # the main window (PoPT_GUI_Main): its config mirror (R65 S2)
        self._coordinator = coordinator
        self.exit_state = None
        self._exit_win = None
        self._reinit = ReinitWatch()
        self._reinit_wins = {}
        self._watch_after = None
        if coordinator is not None and hasattr(coordinator, 'add_listener'):
            coordinator.add_listener(self.on_event)
        self._watch_after = main_win.after(WATCH_MS, self._watch)

    # ---- any thread
    @never_raises
    def on_event(self, event):
        """ShutdownCoordinator listener: only writes into the models."""
        state = self.exit_state
        if state is not None and state.on_event(event):
            return
        self._reinit.on_event(event)

    @never_raises
    def add_line(self, text):
        """A system line (sysmsg_to_gui); shown only while the exit window is open."""
        state = self.exit_state
        if state is not None:
            state.add_line(text)

    # ---- Tk thread
    @never_raises
    def start_exit(self):
        if self.exit_state is not None:
            return
        self.exit_state = SplashState(scope=None)
        for win in list(self._reinit_wins.values()):
            self._destroy_win(win)
        self._reinit_wins.clear()
        try:
            self._exit_win = SplashWin(self._main_win, _tr('splash_exit_title'), self.exit_state, plain=True,
                                       max_s=exit_max_s(self._owner))
        except tk.TclError as ex:
            logger.debug(f"Splash: exit window failed: {ex!r}")

    def _watch(self):
        self._watch_after = None
        if self.exit_state is not None:
            return                                  # exit: only the exit window
        try:
            self._watch_once()
        except Exception as ex:                     # never stop watching for one bad round (review R17b)
            logger.error(f"Splash: reinit watch failed: {ex!r}", exc_info=True)
        try:
            if self._main_win.winfo_exists():
                self._watch_after = self._main_win.after(WATCH_MS, self._watch)
        except tk.TclError:
            pass                                    # main window is gone

    def _watch_once(self):
        wanted = set(self._reinit.wanted())
        for port_id in [p for p in self._reinit_wins if p not in wanted]:
            self._destroy_win(self._reinit_wins.pop(port_id))
        for port_id in wanted:
            state = self._reinit.state(port_id)
            win = self._reinit_wins.get(port_id)
            if win is not None and win.state is not state:          # a new reinit of the same port
                self._destroy_win(self._reinit_wins.pop(port_id))
            if port_id not in self._reinit_wins and state is not None:
                self._reinit_wins[port_id] = SplashWin(
                    self._main_win, _tr('splash_reinit_title').format(port_id), state)
        self._reinit.forget_done()

    @staticmethod
    def _destroy_win(win):
        try:
            win.destroy()
        except tk.TclError:
            pass

    @never_raises
    def close(self):
        if self._coordinator is not None and hasattr(self._coordinator, 'remove_listener'):
            self._coordinator.remove_listener(self.on_event)
        if self._watch_after is not None:
            try:
                self._main_win.after_cancel(self._watch_after)
            except tk.TclError:
                pass
            self._watch_after = None
