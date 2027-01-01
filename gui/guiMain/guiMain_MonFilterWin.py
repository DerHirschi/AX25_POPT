"""Monitor filter dialog (DEV-GUI G4).

Only the widgets live here; the rules and the stored form are in the Tk-free model
gui/guiMain/mon_filter_model.py. OK/Apply hand the configuration dict to root_win.set_mon_filter().
"""
import tkinter as tk
from tkinter import ttk

from gui.guiToplevelBase import PoPTToplevel
from gui.gui_classes.guiCL_wrap import follow_wrap
from gui.guiMain.mon_filter_model import (MODES, CALL_FIELDS, S_TYPES, PID_NAMES, normalize, parse_patterns,
                                          default_config)

# frame type check boxes: (key, label); groups first, then the single types
_CTL_ROWS = (
    (('I', 'I'), ('UI', 'UI'), ('S', 'S (' + '/'.join(S_TYPES) + ')'), ('U', 'U (SABM/DISC/UA/DM/FRMR …)')),
    (('RR', 'RR'), ('RNR', 'RNR'), ('REJ', 'REJ'), ('SREJ', 'SREJ')),
    (('SABM', 'SABM'), ('DISC', 'DISC'), ('UA', 'UA'), ('DM', 'DM'), ('FRMR', 'FRMR')),
)


class MonFilterWin(PoPTToplevel):
    def __init__(self, root_win):
        super().__init__(root_win, manager_attr='mon_filter_win')
        self.title(self._getTabStr('monf_title'))
        cfg = normalize(root_win.mon_filter.to_config())

        self._enabled_var = tk.BooleanVar(self, value=cfg['enabled'])
        self._calls_mode = tk.StringVar(self, value=cfg['calls']['mode'])
        self._calls_text = tk.StringVar(self, value=', '.join(cfg['calls']['patterns']))
        self._field_vars = {f: tk.BooleanVar(self, value=f in cfg['calls']['fields']) for f in CALL_FIELDS}
        self._ctl_mode = tk.StringVar(self, value=cfg['ctl']['mode'])
        self._ctl_vars = {k: tk.BooleanVar(self, value=k in cfg['ctl']['types'])
                          for row in _CTL_ROWS for k, _l in row}
        self._pid_mode = tk.StringVar(self, value=cfg['pid']['mode'])
        pids = list(PID_NAMES) + [p for p in cfg['pid']['pids'] if p not in PID_NAMES]
        self._pid_vars = {p: tk.BooleanVar(self, value=p in cfg['pid']['pids']) for p in pids}
        self._build()
        # size from the content (all languages/themes), placed next to the main window
        self.update_idletasks()
        w, h = max(560, self.winfo_reqwidth()), self.winfo_reqheight()
        self.geometry(f"{w}x{h}+{root_win.main_win.winfo_x() + 50}+{root_win.main_win.winfo_y() + 50}")
        self.minsize(min(w, 480), h)

    # ------------------------------------------------------------------ UI
    def _mode_row(self, parent, var):
        f = ttk.Frame(parent)
        f.pack(anchor='w', fill='x', pady=(0, 4))
        for mode in MODES:
            ttk.Radiobutton(f, text=self._getTabStr(f'monf_mode_{mode}'), value=mode,
                            variable=var).pack(side='left', padx=(0, 12))
        return f

    def _build(self):
        main = ttk.Frame(self, padding=8)
        main.pack(fill='both', expand=True)
        ttk.Checkbutton(main, text=self._getTabStr('monf_enabled'),
                        variable=self._enabled_var).pack(anchor='w', pady=(0, 6))

        calls = ttk.LabelFrame(main, text=self._getTabStr('monf_calls'), padding=6)
        calls.pack(fill='x', pady=(0, 6))
        self._mode_row(calls, self._calls_mode)
        ent = ttk.Entry(calls, textvariable=self._calls_text)
        ent.pack(fill='x')
        hint = ttk.Label(calls, text=self._getTabStr('monf_calls_hint'), foreground='gray')
        hint.pack(anchor='w', fill='x')
        follow_wrap(hint, (hint,), lambda w: max(100, w - 4), add=None)
        fields = ttk.Frame(calls)
        fields.pack(anchor='w', pady=(2, 0))
        for f in CALL_FIELDS:
            ttk.Checkbutton(fields, text=self._getTabStr(f'monf_{f}'),
                            variable=self._field_vars[f]).pack(side='left', padx=(0, 12))

        ctl = ttk.LabelFrame(main, text=self._getTabStr('monf_ctl'), padding=6)
        ctl.pack(fill='x', pady=(0, 6))
        self._mode_row(ctl, self._ctl_mode)
        for row in _CTL_ROWS:
            rf = ttk.Frame(ctl)
            rf.pack(anchor='w')
            for key, label in row:
                ttk.Checkbutton(rf, text=label, variable=self._ctl_vars[key]).pack(side='left', padx=(0, 10))

        pid = ttk.LabelFrame(main, text=self._getTabStr('monf_pid'), padding=6)
        pid.pack(fill='x', pady=(0, 6))
        self._mode_row(pid, self._pid_mode)
        pf = ttk.Frame(pid)
        pf.pack(anchor='w')
        for i, (p, var) in enumerate(self._pid_vars.items()):
            ttk.Checkbutton(pf, text=f"{PID_NAMES.get(p, p)} ({p})", variable=var).grid(
                row=i // 4, column=i % 4, sticky='w', padx=(0, 10))

        btn = ttk.Frame(main)
        btn.pack(side='bottom', fill='x', pady=(6, 0))
        ttk.Button(btn, text=self._getTabStr('monf_ok'), command=self._ok).pack(side='right', padx=(6, 0))
        ttk.Button(btn, text=self._getTabStr('monf_cancel'), command=self.destroy_win).pack(side='right', padx=(6, 0))
        ttk.Button(btn, text=self._getTabStr('monf_apply'), command=self._apply).pack(side='right', padx=(6, 0))
        ttk.Button(btn, text=self._getTabStr('monf_reset'), command=self._reset).pack(side='left')
        ent.bind('<Return>', lambda e: self._apply())

    # ------------------------------------------------------------------ data
    def collect(self) -> dict:
        """Dialog -> configuration dict (normalized)."""
        return normalize({
            'enabled': self._enabled_var.get(),
            'calls': {'mode': self._calls_mode.get(), 'patterns': parse_patterns(self._calls_text.get()),
                      'fields': [f for f, v in self._field_vars.items() if v.get()]},
            'ctl': {'mode': self._ctl_mode.get(), 'types': [k for k, v in self._ctl_vars.items() if v.get()]},
            'pid': {'mode': self._pid_mode.get(), 'pids': [p for p, v in self._pid_vars.items() if v.get()]},
        })

    def _apply(self):
        cfg = self.collect()
        self._calls_text.set(', '.join(cfg['calls']['patterns']))      # show what was understood
        self._root_win.set_mon_filter(cfg)

    def _ok(self):
        self._apply()
        self.destroy_win()

    def _reset(self):
        cfg = default_config()
        self._enabled_var.set(cfg['enabled'])
        for var, part in ((self._calls_mode, 'calls'), (self._ctl_mode, 'ctl'), (self._pid_mode, 'pid')):
            var.set(cfg[part]['mode'])
        self._calls_text.set('')
        for v in self._field_vars.values():
            v.set(True)
        for v in list(self._ctl_vars.values()) + list(self._pid_vars.values()):
            v.set(False)
