"""
Settings page "Database" (DEV-DB, gap audit R42 U2; style after gui/settings/guiPrinterSettings.py).

Three inner tabs (storage / nightly job / retention), so the main frame never scrolls (B-0400). The MySQL login
fields are hidden with SQLite (grid_remove). Logic in gui/settings/db_model.py (Tk-free); the page only writes
POPT_CFG (set_db_cfg, set_db_maint_cfg) and never opens the database itself (B-0049). db_cfg takes effect after a
restart, db_maint_cfg the next night. Both are local only. The password field is masked; it is never shown in
errors or logs.
"""
import tkinter as tk
from tkinter import filedialog, ttk

from cfg.popt_config import POPT_CFG  # noqa: F401  (the local mirror reads this module's POPT_CFG)
from gui.settings.cfg_write import cfg_tx
from gui.settings import db_model as dm
from gui.settings.port_settings.common import STATE_SYMBOL, show_state
from gui.settings.settings_base import SettingsTab
from gui.settings import remote_fields

WRAP = 560
TIP_WRAP = 500             # hint under a field: beside the label column (560 was 12 px too wide, clam +10 %)
ERROR_LINES = 3             # errors shown at once below the tabs (the page must not grow, B-0400)
MASK = '•'


class DBSettings(SettingsTab):
    def __init__(self, tabctl, settings_win=None):
        SettingsTab.__init__(self, tabctl, settings_win)
        self._form = dm.form_from_cfg(self.cfg_view().get_db_cfg(), self.cfg_view().get_db_maint_cfg())
        self._vars = {}
        self._choice = {}           # key -> {text: value}
        self._rows = {}             # key -> widgets of its row (storage tab: hidden with SQLite)
        self._password_entry = None
        self._show_pw = tk.BooleanVar(self, value=False)

        nb = ttk.Notebook(self)
        nb.pack(fill='both', expand=True, padx=10, pady=(10, 4))
        for tab_key, fields in dm.TABS.items():
            nb.add(self._build_tab(nb, tab_key, fields), text=f' {self._get(tab_key)} ')
        foot = ttk.Frame(self)
        foot.pack(fill='x', padx=10, pady=(0, 6))
        error_label = ttk.Label(foot, wraplength=WRAP, justify='left')
        error_label.pack(anchor='w', fill='x')
        foot.bind('<Configure>', lambda e: error_label.configure(wraplength=max(WRAP, e.width - 10)))
        self.set_error_label(error_label)
        self._show_backend()

    # ------------------------------------------------------------------ build
    def _build_tab(self, parent, tab_key, fields):
        page = ttk.Frame(parent, padding=(10, 8))
        page.columnconfigure(1, weight=1)
        row = 0
        for key, typ in fields:
            row = self._build_field(page, key, typ, row)
        hint_key = {'db_tab_backend': 'db_hint_restart', 'db_tab_maint': 'db_hint_maint'}.get(tab_key)
        if tab_key == 'db_tab_backend':
            self._sqlite_hint = ttk.Label(page, text=self._get('db_hint_sqlite'), wraplength=WRAP, justify='left')
            self._sqlite_hint.grid(row=row, column=0, columnspan=3, sticky='w', pady=(6, 0))
            row += 1
        if hint_key:
            hint = ttk.Label(page, text=self._get(hint_key), wraplength=WRAP, justify='left')
            hint.grid(row=row, column=0, columnspan=3, sticky='w', pady=(8, 0))
            page.bind('<Configure>', lambda e, h=hint: h.configure(wraplength=max(WRAP, e.width - 30)), add='+')
        return page

    def _build_field(self, frame, key, typ, row) -> int:
        text = dm.label(key, self._lang)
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
            texts = dm.choice_texts(key, self._lang)
            self._choice[key] = texts
            var.set(next((t for t, v in texts.items() if str(v) == str(value)), value))
            ttk.Combobox(cell, textvariable=var, values=list(texts), state='readonly', width=30).pack(side='left')
            if key == 'backend':
                var.trace_add('write', lambda *_a: self._show_backend())
        elif typ == 'int':
            low, high = dm.limits(key)
            ttk.Spinbox(cell, textvariable=var, from_=low, to=high, width=7).pack(side='left')
            ttk.Label(cell, text=f"({low}–{high})").pack(side='left', padx=(4, 0))
        elif typ == 'time':
            ttk.Entry(cell, textvariable=var, width=7).pack(side='left')
            ttk.Label(cell, text='HH:MM').pack(side='left', padx=(4, 0))
        elif typ == 'secret':
            self._password_entry = ttk.Entry(cell, textvariable=var, width=30, show=MASK)
            self._password_entry.pack(side='left')
            ttk.Checkbutton(cell, text=self._get('db_show_password'), variable=self._show_pw,
                            command=self._toggle_password).pack(side='left', padx=(8, 0))
        else:
            entry = ttk.Entry(cell, textvariable=var, width=40 if typ == 'path' else 30)
            entry.pack(side='left', fill='x', expand=typ == 'path')
            if typ == 'path':
                ttk.Button(cell, text='…', width=2, command=lambda k=key: self._browse(k)).pack(side='left',
                                                                                            padx=(4, 0))
        tip = dm.help_text(key, self._lang)
        self._vars[key] = var
        if tip and typ in ('path', 'host', 'int'):
            tip_label = ttk.Label(frame, text=tip, wraplength=TIP_WRAP, justify='left')
            tip_label.grid(row=row + 1, column=1, columnspan=2, sticky='w', padx=(6, 0))
            self._rows[key] = (label, cell, tip_label)
            return row + 2
        self._rows[key] = (label, cell)
        return row + 1

    # ------------------------------------------------------------------ events
    def _show_backend(self):
        backend = self._form_now().get('backend', 'sqlite')
        shown = dm.visible_fields(backend)
        for key, _typ in dm.TABS['db_tab_backend']:
            for widget in self._rows.get(key, ()):
                if key in shown:
                    widget.grid()
                else:
                    widget.grid_remove()
        if backend == 'mysql':
            self._sqlite_hint.grid_remove()
        else:
            self._sqlite_hint.grid()

    def _toggle_password(self):
        if self._password_entry is not None:
            self._password_entry.configure(show='' if self._show_pw.get() else MASK)

    def _browse(self, key):
        if remote_fields.refuse_picker(self):     # PRIO 98: over the net a path of the core's computer
            return
        try:
            path = filedialog.askdirectory(parent=self, mustexist=False)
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

    def has_changes(self) -> bool:
        return dm.has_changes(self._form_now(), self.cfg_view().get_db_cfg(), self.cfg_view().get_db_maint_cfg())

    def save_config(self) -> bool:
        old_db, old_maint = self.cfg_view().get_db_cfg(), self.cfg_view().get_db_maint_cfg()
        new_db, new_maint, self.errors = dm.collect(self._form_now(), old_db, old_maint, self._lang)
        self.show_errors()
        if self.errors:
            return False
        self._form = dm.form_from_cfg(new_db, new_maint)
        changed = False
        with cfg_tx(self) as tx:
            if new_db != old_db:
                tx.set_db_cfg(new_db)
                changed = True
            if new_maint != old_maint:
                tx.set_db_maint_cfg(new_maint)
                changed = True
        return changed
