"""
MH limits (gap audit R43, KOORDINATION>STATISTIK-52 / Config L9): mh_cfg parm_mh_max_entries/_routes/_to_calls
had a schema entry but no field - reachable only by a remote PRP admin, not locally. Dialog from the MH tab
(button 'Limits …'). Values are clamped like ax25MHList.mh_limits; the MH takes them over at its next task run
(mh_trim_task compares the limits and trims at once).
"""
import tkinter as tk
from tkinter import ttk

from ax25.ax25_util.mh_retention import MH_LIMITS, mh_limits

TEXT_KEYS = {'parm_mh_max_entries': 'mh_lim_entries', 'parm_mh_max_routes': 'mh_lim_routes',
             'parm_mh_max_to_calls': 'mh_lim_to_calls'}


def current(popt_cfg) -> dict:
    try:
        mh_cfg = popt_cfg.get_CFG_MH()
    except Exception:       # a config without the section: factory values
        mh_cfg = {}
    return dict(zip((key for key, *_ in MH_LIMITS), mh_limits(mh_cfg if isinstance(mh_cfg, dict) else {})))


class MHLimitsDialog(tk.Toplevel):
    def __init__(self, master, tr, popt_cfg):
        super().__init__(master)
        self._popt_cfg = popt_cfg
        self.title(tr('mh_lim_title'))
        self.transient(master)
        self.resizable(False, False)
        values = current(popt_cfg)
        frame = ttk.Frame(self, padding=10)
        frame.pack(fill=tk.BOTH, expand=True)
        ttk.Label(frame, text=tr('mh_lim_hint'), foreground='grey', wraplength=420, justify=tk.LEFT).grid(
            row=0, column=0, columnspan=2, sticky=tk.W, pady=(0, 6))
        self.vars = {}
        for row, (key, _default, low, high) in enumerate(MH_LIMITS, start=1):
            ttk.Label(frame, text=tr(TEXT_KEYS[key])).grid(row=row, column=0, sticky=tk.W, pady=2)
            var = tk.StringVar(self, value=str(values[key]))
            ttk.Spinbox(frame, from_=low, to=high, textvariable=var, width=8).grid(
                row=row, column=1, sticky=tk.E, padx=(10, 0), pady=2)
            self.vars[key] = var
        buttons = ttk.Frame(frame)
        buttons.grid(row=len(MH_LIMITS) + 1, column=0, columnspan=2, sticky=tk.EW, pady=(8, 0))
        ttk.Button(buttons, text=tr('ra_th_defaults'), command=self.defaults).pack(side=tk.LEFT)
        ttk.Button(buttons, text=tr('cancel'), command=self.destroy).pack(side=tk.RIGHT)
        ttk.Button(buttons, text=tr('save'), command=self.save).pack(side=tk.RIGHT, padx=(0, 6))
        self.bind('<Escape>', lambda _e: self.destroy())

    def defaults(self):
        for key, default, _low, _high in MH_LIMITS:
            self.vars[key].set(str(default))

    def save(self) -> dict:
        stored = self._popt_cfg.get_CFG_MH()
        new = dict(stored) if isinstance(stored, dict) else {}
        old = current(self._popt_cfg)
        raw = {}
        for key, var in self.vars.items():
            try:
                raw[key] = int(str(var.get()).strip())
            except ValueError:
                raw[key] = old[key]                 # not a number: the stored value stays
        new.update(zip((key for key, *_ in MH_LIMITS), mh_limits(raw)))       # clamped
        self._popt_cfg.set_CFG_MH(new)
        self.destroy()
        return new
