"""
BBS settings, tab "Ports" (PRIO 68 BS2): view of gui/bbs_gui/bbs_settings/ports_model.py (DEV-BBS).

One table row per radio port (virtual ports hidden, their entries stay), three numbers each. Before: one
sub-tab per port with unchecked spinboxes and a KeyError without 'fwd_port_cfg' (BS0 F11). The ranges come
from bbs/bbs_cfg_check.PORT_RANGES; wrong values are listed by the window, nothing is dropped.
"""
import tkinter as tk
from tkinter import ttk

import bbs.bbs_cfg_check as chk             # pure (IMPORT_PURE, R62)
from gui.guiMain import ui_access
from gui.bbs_gui.bbs_settings import ports_model as pm
from gui.bbs_gui.bbs_settings.bbs_settings_save import error_line
from gui.gui_classes.guiCL_tooltip import attach_texts
from gui.settings.settings_base import SettingsTab


def port_names(popt_cfg) -> dict:
    """ {port_id: name} for the table (name may be empty) """
    return {pid: str((pcfg or {}).get('parm_PortName', '') or '') for pid, pcfg in popt_cfg.get_port_CFGs().items()}


class BBS_FWD_PortSettings(SettingsTab):
    def __init__(self, tabctl, root_win, source=None, popt_cfg=None):
        SettingsTab.__init__(self, tabctl, root_win, source=source)
        # P172 S5: the station's ports over the main window's mirror, not POPT_CFG (a remote GUI: this computer's)
        self._popt_cfg = popt_cfg if popt_cfg is not None else ui_access.mirror_of(root_win)
        self._pms_cfg: dict = root_win.get_root_pms_cfg()
        types = chk.port_types(self._popt_cfg)
        # R43 (BBS>GUI-50): factory values by port kind, incl. the 'is radio' switch (parm_port_kind)
        self._kinds = chk.port_kinds(self._popt_cfg)
        self._names = port_names(self._popt_cfg)
        self._form0 = pm.form_from_cfg(self._pms_cfg, types, self._kinds)
        self._vars = {}
        self._tips = []
        self._build()
        self._base = self._ports(pm.collect(self._pms_cfg, self.form_now(), self._kinds)[0])

    def _build(self):
        page = ttk.Frame(self, padding=(10, 8))
        page.pack(fill=tk.BOTH, expand=True)
        if not self._form0:
            ttk.Label(page, text=self._get('bbs_ports_none')).grid(row=0, column=0, sticky='w')
            return
        heads = ['bbs_lbl_port'] + [f'bbs_lbl_{field}' for field in pm.FIELDS]
        for col, key in enumerate(heads):
            head = ttk.Label(page, text=self._get(key), font=('TkDefaultFont', 9, 'bold'))
            head.grid(row=0, column=col, sticky='w', padx=(0, 16), pady=(0, 4))
            if col:
                self._tip(head, pm.FIELDS[col - 1])
        for row, (pid, fields) in enumerate(sorted(self._form0.items()), start=1):
            name = self._names.get(pid, '')
            ttk.Label(page, text=f"{pid}  {name}".strip()).grid(row=row, column=0, sticky='w', padx=(0, 16), pady=2)
            self._vars[pid] = {}
            for col, field in enumerate(pm.FIELDS, start=1):
                low, high = chk.PORT_RANGES[field]
                var = tk.StringVar(self, value=fields[field])
                spin = ttk.Spinbox(page, textvariable=var, from_=low, to=high, increment=1, width=6)
                spin.grid(row=row, column=col, sticky='w', padx=(0, 16), pady=2)
                self._vars[pid][field] = var
                self._tip(spin, field, f" ({low}–{high})")

    def _tip(self, widget, field, extra=''):
        text = self._get_optional(f'bbs_tip_{field}')
        if text:
            self._tips.append(attach_texts(widget, text + extra))

    # ------------------------------------------------------------------ form
    def form_now(self) -> dict:
        return {pid: {field: var.get() for field, var in fields.items()} for pid, fields in self._vars.items()}

    @staticmethod
    def _ports(cfg: dict) -> dict:
        return dict(cfg.get('fwd_port_cfg') or {})

    def has_changes(self) -> bool:
        return self._ports(pm.collect(self._pms_cfg, self.form_now(), self._kinds)[0]) != self._base

    def save_config(self) -> bool:
        new, self.errors = pm.collect(self._pms_cfg, self.form_now(), self._kinds)
        if self.errors:
            return False
        changed = self._ports(new) != self._ports(self._pms_cfg)
        self._pms_cfg['fwd_port_cfg'] = new.get('fwd_port_cfg', {})
        return changed

    def saved(self):
        self._base = self._ports(pm.collect(self._pms_cfg, self.form_now(), self._kinds)[0])

    def error_lines(self) -> list:
        return [error_line(err, self._lang) for err in self.errors]

    def update_win(self):
        pass
