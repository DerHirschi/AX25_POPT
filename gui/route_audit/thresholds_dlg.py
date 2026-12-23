"""
Thresholds of the route audit rules (gap audit L4: POPT_CFG 'route_audit_cfg' had 16 values without a field).
Expert group in the route audit window (suggestions area, button 'Thresholds …'). Three columns of groups (the
third: BBS, PRIO 87), no scrolling (fit rules). Values are clamped like
cfg/route_audit_cfg.normalize_route_audit_cfg; the stored hidden
suggestions stay. Saving applies them to the running engine at once.
"""
import tkinter as tk
from tkinter import ttk

from cfg.route_audit_cfg import CFG_KEY, DEFAULTS, LIMITS, normalize_route_audit_cfg

# (group text key, [threshold keys]); text of a threshold: 'ra_th_<key>'
COLUMNS = (
    (('ra_th_g_general', ('window_days',)),
     ('ra_th_g_ax25', ('a1_direct_days', 'a2_min_tries', 'a2_bad_pct', 'a2_good_pct', 'a2_good_min',
                       'a3_dead_days'))),
    (('ra_th_g_netrom', ('n1_changes', 'n3_dead_h', 'n4_changes', 'n4_dests', 'n5_changes', 'n5_diff_pct')),
     ('ra_th_g_aprs', ('p1_max_hops', 'p2_share_pct', 'p2_silent_min'))),
    (('ra_th_g_bbs', ('b1_path_days', 'b1_partner_days', 'b2_max_hops', 'b2_gain', 'b4_err_h', 'b4_bad_pct',
                      'b4_min_tries', 'b5_queue_h', 'b5_tries', 'b5_queue_n')),),
)
KEYS = tuple(key for column in COLUMNS for _group, keys in column for key in keys)


def load_cfg(popt_cfg) -> dict:
    try:
        return normalize_route_audit_cfg(popt_cfg.get_CFG_by_key(CFG_KEY))
    except Exception:       # a config without the section: factory values
        return normalize_route_audit_cfg(None)


class ThresholdsDialog(tk.Toplevel):
    def __init__(self, master, tr, popt_cfg, on_saved=None):
        super().__init__(master)
        self._popt_cfg = popt_cfg
        self._on_saved = on_saved
        self.title(tr('ra_th_title'))
        self.transient(master)
        self.resizable(False, False)
        cfg = load_cfg(popt_cfg)
        frame = ttk.Frame(self, padding=10)
        frame.pack(fill=tk.BOTH, expand=True)
        ttk.Label(frame, text=tr('ra_th_hint'), foreground='grey', wraplength=620, justify=tk.LEFT).grid(
            row=0, column=0, columnspan=len(COLUMNS), sticky=tk.W, pady=(0, 6))
        self.vars = {}
        for col, groups in enumerate(COLUMNS):
            holder = ttk.Frame(frame)
            holder.grid(row=1, column=col, sticky=tk.NW, padx=(0 if col == 0 else 8, 0))
            for group_key, keys in groups:
                box = ttk.LabelFrame(holder, text=tr(group_key), padding=(6, 2))
                box.pack(fill=tk.X, pady=(0, 6))
                for row, key in enumerate(keys):
                    low, high = LIMITS[key]
                    ttk.Label(box, text=tr(f'ra_th_{key}')).grid(row=row, column=0, sticky=tk.W, pady=1)
                    var = tk.StringVar(self, value=str(cfg[key]))
                    ttk.Spinbox(box, from_=low, to=high, textvariable=var, width=6).grid(
                        row=row, column=1, sticky=tk.E, padx=(8, 0), pady=1)
                    self.vars[key] = var
                box.columnconfigure(0, weight=1)
        buttons = ttk.Frame(frame)
        buttons.grid(row=2, column=0, columnspan=len(COLUMNS), sticky=tk.EW, pady=(4, 0))
        ttk.Button(buttons, text=tr('ra_th_defaults'), command=self.defaults).pack(side=tk.LEFT)
        ttk.Button(buttons, text=tr('cancel'), command=self.destroy).pack(side=tk.RIGHT)
        ttk.Button(buttons, text=tr('save'), command=self.save).pack(side=tk.RIGHT, padx=(0, 6))
        self.bind('<Escape>', lambda _e: self.destroy())

    def defaults(self):
        for key, var in self.vars.items():
            var.set(str(DEFAULTS[key]))

    def save(self) -> dict:
        stored = self._popt_cfg.get_CFG_by_key(CFG_KEY)
        raw = dict(stored) if isinstance(stored, dict) else {}
        old = load_cfg(self._popt_cfg)
        for key, var in self.vars.items():
            try:
                raw[key] = int(str(var.get()).strip())
            except ValueError:
                raw[key] = old[key]                 # not a number: the stored value stays
        cfg = normalize_route_audit_cfg(raw)        # clamped; the hidden suggestions stay
        self._popt_cfg.set_CFG_by_key(CFG_KEY, cfg)
        if self._on_saved is not None:
            self._on_saved(cfg)
        self.destroy()
        return cfg
