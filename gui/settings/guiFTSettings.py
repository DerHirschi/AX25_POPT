"""
Settings tab "File transfer" (DEV-FileTransfer S6, SKIZZE_FT_GUI section 4; style after guiWebSettings, DEV-GUI).

Three sub-tabs: receive, protocols and general, file area. Logic and limits in gui/settings/ft_model.py
(Tk-free, limits from cfg/ft_cfg.RANGES). ft_cfg is local only (no remote path writes it). The protocol log
switch is log_cfg['ft_log'] (DEV-Logs); it is read again when saving, so the general tab keeps its keys.
"""
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from cfg.ft_cfg import FT_CFG_LOCK, RANGES
from cfg.popt_config import POPT_CFG  # noqa: F401  (the local mirror reads this module's POPT_CFG)
from fnc.str_fnc import get_strTab
from gui.gui_classes.guiCL_tooltip import Tooltip
from gui.settings.cfg_write import cfg_tx
from gui.settings import ft_model as fm
from gui.settings.port_settings.common import show_state
from gui.settings.settings_base import SettingsTab
from gui.settings import remote_fields
from gui.settings.speech_block import remote_gui

WRAP = 560
ROW_PAD = 0         # px above/below a field row: 'Receive' has 15 fields and a hint; 1 px was 15 px too tall in the
                    # theme alt at +10 % (GUI-2>FILETRANSFER-7), 2 px was 13 px too tall in default (R40)


class FTSettings(SettingsTab):
    def __init__(self, tabctl, settings_win=None):
        SettingsTab.__init__(self, tabctl, settings_win)
        self._form = fm.form_from_cfg(self.cfg_view().get_ft_cfg(), self.cfg_view().get_logging_cfg())   # start values
        self._vars = {}
        self._choice = {}           # key -> {text: value}
        self._tips = {}             # key -> Tooltip of a switch (R74 H6)
        self._hint = None
        self._row = None              # the row frame of a switch with a switch beside it (fm.SAME_ROW)

        nb = ttk.Notebook(self)
        nb.pack(fill='both', expand=True, padx=10, pady=(6, 4))      # GUI-2-101: 6 above (awdark: 7 px too tall)
        for group, group_fields in fm.GROUPS.items():
            nb.add(self._build_group(nb, group, group_fields), text=f' {self._get(group)} ')
        foot = ttk.Frame(self)
        foot.pack(fill='x', padx=10, pady=(0, 6))
        error_label = ttk.Label(foot, wraplength=900, justify='left')
        error_label.pack(anchor='w')
        self.set_error_label(error_label)
        self._update_hint()
        # GCV-6/7 (R83): a value the station sent masked: shown nowhere, saved never (the page is locked)
        self.lock_masked('ft_cfg', fm.shown_keys(), {k: self._get(fm.label_key(k)) for k in fm.shown_keys()})

    # ------------------------------------------------------------------ build
    def _build_group(self, parent, group, group_fields):
        page = ttk.Frame(parent, padding=(10, 4))         # GUI-2-101: 4 px above/below (awdark: 14-18 px too tall)
        page.columnconfigure(1, weight=1)
        row = 0
        for key, typ, extra in group_fields:
            row = self._build_field(page, key, typ, extra, row)
        if group == 'ft_grp_rx':
            self._hint = ttk.Label(page, wraplength=WRAP, justify='left')
            self._hint.grid(row=row, column=0, columnspan=3, sticky='w', pady=(1, 0))
            # GUI-2-101: wraps at the page width, not at 560 px - fewer lines (awdark/awlight)
            hint = self._hint
            page.bind('<Configure>', lambda e: hint.configure(wraplength=max(WRAP, e.width - 24)), add='+')
        return page

    def _build_field(self, frame, key, typ, extra, row) -> int:
        label = self._get(fm.label_key(key))
        value = self._form[key]
        if typ == 'bool':
            var = tk.BooleanVar(self, value=value)
            command = (lambda k=key: self._warn_on(k)) if key in fm.WARN_ON else self._update_hint
            if key in fm.SAME_ROW and self._row is not None:     # beside the switch before it (R82 A4)
                box = ttk.Checkbutton(self._row, text=label, variable=var, command=command)
                box.pack(side='left', padx=(16, 0))
                row -= 1
            elif key in fm.SAME_ROW.values():   # a row of its own over all columns: its switches widen no column
                self._row = ttk.Frame(frame)
                self._row.grid(row=row, column=0, columnspan=3, sticky='w', pady=ROW_PAD)
                box = ttk.Checkbutton(self._row, text=label, variable=var, command=command)
                box.pack(side='left')
            else:
                box = ttk.Checkbutton(frame, text=label, variable=var, command=command)
                box.grid(row=row, column=0, columnspan=3, sticky='w', pady=ROW_PAD)
            tip = get_strTab('ft_tip_' + key, self._lang, warning=False)
            if tip != 'ft_tip_' + key:          # R74 H6: a switch with a tooltip text has its tooltip
                self._tips[key] = Tooltip(box, tip)
            self._vars[key] = var
            return row + 1
        if typ == 'ports':                    # one row: the switch, then its port ids (PACSAT, RC gap audit)
            var = tk.BooleanVar(self, value=value)
            ttk.Checkbutton(frame, text=label, variable=var).grid(row=row, column=0, sticky='w', pady=ROW_PAD)
            self._vars[key] = var
            cell = ttk.Frame(frame)
            cell.grid(row=row, column=1, columnspan=2, sticky='w', pady=ROW_PAD, padx=(6, 0))
            ttk.Label(cell, text=self._get(fm.label_key(extra)) + ':').pack(side='left')
            ports = tk.StringVar(self, value=self._form[extra])
            entry = ttk.Entry(cell, textvariable=ports, width=8)
            entry.pack(side='left', padx=(4, 0))
            Tooltip(entry, self._get('ft_tip_' + extra))
            self._vars[extra] = ports
            return row + 1
        var = tk.StringVar(self, value=value)
        if typ == 'int' and key in fm.FULL_ROW:     # one row frame over all columns (R82 A4)
            line = ttk.Frame(frame)
            line.grid(row=row, column=0, columnspan=3, sticky='w', pady=ROW_PAD)
            ttk.Label(line, text=label + ':').pack(side='left')
            low, high = RANGES[key]
            ttk.Spinbox(line, textvariable=var, from_=low, to=high, width=9).pack(side='left', padx=(6, 0))
            unit = self._get(extra) if extra else ''
            ttk.Label(line, text=f"{unit}  ({low}–{high})".strip()).pack(side='left', padx=(4, 0))
            self._vars[key] = var
            return row + 1
        ttk.Label(frame, text=label + ':').grid(row=row, column=0, sticky='w', pady=ROW_PAD)
        cell = ttk.Frame(frame)
        cell.grid(row=row, column=1, columnspan=2, sticky='we', pady=ROW_PAD, padx=(6, 0))
        if typ == 'choice':
            texts = {fm.choice_text(key, v, self._lang): v for v in extra}
            self._choice[key] = texts
            var.set(next((t for t, v in texts.items() if v == value), value))
            ttk.Combobox(cell, textvariable=var, values=list(texts), state='readonly', width=24).pack(side='left')
            var.trace_add('write', lambda *_a: self._update_hint())
        elif typ == 'int':
            low, high = RANGES[key]
            ttk.Spinbox(cell, textvariable=var, from_=low, to=high, width=9).pack(side='left')
            unit = self._get(extra) if extra else ''
            ttk.Label(cell, text=f"{unit}  ({low}–{high})".strip()).pack(side='left', padx=(4, 0))
        else:
            width = 40
            if key == 'rx_deny_calls':        # Mac fit R82 A4: the hint of both call lists beside it, not a row;
                ttk.Label(cell, text=self._get('ft_hint_calls')).pack(side='right', padx=(6, 0))
                width = 12                    # asks less, still fills the cell (PL/ES 9 px too wide at +10 %, Mac ES 12)
            ttk.Entry(cell, textvariable=var, width=width).pack(side='left', fill='x', expand=True)
            if typ == 'path':
                ttk.Button(cell, text='…', width=2, command=lambda k=key: self._browse(k)).pack(side='left',
                                                                                            padx=(4, 0))
        self._vars[key] = var
        return row + 1

    # ------------------------------------------------------------------ events
    def _browse(self, key):
        if remote_fields.refuse_picker(self):     # PRIO 98: over the net a path of the core's computer
            return
        try:
            path = filedialog.askdirectory(parent=self, mustexist=False)
        except tk.TclError:
            return
        if path:
            self._vars[key].set(path)

    def _warn_on(self, key):
        """ F1: switched on only after the warning was read and taken """
        var = self._vars.get(key)
        if var is not None and var.get():
            try:
                ok = messagebox.askokcancel(self._get(fm.label_key(key)), self._get(fm.WARN_ON[key]),
                                            icon='warning', parent=self)
            except tk.TclError:
                ok = False
            if not ok:
                var.set(False)
        self._update_hint()

    def _form_now(self) -> dict:
        form = {}
        for key, var in self._vars.items():
            value = var.get()
            if key in self._choice:
                value = self._choice[key].get(value, value)
            form[key] = value
        return form

    def _update_hint(self):
        if self._hint is None:
            return
        form = self._form_now()
        if form.get('rx_policy') == 'known' or form.get('rx_policy_headless') == 'known':
            show_state(self._hint, 'wait', self._get('ft_warn_known'))
        else:
            self._hint.configure(text='')

    # ------------------------------------------------------------------ SettingsTab
    def has_changes(self) -> bool:
        if self.masked:
            return False                # locked: nothing to save
        return fm.has_changes(self._form_now(), self.cfg_view().get_ft_cfg(), self.cfg_view().get_logging_cfg(), self._form)

    def save_config(self) -> bool:
        if self.masked:
            return False                # GCV-6/7: locked - never the factory value over the station's
        form = self._form_now()
        changed = False
        with FT_CFG_LOCK:           # the accept bar may remember a call at the same time (ft_ask.remember_call)
            old = self.cfg_view().get_ft_cfg()
            log_cfg = dict(self.cfg_view().get_logging_cfg())
            new, log_on, self.errors = fm.collect(form, old, log_cfg, self._lang, self._form,
                                                  here=not remote_gui(self))
            warning = '' if self.errors or remote_gui(self) else fm.dir_warning(old, new, self._lang)
            if not self.errors:
                with cfg_tx(self) as tx:
                    if new != old:
                        tx.set_ft_cfg(new)
                        changed = True
                    if log_on != bool(log_cfg.get(fm.LOG_KEY, False)):
                        log_cfg[fm.LOG_KEY] = log_on
                        tx.set_logging_cfg(log_cfg)
                        changed = True
        self.show_errors()
        if not self.errors:
            self._form = form       # saved: these are the start values now
        if changed and warning:     # R83 (cfg/dir_rule): a folder outside the PoPT folder - allowed, said once
            messagebox.showwarning(get_strTab('ft_settings', self._lang), warning, parent=self)
        return changed
