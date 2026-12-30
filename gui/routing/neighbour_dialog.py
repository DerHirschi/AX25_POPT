"""PRP-135 (R82): dialog 'Neighbour check ...' over a button of the routing configuration - the reverse direction
of P181 (routing.reach: does a neighbour hear us?) and the quarantine / sysop PN of B15 (routing.stability). No
new tab: the pages have no free height at 1280x720 (fit test, 6 themes). The values go into the page's draft and
are saved with it; an admin writes them (local or remote), operator and viewer read. Factory values unchanged."""
from __future__ import annotations
import tkinter as tk
from tkinter import ttk, messagebox

from cfg.popt_config import POPT_CFG
import core.routing.param_doc as param_doc   # R82 arch_s2: the allowed form (as gui/routing/param_tips)
from core.routing.config import REACH_LIMITS, STABILITY_LIMITS
from fnc.str_fnc import get_strTab
from gui.gui_classes.guiCL_info import info_icon
from gui.routing import reach_model as rm
from gui.routing.common import Tooltip, param_tip

PORT_COLUMNS = 3            # port switches per row (many AXIP / KISS ports stay within the width)
ENTRY_CHARS = 34            # the call lists: exempt, quarantine by hand


class NeighbourCheckDialog(tk.Toplevel):
    def __init__(self, master, cfg: dict, ports: dict, on_save, editable: bool = True, add_win_gc=None):
        """cfg: the routing config of the page (read only here); ports {port_id: (name, typ)};
        on_save(reach, stab_part) takes the values into the page's draft; editable False: read only"""
        super().__init__(master)
        lang = POPT_CFG.get_guiCFG_language()
        self._getTabStr = s = lambda str_k: get_strTab(str_k, lang)
        self._title = lambda key: param_doc.title(key, lang)
        self._cfg, self._on_save, self._editable = cfg, on_save, bool(editable)
        self.is_destroyed = False
        self._add_win_gc = add_win_gc
        self.protocol('WM_DELETE_WINDOW', self.destroy)
        self.title(s('rt_nbc_title'))
        self.resizable(False, False)
        self.transient(master)
        self._widgets = []
        reach, stab = rm.reach_of(cfg), rm.stab_of(cfg)
        frm = ttk.Frame(self, padding=8)
        frm.pack(fill=tk.BOTH, expand=True)
        head = ttk.Frame(frm)
        head.pack(fill=tk.X)
        ttk.Label(head, text=s('rt_nbc_intro'), wraplength=520, justify=tk.LEFT).pack(side=tk.LEFT, anchor='w')
        info_icon(head, s('rt_nbc_hint')).pack(side=tk.RIGHT, anchor='ne')
        self._build_reach(frm, reach, ports)
        self._build_stab(frm, stab)
        bar = ttk.Frame(frm)
        bar.pack(fill=tk.X, pady=(6, 0))
        if self._editable:
            ttk.Button(bar, text=s('rt_btn_apply'), command=self._save).pack(side=tk.LEFT, padx=2)
            ttk.Button(bar, text=s('rt_btn_cancel'), command=self.destroy).pack(side=tk.LEFT, padx=2)
            ttk.Label(bar, text=s('rt_nbc_save_note')).pack(side=tk.LEFT, padx=(8, 0))
        else:
            ttk.Button(bar, text=s('rt_nbc_close'), command=self.destroy).pack(side=tk.LEFT, padx=2)
            for widget in self._widgets:
                widget.state(['disabled'])
                Tooltip(widget, s('rt_cfg_stab_ro'))
        if add_win_gc is not None:
            add_win_gc(self)

    # ---------------------------------------------------------------- build
    def _label(self, box, key: str, row: int, col: int = 0):
        label = ttk.Label(box, text=self._title(key))
        label.grid(row=row, column=col, sticky='w', padx=(2 if not col else 12, 4), pady=1)
        return label

    def _keep(self, widget, key: str, *more):
        param_tip(key, widget, *more)
        self._widgets.append(widget)
        return widget

    def _choice(self, box, modes, value, row, col):
        names = [self._getTabStr(rm.mode_key(m)) for m in modes]
        combo = ttk.Combobox(box, state='readonly', width=max(10, max(len(n) for n in names) + 1), values=names)
        combo.current(modes.index(value) if value in modes else 0)
        combo.grid(row=row, column=col, sticky='w', padx=2, pady=1)
        return combo

    def _build_reach(self, frm, reach: dict, ports: dict):
        s = self._getTabStr
        box = ttk.LabelFrame(frm, text=s('rt_nbc_reach'), padding=(6, 2))
        box.pack(fill=tk.X, pady=(6, 0))
        label = self._label(box, 'reach.mode', 0)
        self._mode = self._keep(self._choice(box, rm.MODES, reach['mode'], 0, 1), 'reach.mode', label)
        label = self._label(box, 'reach.auto_mode', 0, 2)
        self._auto_mode = self._keep(self._choice(box, rm.AUTO_MODES, reach['auto_mode'], 0, 3), 'reach.auto_mode',
                                     label)
        label = self._label(box, 'reach.lost_min', 1)
        _default, low, high = REACH_LIMITS['lost_min']
        self._lost_min = tk.StringVar(self, value=str(reach['lost_min']))
        cell = ttk.Frame(box)
        cell.grid(row=1, column=1, sticky='w')
        spin = ttk.Spinbox(cell, from_=low, to=high, textvariable=self._lost_min, width=6)
        spin.pack(side=tk.LEFT, padx=2)
        ttk.Label(cell, text=f'min {low}…{high}').pack(side=tk.LEFT)
        self._keep(spin, 'reach.lost_min', label)
        self._probe = tk.BooleanVar(self, value=reach['probe'])
        check = ttk.Checkbutton(box, text=self._title('reach.probe'), variable=self._probe)
        check.grid(row=1, column=2, columnspan=2, sticky='w', padx=(12, 2))
        self._keep(check, 'reach.probe')
        label = self._label(box, 'reach.exempt', 2)
        self._exempt = tk.StringVar(self, value=rm.calls_text(reach['exempt']))
        entry = ttk.Entry(box, textvariable=self._exempt, width=ENTRY_CHARS)
        entry.grid(row=2, column=1, columnspan=3, sticky='we', padx=2, pady=1)
        self._keep(entry, 'reach.exempt', label)
        port_box = ttk.LabelFrame(box, text=self._title('reach.ports.*'), padding=(6, 0))
        port_box.grid(row=3, column=0, columnspan=4, sticky='we', pady=(2, 2))
        self._ports = {}
        off = reach.get('ports') or {}
        if not ports:
            ttk.Label(port_box, text=s('rt_auto_no_ports')).grid(row=0, column=0, sticky='w')
        for index, (port_id, (name, typ)) in enumerate(sorted(ports.items())):
            var = tk.BooleanVar(self, value=off.get(port_id) is not False)
            check = ttk.Checkbutton(port_box, text=f'{port_id}: {name} ({typ})', variable=var)
            check.grid(row=index // PORT_COLUMNS, column=index % PORT_COLUMNS, sticky='w', padx=(0, 10))
            self._keep(check, 'reach.ports.*')
            self._ports[port_id] = var

    def _build_stab(self, frm, stab: dict):
        s = self._getTabStr
        box = ttk.LabelFrame(frm, text=s('rt_nbc_quar'), padding=(6, 2))
        box.pack(fill=tk.X, pady=(6, 0))
        self._switch = {}
        for col, key in ((0, 'quarantine'), (2, 'sysop_pn')):
            var = tk.BooleanVar(self, value=stab[key])
            check = ttk.Checkbutton(box, text=s(f'rt_cfg_stab_{key}'), variable=var)
            check.grid(row=0, column=col, columnspan=2, sticky='w', padx=(2 if not col else 12, 2), pady=1)
            self._keep(check, f'stability.{key}')
            self._switch[key] = var
        label = self._label(box, 'stability.quarantine_hits', 1)
        _default, low, high = STABILITY_LIMITS['quarantine_hits']
        self._hits = tk.StringVar(self, value=str(stab['quarantine_hits']))
        cell = ttk.Frame(box)
        cell.grid(row=1, column=1, columnspan=3, sticky='w')
        spin = ttk.Spinbox(cell, from_=low, to=high, textvariable=self._hits, width=6)
        spin.pack(side=tk.LEFT, padx=2)
        ttk.Label(cell, text=f'{low}…{high}').pack(side=tk.LEFT)
        self._keep(spin, 'stability.quarantine_hits', label)
        label = ttk.Label(box, text=s('rt_cfg_stab_quarantine_calls'))
        label.grid(row=2, column=0, sticky='w', padx=(2, 4), pady=1)
        self._quar_calls = tk.StringVar(self, value=rm.calls_text(stab['quarantine_calls']))
        entry = ttk.Entry(box, textvariable=self._quar_calls, width=ENTRY_CHARS)
        entry.grid(row=2, column=1, columnspan=3, sticky='we', padx=2, pady=1)
        self._keep(entry, 'stability.quarantine_calls', label)

    # ---------------------------------------------------------------- values
    def form(self) -> dict:
        return dict(mode=rm.MODES[max(0, self._mode.current())],
                    auto_mode=rm.AUTO_MODES[max(0, self._auto_mode.current())],
                    lost_min=self._lost_min.get(), probe=self._probe.get(), exempt=self._exempt.get(),
                    ports={pid: var.get() for pid, var in self._ports.items()},
                    quarantine=self._switch['quarantine'].get(), sysop_pn=self._switch['sysop_pn'].get(),
                    quarantine_hits=self._hits.get(), quarantine_calls=self._quar_calls.get())

    def _save(self):
        if not self._editable:
            return
        reach, stab, bad = rm.collect(self._cfg, self.form())
        if bad:
            names = ', '.join(self._title(key.replace('reach.ports.', 'reach.ports.*')) or key for key in bad)
            messagebox.showerror(self._getTabStr('rt_nbc_title'), self._getTabStr('rt_nbc_bad').format(names),
                                 parent=self)
            return
        self._on_save(reach, stab)
        self.destroy()

    def destroy(self):
        self.is_destroyed = True
        super().destroy()
