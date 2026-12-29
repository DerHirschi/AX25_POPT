"""
Station alarm settings in the MH window, tab DX alarm (U5, gap audit R42): 'rarely heard' (on by default) could
only be switched off by an import or a remote PRP admin. Two rows below the DX alarm fields:
  1. rarely heard on/off, on at most N of the last M days; unknown stations (not in the user DB); at most once
     per station every n hours; at most n alarms per hour
  2. call patterns always / never alarm (core/call_pattern, comma or space separated)
Values go through MyHeard.set_alarm_cfg (checks ranges, applies, stores); a rejected value shows the stored one
again. Cores without these keys show the fields disabled.
"""
import tkinter as tk
from tkinter import ttk

SPINS = (('parm_rare_days', 'sta_rare_days', 0, 30, 3), ('parm_rare_window', 'sta_rare_window', 7, 62, 3),
         ('parm_alarm_per_call_h', 'sta_per_call_h', 0, 168, 4), ('parm_alarm_flood_h', 'sta_flood_h', 1, 1000, 5))
CHECKS = (('parm_rare_alarm', 'sta_rare'), ('parm_unknown_alarm', 'sta_unknown'))
LISTS = (('alarm_white', 'sta_white'), ('alarm_black', 'sta_black'))


def split_patterns(text: str) -> list:
    return [p for p in str(text or '').replace(',', ' ').replace(';', ' ').split() if p]


def join_patterns(values) -> str:
    return ', '.join(str(v) for v in (values or ()))


class StationAlarmFields:
    def __init__(self, master, tr, get_mh, apply_cfg, bind_typed):
        self._get_mh = get_mh
        self._apply = apply_cfg
        self.vars = {}
        mh = get_mh()
        supported = all(hasattr(mh, key) for key, *_r in SPINS + CHECKS + LISTS)
        state = 'normal' if supported else 'disabled'
        row1 = ttk.Frame(master)
        row1.pack(side='top', fill='x', pady=(4, 0))
        ttk.Label(row1, text=tr('sta_title')).pack(side='left', padx=(0, 8))
        for key, text_key in CHECKS[:1]:
            self._check(row1, key, tr(text_key), state)
        for key, text_key, low, high, width in SPINS[:2]:
            self._spin(row1, key, tr(text_key), low, high, width, state, bind_typed)
        self._check(row1, CHECKS[1][0], tr(CHECKS[1][1]), state, padx=(16, 0))
        for key, text_key, low, high, width in SPINS[2:]:
            self._spin(row1, key, tr(text_key), low, high, width, state, bind_typed)
        row2 = ttk.Frame(master)
        row2.pack(side='top', fill='x', pady=(2, 4))
        for key, text_key in LISTS:
            ttk.Label(row2, text=tr(text_key) + ' ').pack(side='left', padx=(0 if key == 'alarm_white' else 16, 0))
            var = tk.StringVar(master)
            entry = ttk.Entry(row2, textvariable=var, width=28, state=state)
            entry.pack(side='left')
            for seq in ('<FocusOut>', '<Return>', '<KP_Enter>'):
                entry.bind(seq, lambda _e, k=key: self._set_list(k), add='+')
            self.vars[key] = var
        self.supported = supported
        self.load()

    def _check(self, master, key, text, state, padx=(0, 0)):
        var = tk.BooleanVar(master)
        ttk.Checkbutton(master, text=text, variable=var, state=state,
                        command=lambda: self._set(key, bool(var.get()))).pack(side='left', padx=padx)
        self.vars[key] = var

    def _spin(self, master, key, text, low, high, width, state, bind_typed):
        ttk.Label(master, text=' ' + text + ' ').pack(side='left')
        var = tk.StringVar(master)
        spin = ttk.Spinbox(master, from_=low, to=high, increment=1, width=width, textvariable=var, state=state,
                           command=lambda: self._set_int(key, low, high))
        spin.pack(side='left')
        bind_typed(spin, lambda _e=None: self._set_int(key, low, high))
        spin.bind('<FocusOut>', lambda _e: self.load(), add='+')     # an unfinished value shows the stored one
        self.vars[key] = var

    def load(self):
        mh = self._get_mh()
        if not self.supported:
            return
        if getattr(mh, 'alarm_loaded', True) is False:
            # TW-176/2 (R82): the core's values are not here yet - empty, not the stand-ins (the window locks us)
            for key, var in self.vars.items():
                var.set(False if isinstance(var, tk.BooleanVar) else '')
            return
        for key, *_r in CHECKS:
            self.vars[key].set(bool(getattr(mh, key)))
        for key, *_r in SPINS:
            self.vars[key].set(str(getattr(mh, key)))
        for key, _t in LISTS:
            self.vars[key].set(join_patterns(getattr(mh, key)))

    def _set(self, key, value):
        if not self._apply({key: value}):
            self.load()

    def _set_int(self, key, low, high):
        text = self.vars[key].get().strip()
        if not text.isdigit() or not low <= int(text) <= high:
            return                          # typing in progress ('3' on the way to '30'): nothing applied yet
        if int(text) != getattr(self._get_mh(), key, None):
            self._set(key, int(text))

    def _set_list(self, key):
        value = split_patterns(self.vars[key].get())
        if value != list(getattr(self._get_mh(), key, []) or []):
            self._set(key, value)
        self.load()
