"""
Retention of the port statistic (S2b, POPT_CFG 'stat_compaction', DEV-Config e916ff42): minutes older than N days
become hour rows, hours older than M days day rows, in the night job (core/statistics/compaction). 0 = never.
Statistics window, menu Data -> Retention … . Small dialog, no scrolling.
R67: read from and written to the core (gui/guiMain/core_cfg_area: cfg.get / cfg.set), never a local config -
with a remote GUI that was the file of the GUI's computer.
"""
import tkinter as tk
from tkinter import ttk

from core.statistics.retention_rules import CFG_KEY, KEEP_RANGE, compaction_cfg
from gui.guiMain.core_cfg_area import AreaDialog

FIELDS = (('minute_keep_days', 'stat_ret_minutes'), ('hour_keep_days', 'stat_ret_hours'))


def load_cfg(stored) -> dict:
    """ the stored section (the core's value) over the factory values """
    try:
        return compaction_cfg(stored)
    except Exception:       # a config without the section (before DEV-Config e916ff42): factory values
        return compaction_cfg(None)


class RetentionDialog(AreaDialog, tk.Toplevel):
    def __init__(self, master, tr, owner=None):
        """ owner: the window that reaches the main window's client (default master) """
        super().__init__(master)
        self.title(tr('stat_ret_title'))
        self.transient(master)
        self.resizable(False, False)
        cfg = load_cfg(None)
        frame = ttk.Frame(self, padding=10)
        frame.pack(fill=tk.BOTH, expand=True)
        self.vars = {}
        for row, (key, text_key) in enumerate(FIELDS):
            ttk.Label(frame, text=tr(text_key)).grid(row=row, column=0, sticky=tk.W, pady=2)
            var = tk.StringVar(self, value=str(cfg[key]))
            ttk.Spinbox(frame, from_=0, to=KEEP_RANGE[1], textvariable=var, width=6).grid(
                row=row, column=1, sticky=tk.W, padx=(8, 0), pady=2)
            self.vars[key] = var
        ttk.Label(frame, text=tr('stat_ret_hint'), foreground='grey').grid(
            row=len(FIELDS), column=0, columnspan=2, sticky=tk.W, pady=(4, 8))
        buttons = ttk.Frame(frame)
        buttons.grid(row=len(FIELDS) + 1, column=0, columnspan=2, sticky=tk.E)
        save = ttk.Button(buttons, text=tr('save'), command=self.save)
        save.pack(side=tk.LEFT, padx=(0, 6))
        ttk.Button(buttons, text=tr('cancel'), command=self.destroy).pack(side=tk.LEFT)
        self.bind('<Escape>', lambda _e: self.destroy())
        self._area_start(owner if owner is not None else master, CFG_KEY, save, tr)

    def _area_fill(self, value):
        cfg = load_cfg(value)
        for key, var in self.vars.items():
            var.set(str(cfg[key]))

    def save(self) -> dict:
        """ the section as sent to the core (cfg.set); the dialog closes when the core took it """
        old = load_cfg(self.area.value)
        raw = {}
        for key, var in self.vars.items():
            try:
                raw[key] = int(str(var.get()).strip())
            except ValueError:
                raw[key] = old[key]             # not a number: the stored value stays
        stored = self.area.value
        cfg = dict(stored) if isinstance(stored, dict) else {}     # unknown keys of a newer version stay
        cfg.update(compaction_cfg(raw))
        self._area_save(cfg)
        return cfg
