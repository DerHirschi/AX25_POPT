"""
BBS settings, tab "Files (7PLUS)" (R69, KOORDINATION>BBS-168): view of attach_model (DEV-BBS).

Three groups: PN with files (KB per sender and day, R71 KOORDINATION>BBS-170), bulletins with files (the switch, off from the factory, and its three limits: KB and parts of one
sending, sendings per sender and day; greyed while the switch is off) and receiving (unpack ZIP files, off). A
hint under each switch says what it does. No scrolling at 1280x720 (user rule); the model checks, the window lists
wrong values (BS0 F7).
"""
import tkinter as tk
from tkinter import ttk

from gui.bbs_gui.bbs_settings import attach_model as am
from gui.bbs_gui.bbs_settings.bbs_settings_save import error_line
from gui.settings.settings_base import SettingsTab
import bbs.bbs_cfg_check as chk

ENTRY_WIDTH = 6
WRAP = 640                  # px: the hints wrap, the tab is wide enough in every language


class BBSAttachSettings(SettingsTab):
    def __init__(self, tabctl, root_win, source=None):
        SettingsTab.__init__(self, tabctl, root_win, source=source)
        self._root_win = root_win
        self._pms_cfg: dict = root_win.get_root_pms_cfg()
        self._vars = {}
        self._entries = []
        self._build(am.form_from_cfg(self._pms_cfg))
        self._base = am.part(am.collect(self._pms_cfg, self.form_now())[0])

    def _build(self, form: dict):
        page = ttk.Frame(self, padding=(10, 8))
        page.pack(fill=tk.BOTH, expand=True)
        page.columnconfigure(0, weight=1)
        pn = ttk.LabelFrame(page, text=self._get('bbs_grp_attach_pn'), padding=(10, 4))
        pn.grid(row=0, column=0, sticky='we')
        bl = ttk.LabelFrame(page, text=self._get('bbs_grp_attach_bl'), padding=(10, 4))
        bl.grid(row=1, column=0, sticky='we', pady=(8, 0))
        rx = ttk.LabelFrame(page, text=self._get('bbs_grp_attach_rx'), padding=(10, 4))
        rx.grid(row=2, column=0, sticky='we', pady=(8, 0))
        for row, key in enumerate(am.PN_FIELDS):
            self._number(pn, key, form, row)            # never greyed: PN files always work
        self._hint(pn, 'bbs_attach_pn_hint', len(am.PN_FIELDS))
        self._check(bl, 'attach_bl', form, 0, command=self._states)
        self._hint(bl, 'bbs_attach_bl_hint', 1)
        for row, key in enumerate(am.BL_FIELDS, start=2):
            self._entries.append(self._number(bl, key, form, row))
        self._check(rx, 'attach_unzip', form, 0)
        self._hint(rx, 'bbs_attach_unzip_hint', 1)
        self._states()

    def _number(self, frame, key, form, row):
        _default, low, high = chk.ATTACH_LIMITS[key]
        label = ttk.Label(frame, text=f"{self._get(f'bbs_lbl_{key}')} ({low}–{high}):")
        label.grid(row=row, column=0, sticky='w', pady=2)
        var = tk.StringVar(self, value=form[key])
        entry = ttk.Entry(frame, textvariable=var, width=ENTRY_WIDTH)
        entry.grid(row=row, column=1, sticky='w', padx=(8, 0), pady=2)
        self._vars[key] = var
        return entry

    def _check(self, frame, key, form, row, command=None):
        var = tk.BooleanVar(self, value=bool(form[key]))
        widget = ttk.Checkbutton(frame, text=self._get(f'bbs_lbl_{key}'), variable=var, command=command)
        widget.grid(row=row, column=0, columnspan=2, sticky='w', pady=2)
        self._vars[key] = var

    def _hint(self, frame, key, row):
        ttk.Label(frame, text=self._get(key), wraplength=WRAP, justify='left').grid(
            row=row, column=0, columnspan=2, sticky='w', pady=(0, 4))

    def _states(self):
        """ the limits are greyed while bulletins with files are off (their values stay) """
        on = bool(self._vars['attach_bl'].get())
        for entry in self._entries:
            entry.state(['!disabled'] if on else ['disabled'])

    # ------------------------------------------------------------------ form
    def form_now(self) -> dict:
        return {key: var.get() for key, var in self._vars.items()}

    def has_changes(self) -> bool:
        return am.part(am.collect(self._pms_cfg, self.form_now())[0]) != self._base

    def save_config(self) -> bool:
        """ into the window's config (saved by the window via bbs.cfg_apply). Errors: nothing written. """
        new, self.errors = am.collect(self._pms_cfg, self.form_now())
        if self.errors:
            return False
        changed = am.part(new) != am.part(self._pms_cfg)
        for key in am.FIELDS:
            if key in new:
                self._pms_cfg[key] = new[key]
        return changed

    def saved(self):
        self._base = am.part(am.collect(self._pms_cfg, self.form_now())[0])

    def error_lines(self) -> list:
        return [error_line(err, self._lang) for err in self.errors]
