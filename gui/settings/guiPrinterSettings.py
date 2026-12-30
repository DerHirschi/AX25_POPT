"""
Settings page "Printer" (DEV-TNC R40 stage 1; layout agreed with DEV-GUI, GUI>TNC-4; style after guiFTSettings).

Three inner tabs (target / form / echo printing), so the main frame never scrolls (B-0400). The fields of the
other targets are hidden with grid_remove. Logic in gui/settings/printer_model.py (Tk-free), printing in
core/printer. The test page is the core's command printer.test_page (R58, slow: the printer may block up to
~30 s); its answer comes as job_done in the Tk thread (core_link.call_result). printer_cfg is local only.
"""
import tkinter as tk
from tkinter import filedialog, ttk

from cfg.popt_config import POPT_CFG  # noqa: F401  (the local mirror reads this module's POPT_CFG)
from gui.settings import core_link
from gui.settings.cfg_write import cfg_tx
from gui.gui_classes.guiCL_tooltip import Tooltip
from gui.settings import printer_model as pm
from gui.settings.port_settings.common import STATE_SYMBOL, show_state
from gui.settings.settings_base import SettingsTab
from gui.settings import remote_fields

WRAP = 560
ERROR_LINES = 3             # errors shown at once below the tabs (the page must not grow, B-0400)


class PrinterSettings(SettingsTab):
    def __init__(self, tabctl, settings_win=None):
        SettingsTab.__init__(self, tabctl, settings_win)
        self._form = pm.form_from_cfg(self.cfg_view().get_printer_cfg())      # start values
        self._vars = {}
        self._choice = {}           # key -> {text: value}
        self._rows = {}             # key -> widgets of its row (target tab: hidden per target)
        self._printing = False      # a test page is on its way (printer.test_page sent, no answer yet)
        self._after_id = None

        nb = ttk.Notebook(self)
        nb.pack(fill='both', expand=True, padx=10, pady=(10, 4))
        for tab_key, fields in pm.TABS.items():
            nb.add(self._build_tab(nb, tab_key, fields), text=f' {self._get(tab_key)} ')
        foot = ttk.Frame(self)
        foot.pack(fill='x', padx=10, pady=(0, 6))
        error_label = ttk.Label(foot, wraplength=WRAP, justify='left')
        error_label.pack(anchor='w', fill='x')
        # GUI>TNC-5: wrap at the width the page really has, so a long error never widens it
        foot.bind('<Configure>', lambda e: error_label.configure(wraplength=max(WRAP, e.width - 10)))
        self.set_error_label(error_label)
        self._show_target()
        self._show_control()

    # ------------------------------------------------------------------ build
    def _build_tab(self, parent, tab_key, fields):
        page = ttk.Frame(parent, padding=(10, 8))
        page.columnconfigure(1, weight=1)
        row = 0
        for key, typ in fields:
            row = self._build_field(page, key, typ, row)
        if tab_key == 'prn_tab_target':
            line = ttk.Frame(page)
            line.grid(row=row, column=0, columnspan=3, sticky='w', pady=(6, 0))
            self._test_btn = ttk.Button(line, text=self._get('prn_btn_test'), command=self._test_page)
            self._test_btn.pack(side='left')
            self._state = ttk.Label(line, wraplength=WRAP - 120, justify='left')
            self._state.pack(side='left', padx=(8, 0))
            hint = ttk.Label(page, text=self._get('prn_hint_rights'), wraplength=WRAP, justify='left')
            hint.grid(row=row + 1, column=0, columnspan=3, sticky='w', pady=(4, 0))
            # wrap at the width of the page: fewer lines, the target tab is the tallest (B-0400)
            page.bind('<Configure>', lambda e: hint.configure(wraplength=max(WRAP, e.width - 30)), add='+')
        elif tab_key == 'prn_tab_echo':
            # N22 (KOORDINATION R83): echo printing has no effect yet (printer stage 2 after the release) - every
            # field grey, the stored values stay as they are (a disabled field saves its value unchanged)
            self._grey(page)
            ttk.Label(page, text=self._get('prn_hint_echo'), wraplength=WRAP, justify='left').grid(
                row=row, column=0, columnspan=3, sticky='w', pady=(8, 0))
        return page

    @classmethod
    def _grey(cls, widget):
        for child in widget.winfo_children():
            try:
                child.state(['disabled'])
            except (AttributeError, tk.TclError):
                try:
                    child.configure(state='disabled')
                except tk.TclError:
                    pass
            cls._grey(child)

    def _build_field(self, frame, key, typ, row) -> int:
        text = pm.label(key, self._lang)
        value = self._form[key]
        if typ == 'bool':
            var = tk.BooleanVar(self, value=value)
            box = ttk.Checkbutton(frame, text=text, variable=var)
            box.grid(row=row, column=0, columnspan=3, sticky='w', pady=2)
            self._vars[key] = var
            self._rows[key] = (box,)
            return row + 1
        label = ttk.Label(frame, text=text + ':')
        label.grid(row=row, column=0, sticky='w', pady=2)
        cell = ttk.Frame(frame)
        cell.grid(row=row, column=1, columnspan=2, sticky='we', pady=2, padx=(6, 0))
        var = tk.StringVar(self, value=value)
        if typ == 'choice':
            texts = pm.choice_texts(key, self._lang, current=value)
            self._choice[key] = texts
            var.set(next((t for t, v in texts.items() if str(v) == str(value)), value))
            ttk.Combobox(cell, textvariable=var, values=list(texts), state='readonly', width=34).pack(side='left')
            if key == 'target':
                var.trace_add('write', lambda *_a: self._show_target())
            elif key == 'control':
                var.trace_add('write', lambda *_a: self._show_control())
        elif typ in ('int', 'preset'):
            low, high = pm.limits(key)
            if typ == 'preset':         # preset list, a free number may be typed
                ttk.Combobox(cell, textvariable=var, values=[str(v) for v in pm.PRESETS[key]], width=7).pack(
                    side='left')
            else:
                ttk.Spinbox(cell, textvariable=var, from_=low, to=high, width=7).pack(side='left')
            ttk.Label(cell, text=f"{pm.unit(key)}  ({low}–{high})".strip()).pack(side='left', padx=(4, 0))
        else:
            entry = ttk.Entry(cell, textvariable=var, width=40)
            entry.pack(side='left', fill='x', expand=True)
            if typ == 'path':
                ttk.Button(cell, text='…', width=2, command=lambda k=key: self._browse(k)).pack(side='left',
                                                                                            padx=(4, 0))
        tip = pm.help_text(key, self._lang)
        if tip and typ == 'seq':            # long help: a tooltip, the form tab is the tallest (B-0400)
            Tooltip(entry, tip)
            ttk.Label(cell, text='<ESC>@ · 1B 40').pack(side='left', padx=(8, 0))
        elif tip and typ in ('str', 'path', 'channels', 'preset'):
            ttk.Label(cell, text=tip, wraplength=WRAP - 200, justify='left').pack(side='left', padx=(8, 0))
        self._vars[key] = var
        self._rows[key] = (label, cell)
        if key == 'lpr_queue':
            # P15: shown with the lpr target where lpr/lp does not exist (Windows), else empty
            hint = ttk.Label(frame, text=self._get(pm.target_hint('lpr')) if pm.target_hint('lpr') else '',
                             wraplength=WRAP, justify='left')
            hint.grid(row=row + 1, column=0, columnspan=3, sticky='w')
            self._rows[key] = (label, cell, hint)
            return row + 2
        return row + 1

    # ------------------------------------------------------------------ events
    def _show_target(self):
        target = self._form_now().get('target', 'file')
        shown = pm.visible_fields(target)
        for key, _typ in pm.TABS['prn_tab_target']:
            for widget in self._rows.get(key, ()):
                if key in shown:
                    widget.grid()
                else:
                    widget.grid_remove()

    def _show_control(self):
        shown = pm.visible_form_fields(self._form_now().get('control', 'none'))
        for key, _typ in pm.TABS['prn_tab_form']:
            for widget in self._rows.get(key, ()):
                if key in shown:
                    widget.grid()
                else:
                    widget.grid_remove()

    def _browse(self, key):
        if remote_fields.refuse_picker(self):     # PRIO 98: over the net a path of the core's computer
            return
        try:
            path = filedialog.asksaveasfilename(parent=self, confirmoverwrite=False)
        except tk.TclError:
            return
        if path:
            self._vars[key].set(path)

    def _form_now(self) -> dict:
        form = {}
        for key, var in self._vars.items():
            value = var.get()
            if key in self._choice:
                value = self._choice[key].get(value, value)
            form[key] = value if isinstance(value, bool) else str(value)
        return form

    def _test_page(self):
        if self._printing:
            return
        cfg, self.errors = pm.test_cfg(self._form_now(), self.cfg_view().get_printer_cfg(), self._lang)
        self.show_errors()
        if self.errors:
            return
        show_state(self._state, 'wait', self._get('prn_state_printing'))
        self._test_btn.state(['disabled'])
        self._printing = True
        job, reason = core_link.call_result(self, 'printer.test_page', self._test_done, cfg=cfg)
        if not job:
            self._test_done(False, reason, None)       # no core: say so at once

    def _test_done(self, ok: bool, _error: str, err_key):
        """ the core answered printer.test_page: '' printed, else the error key (a failed job: prn_err_error) """
        self._printing = False
        try:
            if not self.winfo_exists():
                return
            self._test_btn.state(['!disabled'])
            if ok and err_key == '':
                show_state(self._state, 'up', self._get('prn_state_ok'))
            else:
                key = err_key if ok and isinstance(err_key, str) and err_key.startswith('prn_err_') else \
                    'prn_err_error'
                show_state(self._state, 'down', self._get(key))
        except tk.TclError:
            pass                    # the window was closed meanwhile

    # ------------------------------------------------------------------ SettingsTab
    def show_errors(self):
        """ like SettingsTab.show_errors, but at most ERROR_LINES lines, then '… (+n)' """
        lines = self.error_lines()
        if not lines:
            self._error_label.configure(text='')
            return
        shown = lines[:ERROR_LINES]
        if len(lines) > ERROR_LINES:
            shown[-1] += f'  … (+{len(lines) - ERROR_LINES})'
        show_state(self._error_label, 'down', ('\n' + STATE_SYMBOL['down'] + ' ').join(shown))

    def destroy_win(self):
        if self._after_id is not None:
            try:
                self.after_cancel(self._after_id)
            except tk.TclError:
                pass                # already gone with the window
            self._after_id = None
        SettingsTab.destroy_win(self)

    def has_changes(self) -> bool:
        return pm.has_changes(self._form_now(), self.cfg_view().get_printer_cfg())

    def save_config(self) -> bool:
        form = self._form_now()
        old = self.cfg_view().get_printer_cfg()
        new, self.errors = pm.collect(form, old, self._lang)
        self.show_errors()
        if self.errors:
            return False
        self._form = pm.form_from_cfg(new)
        if new == old:
            return False
        with cfg_tx(self) as tx:
            tx.set_printer_cfg(new)
        return True

