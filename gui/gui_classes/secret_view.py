"""
Masked secrets of the remote GUI (Fern-GUI S4 secret_read; doc/protokolle/fern_gui.md 5.1 / 8, SKIZZE
FERN_ADMIN_TRANSPORT 5). Over the network the core answers secrets and addresses as '***' (leaks.REDACTED); a
window shows them so and offers "show": that asks the core again with reveal (audited there, at most 30 an hour,
StepUpRequired while gui.step_up is on). What came back is held here, only in memory, never in a cache, a log or
a file, and masked again on closing, when the window loses the focus and after HOLD_S. Locally nothing changes:
the local GUI gets the values as before and never shows the button.

SecretHold is Tk-free; MaskedValue is the small Tk part (a label and a button) a window puts where a secret is.
"""
import time
import tkinter as tk
from tkinter import ttk

from core.ui_port.leaks import REDACTED

HOLD_S = 60.0               # a revealed value is masked again after this (the window may ask again)
STEP_UP = 'StepUpRequired'  # error class of a reveal that needs the password again (fern_gui.md 7)


def error_kind(error) -> str:
    """ 'step_up' | 'refused' | 'failed' of a refused reveal (the error text of done(ok, error, value)) """
    text = str(error or '')
    if text.startswith(STEP_UP):            # the class first, as error_to_wire gives it (WEB>GUI-8)
        return 'step_up'
    if 'Refused' in text or 'refused' in text:
        return 'refused'
    return 'failed'


class SecretHold:
    """ the revealed values of one window: key -> value, each until HOLD_S after it came. mask_all() forgets every
        one (closing, focus lost). on_mask(keys) after values were forgotten. Never shows a value in repr or str. """

    def __init__(self, clock=time.monotonic, hold_s: float = HOLD_S, on_mask=None):
        self._clock = clock
        self._hold_s = float(hold_s)
        self._values = {}           # key -> (value, until)
        self.on_mask = on_mask

    def __repr__(self):
        return f'<SecretHold {len(self._values)} shown>'

    __str__ = __repr__

    def __len__(self):
        self.expire()
        return len(self._values)

    def put(self, key, value):
        self._values[key] = (value, self._clock() + self._hold_s)

    def shown(self, key) -> bool:
        self.expire()
        return key in self._values

    def get(self, key, masked=REDACTED):
        """ the value while it is shown, else the mask """
        self.expire()
        hit = self._values.get(key)
        return masked if hit is None else hit[0]

    def forget(self, key):
        if self._values.pop(key, None) is not None:
            self._masked([key])

    def mask_all(self):
        keys = list(self._values)
        self._values.clear()
        if keys:
            self._masked(keys)

    def expire(self) -> list:
        now = self._clock()
        keys = [k for k, (_v, until) in self._values.items() if until <= now]
        for key in keys:
            del self._values[key]
        if keys:
            self._masked(keys)
        return keys

    def _masked(self, keys):
        if callable(self.on_mask):
            self.on_mask(list(keys))


def bind_mask(win, hold: SecretHold, tick_ms: int = 1000):
    """ the window masks again when it goes, when the focus left it (not to one of its own widgets) and every
        tick_ms the expired ones; returns a stop() for a window that ends the hold itself """
    state = {'after': None, 'on': True}

    def focus_out(_event=None):
        def check():
            try:
                focus = win.focus_get()
            except (tk.TclError, KeyError):
                focus = None
            if focus is None or focus.winfo_toplevel() is not win:
                hold.mask_all()
        try:
            win.after_idle(check)
        except tk.TclError:
            hold.mask_all()

    def tick():
        state['after'] = None
        if not state['on']:
            return
        hold.expire()
        try:
            state['after'] = win.after(tick_ms, tick)
        except tk.TclError:
            hold.mask_all()

    def gone(event=None):
        if event is not None and event.widget is not win:
            return
        stop()

    def stop():
        state['on'] = False
        hold.mask_all()
        if state['after'] is not None:
            try:
                win.after_cancel(state['after'])
            except tk.TclError:
                pass                # the window is gone
            state['after'] = None

    win.bind('<FocusOut>', focus_out, add='+')
    win.bind('<Destroy>', gone, add='+')
    tick()
    return stop


class MaskedValue(ttk.Frame):
    """ a secret in a window: the value as the core gave it (locally: as it is), over the network '***' and a
        button "show". fetch(done) asks the core with reveal (ui_access) and calls done(ok, error, value) later in
        the Tk thread; on_refused(kind) ('step_up', 'refused', 'failed') lets the window say why. The revealed value
        lives in hold only, under key. may_reveal False (ui_access.may_reveal: below admin over the network): no
        button - the core would refuse it """

    def __init__(self, parent, hold: SecretHold, key, tr, remote: bool, value='', fetch=None, on_refused=None,
                 width: int = 20, may_reveal: bool = True):
        super().__init__(parent)
        self._hold, self._key, self._tr = hold, key, tr
        self._remote = bool(remote)
        self._value = value             # as the core gave it ('***' over the network)
        self._fetch, self._on_refused = fetch, on_refused
        self._asking = False
        self._var = tk.StringVar(self)
        ttk.Label(self, textvariable=self._var, width=width, anchor='w').pack(side=tk.LEFT, fill=tk.X, expand=True)
        self._btn = None
        if self._remote and callable(fetch) and may_reveal:
            self._btn = ttk.Button(self, text=tr('secret_show'), command=self.toggle)
            self._btn.pack(side=tk.LEFT, padx=(4, 0))
            from gui.gui_classes.guiCL_tooltip import Tooltip
            self._tip = Tooltip(self._btn, tr('secret_tip'))
        self.refresh()

    @property
    def masked(self) -> bool:
        return self._remote and not self._hold.shown(self._key)

    def set_value(self, value):
        """ a new answer of the core (redacted over the network): what was revealed of the old one goes """
        self._value = value
        self._hold.forget(self._key)
        self.refresh()

    def refresh(self):
        """ shows the mask or the value; called by the window after on_mask, too """
        try:
            if not self._remote:
                self._var.set(str(self._value))
            elif self._hold.shown(self._key):
                self._var.set(str(self._hold.get(self._key)))
                if self._btn is not None:
                    self._btn.configure(text=self._tr('secret_hide'))
            else:
                self._var.set(REDACTED)
                if self._btn is not None:
                    self._btn.configure(text=self._tr('secret_show'))
        except tk.TclError:
            pass                        # the window is going

    def toggle(self):
        if self._hold.shown(self._key):
            self._hold.forget(self._key)
            self.refresh()
            return
        if self._asking or not callable(self._fetch):
            return
        self._asking = True
        self._fetch(self._came)

    def _came(self, ok, error='', value=None):
        self._asking = False
        try:
            alive = bool(self.winfo_exists())
        except tk.TclError:
            alive = False
        if not alive:
            return                      # closed meanwhile: the value is dropped here
        if ok:
            self._hold.put(self._key, value)
        elif callable(self._on_refused):
            self._on_refused(error_kind(error))
        self.refresh()


__all__ = ['HOLD_S', 'MaskedValue', 'SecretHold', 'STEP_UP', 'bind_mask', 'error_kind']
