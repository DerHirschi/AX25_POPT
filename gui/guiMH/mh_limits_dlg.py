"""
MH limits (gap audit R43, KOORDINATION>STATISTIK-52 / Config L9): mh_cfg parm_mh_max_entries/_routes/_to_calls
had a schema entry but no field - reachable only by a remote PRP admin, not locally. Dialog from the MH tab
(button 'Limits …'). Values are clamped like ax25MHList.mh_limits; the MH takes them over at its next task run
(mh_trim_task compares the limits and trims at once).
R67: the core's mh_cfg (cfg.get / cfg.set, gui/guiMain/core_cfg_area), never a local config - with a remote GUI
that was the file of the GUI's computer. The dialog closes when the core took the values.
"""
import tkinter as tk
from tkinter import ttk

from ax25.ax25_util.mh_retention import MH_LIMITS, mh_limits
from gui.guiMain.core_cfg_area import AreaDialog

CFG_KEY = 'mh_cfg'

TEXT_KEYS = {'parm_mh_max_entries': 'mh_lim_entries', 'parm_mh_max_routes': 'mh_lim_routes',
             'parm_mh_max_to_calls': 'mh_lim_to_calls'}


def current(mh_cfg) -> dict:
    """ the limits of a stored mh_cfg (the core's value), clamped; factory values without it """
    try:
        return dict(zip((key for key, *_ in MH_LIMITS), mh_limits(mh_cfg if isinstance(mh_cfg, dict) else {})))
    except Exception:       # noqa: BLE001  a broken section: factory values
        return dict(zip((key for key, *_ in MH_LIMITS), mh_limits({})))


class MHLimitsDialog(AreaDialog, tk.Toplevel):
    def __init__(self, master, tr, owner=None):
        """ owner: the window that reaches the main window's client (default master) """
        super().__init__(master)
        self.title(tr('mh_lim_title'))
        self.transient(master)
        self.resizable(False, False)
        values = current(None)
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
        save = ttk.Button(buttons, text=tr('save'), command=self.save)
        save.pack(side=tk.RIGHT, padx=(0, 6))
        self.bind('<Escape>', lambda _e: self.destroy())
        self._area_start(owner if owner is not None else master, CFG_KEY, save, tr)

    def _area_fill(self, value):
        for key, val in current(value).items():
            self.vars[key].set(str(val))

    def defaults(self):
        for key, default, _low, _high in MH_LIMITS:
            self.vars[key].set(str(default))

    def save(self) -> dict:
        """ mh_cfg as sent to the core (cfg.set; the other keys stay as the core has them); the dialog closes
        when the core took it """
        stored = self.area.value
        new = dict(stored) if isinstance(stored, dict) else {}
        old = current(stored)
        raw = {}
        for key, var in self.vars.items():
            try:
                raw[key] = int(str(var.get()).strip())
            except ValueError:
                raw[key] = old[key]                 # not a number: the stored value stays
        new.update(zip((key for key, *_ in MH_LIMITS), mh_limits(raw)))       # clamped
        self._area_save(new)
        return new
