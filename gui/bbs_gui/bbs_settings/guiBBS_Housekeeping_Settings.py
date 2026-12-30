"""
BBS settings, part "Housekeeping" (audit A7, doc/protokolle/bbs_housekeeping.md 3 and 7): view of hk_model.

Left the lifetimes (days, 0 = never) under the main switch and the dry run, LT: of the sender; right the archive,
HOLDTIME and the special lifetimes (one rule per line). Ending the dry run is a switch here (saved through
bbs.cfg_apply; from the network with the step-up of DEV-Core, SECURITY>BBS-127 SOLL 3). No scrolling at 1280x720
in every language and theme (user rule, KOORDINATION>BBS-251); the model checks, the window lists wrong values.
"""
import tkinter as tk
from tkinter import ttk

import bbs.bbs_housekeeping as hk           # pure (IMPORT_PURE)
from gui.bbs_gui.bbs_settings import hk_model as hm
from gui.bbs_gui.bbs_settings.bbs_settings_save import error_line
from gui.gui_classes.guiCL_tooltip import attach_texts
from gui.settings.settings_base import SettingsTab

ENTRY_WIDTH = 5
WRAP = 300                  # px: hints and long switch texts wrap in their column
RULE_COLS, RULE_ROWS = 30, 5


class BBSHousekeepingSettings(SettingsTab):
    def __init__(self, tabctl, root_win, source=None):
        SettingsTab.__init__(self, tabctl, root_win, source=source)
        self._root_win = root_win
        self._pms_cfg: dict = root_win.get_root_pms_cfg()
        self._vars = {}
        self._tips = []
        self._lt_entries = []
        self._rules = None
        self._build(hm.form_from_cfg(self._pms_cfg))
        self._base = hm.part(hm.collect(self._pms_cfg, self.form_now())[0])

    def _build(self, form: dict):
        page = ttk.Frame(self, padding=(10, 8))
        page.pack(fill=tk.BOTH, expand=True)
        page.columnconfigure(0, weight=1)
        page.columnconfigure(1, weight=1)
        left = ttk.LabelFrame(page, text=self._get('bbs_grp_hk_life'), padding=(10, 4))
        left.grid(row=0, column=0, rowspan=3, sticky='nsew', padx=(0, 8))
        self._check(left, 'hk_on', form, 0)
        self._check(left, 'hk_dry_run', form, 1)
        self._hint(left, 'bbs_hk_dry_hint', 2)
        # CORE>BBS-31: no time of its own - the step runs in the nightly job (Database > Nightly job > time)
        # KOORDINATION 29.12.: the time is shown here, changed only there (no button: the settings windows are
        # exclusive - the main settings cannot open while this window is open)
        ttk.Label(left, text=f"{self._get('bbs_hk_time_hint')} {self._get('db_settings')} › "
                             f"{self._get('db_tab_maint')}: {self._night_time()}",
                  wraplength=WRAP, justify='left').grid(row=3, column=0, columnspan=2, sticky='w', pady=(0, 4))
        row = 4
        for key in hm.DAY_FIELDS:
            self._number(left, key, form, row)
            row += 1
        self._check(left, 'hk_lifetime', form, row, command=self._states)
        for key in hm.LT_FIELDS:
            row += 1
            self._lt_entries.append(self._number(left, key, form, row))
        arch = ttk.LabelFrame(page, text=self._get('bbs_grp_hk_archive'), padding=(10, 4))
        arch.grid(row=0, column=1, sticky='nsew')
        self._check(arch, 'hk_archive', form, 0)
        self._number(arch, 'hk_archive_keep', form, 1)
        for i, key in enumerate(hm.PORTION_FIELDS):                       # Luecken-Audit N1
            self._number(arch, key, form, 2 + i)
        hold = ttk.LabelFrame(page, text=self._get('bbs_grp_hk_hold'), padding=(10, 4))
        hold.grid(row=1, column=1, sticky='nsew', pady=(8, 0))
        self._number(hold, 'hk_hold_hours', form, 0)
        self._number(hold, 'hk_noroute_return_days', form, 1)          # spec 5, off from the factory
        for i, key in enumerate(hm.RETURN_FIELDS):                         # Luecken-Audit N1
            self._number(hold, key, form, 2 + i)
        # KOORDINATION>BBS-262 b: the box keys without a field (WP server, reroute, NETX) - a dialog; the General
        # tab had no room for the button at 1280x720 (measured: -15 to -49 px in PL/RU, +10 % fonts)
        self._box_keys_btn = ttk.Button(hold, text=self._get('bbs_bk_btn'), command=self.open_box_keys)
        self._box_keys_btn.grid(row=4, column=0, columnspan=2, sticky='w', pady=(4, 1))
        self._tips.append(attach_texts(self._box_keys_btn, self._get('bbs_bk_tip')))
        self._box_keys_win = None
        rules = ttk.LabelFrame(page, text=self._get('bbs_grp_hk_rules'), padding=(10, 4))
        rules.grid(row=2, column=1, sticky='nsew', pady=(8, 0))
        self._rules = tk.Text(rules, width=RULE_COLS, height=RULE_ROWS, wrap='none', undo=True)
        self._rules.insert('1.0', form[hm.RULES])
        self._rules.grid(row=0, column=0, sticky='we')
        self._tips.append(attach_texts(self._rules, self._get('bbs_hk_rules_hint')))
        self._states()

    def open_box_keys(self):
        """ KOORDINATION>BBS-262 b: the dialog 'Exchange / reroute ...' on the window's config copy (one at a time;
            the window saves it with OK over bbs.cfg_apply) """
        if self._box_keys_win is not None:
            self._box_keys_win.lift()
            return self._box_keys_win
        from gui.bbs_gui.bbs_settings.guiBBS_BoxKeys import BBSBoxKeysDialog
        from gui.bbs_gui.bbs_settings.bbs_link import link_of
        self._box_keys_win = BBSBoxKeysDialog(self, self._pms_cfg, self._get, on_close=self._box_keys_closed,
                                              link=link_of(self._root_win))
        return self._box_keys_win

    def _box_keys_closed(self):
        self._box_keys_win = None

    def _night_time(self) -> str:
        """ HH:MM of the nightly job (db_maint_cfg.time); '?' when the config cannot be read (a remote window) """
        try:
            return str(self.cfg_view().get_db_maint_cfg().get('time') or '?')
        except Exception:       # noqa: BLE001 - a remote window has no config view: shown as ?
            return '?'

    def _number(self, frame, key, form, row):
        label = ttk.Label(frame, text=self._get(f'bbs_lbl_{key}'), wraplength=WRAP, justify='left')
        label.grid(row=row, column=0, sticky='w', pady=1)
        var = tk.StringVar(self, value=form[key])
        entry = ttk.Entry(frame, textvariable=var, width=ENTRY_WIDTH)
        entry.grid(row=row, column=1, sticky='w', padx=(6, 0), pady=1)
        low, high = hk.RANGES[key]
        tip = f'{low}–{high}'
        help_text = self._get_optional(f'bbs_tip_{key}')
        self._tips.append(attach_texts(entry, f'{help_text}\n{tip}' if help_text else tip))
        self._vars[key] = var
        return entry

    def _check(self, frame, key, form, row, command=None):
        var = tk.BooleanVar(self, value=bool(form[key]))
        widget = ttk.Checkbutton(frame, text=self._get(f'bbs_lbl_{key}'), variable=var, command=command)
        widget.grid(row=row, column=0, columnspan=2, sticky='w', pady=1)
        help_text = self._get_optional(f'bbs_tip_{key}')
        if help_text:
            self._tips.append(attach_texts(widget, help_text))
        self._vars[key] = var

    def _hint(self, frame, key, row):
        ttk.Label(frame, text=self._get(key), wraplength=WRAP, justify='left').grid(
            row=row, column=0, columnspan=2, sticky='w', pady=(0, 4))

    def _states(self):
        """ the LT: limits are greyed while LT: of the sender is not used (their values stay) """
        on = bool(self._vars['hk_lifetime'].get())
        for entry in self._lt_entries:
            entry.state(['!disabled'] if on else ['disabled'])

    # ------------------------------------------------------------------ form
    def form_now(self) -> dict:
        form = {key: var.get() for key, var in self._vars.items()}
        form[hm.RULES] = self._rules.get('1.0', 'end-1c') if self._rules is not None else ''
        return form

    def has_changes(self) -> bool:
        return hm.part(hm.collect(self._pms_cfg, self.form_now())[0]) != self._base

    def save_config(self) -> bool:
        """ into the window's config (saved by the window via bbs.cfg_apply). Errors: nothing written. """
        new, self.errors = hm.collect(self._pms_cfg, self.form_now())
        if self.errors:
            return False
        changed = hm.part(new) != hm.part(self._pms_cfg)
        self._pms_cfg[hm.AREA] = new[hm.AREA]
        return changed

    def saved(self):
        self._base = hm.part(hm.collect(self._pms_cfg, self.form_now())[0])

    def error_lines(self) -> list:
        return [error_line(err, self._lang) for err in self.errors]
