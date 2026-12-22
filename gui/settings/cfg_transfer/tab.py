"""
Settings tab "Export/Import" (K6).

Layout with grid and field groups like gui/settings/port_settings/tab.py. What is exported or
imported and every check comes from model.py (Tk-free); this module only builds widgets, asks
for files and confirmation, and shows results. The tab has no save_config(): an import writes
and saves at once (after a backup), then the settings window rebuilds its tabs so "Save"
cannot write old form values over the imported ones.
"""
import os
import tkinter as tk
from tkinter import ttk, filedialog, messagebox, font as tkfont

from cfg import cfg_transfer as T
from cfg.popt_config import POPT_CFG
from fnc.str_fnc import get_strTab
from gui.settings.cfg_transfer import model
from gui.settings.port_settings.common import show_state, text_colors

SECTION_COLUMNS = 5


HINT_WRAP = 900     # px: the page room shrinks when the settings tab column is wider (other languages, R40)


class ConfigTransferTab(ttk.Frame):
    def __init__(self, tabctl, settings_win):
        ttk.Frame.__init__(self, tabctl, padding=(10, 6))
        self._settings_win = settings_win
        self._lang = POPT_CFG.get_guiCFG_language()
        self._export_form = model.export_form()
        self._section_vars = {}
        self._doc = None
        self._doc_name = ''
        self._import_form = None
        self._rows = []
        self.errors = []
        self.columnconfigure(0, weight=1)
        self.rowconfigure(1, weight=1)
        self._build_export()
        self._build_import()

    def _get(self, key: str) -> str:
        return get_strTab(key, self._lang)

    def _mode_text(self, mode: str) -> str:
        return self._get('cfg_mode_replace' if mode == T.MODE_REPLACE else 'cfg_mode_merge')

    # ------------------------------------------------------------------ export
    def _build_export(self):
        frame = ttk.LabelFrame(self, text=self._get('cfg_export_title'), padding=(8, 4))
        frame.grid(row=0, column=0, sticky='we')
        frame.columnconfigure(0, weight=1)
        ttk.Label(frame, text=self._get('cfg_export_hint'), wraplength=HINT_WRAP, justify='left').grid(
            row=0, column=0, sticky='w')

        sections = ttk.Frame(frame)
        sections.grid(row=1, column=0, sticky='w', pady=(4, 0))
        for i, name in enumerate(T.SECTIONS):
            var = tk.BooleanVar(self, value=self._export_form['sections'][name])
            var.trace_add('write', lambda *_args: self._update_export_form())
            self._section_vars[name] = var
            ttk.Checkbutton(sections, text=self._get(model.section_label_key(name)), variable=var).grid(
                row=i // SECTION_COLUMNS, column=i % SECTION_COLUMNS, sticky='w', padx=(0, 14))

        options = ttk.Frame(frame)
        options.grid(row=2, column=0, sticky='w', pady=(4, 0))
        ttk.Button(options, text=self._get('cfg_all'), command=lambda: self._set_all_sections(True)).grid(
            row=0, column=0, padx=(0, 4))
        ttk.Button(options, text=self._get('cfg_none'), command=lambda: self._set_all_sections(False)).grid(
            row=0, column=1, padx=(0, 14))
        self._secrets_var = tk.BooleanVar(self, value=False)
        self._strip_var = tk.BooleanVar(self, value=False)
        self._secrets_var.trace_add('write', lambda *_args: self._update_export_form())
        self._strip_var.trace_add('write', lambda *_args: self._update_export_form())
        ttk.Checkbutton(options, text=self._get('cfg_with_secrets'), variable=self._secrets_var).grid(
            row=0, column=2, sticky='w', padx=(0, 14))
        # below 'with secrets': in one row they were 33 px too wide in PT with DejaVu +10 % (R40, all languages)
        ttk.Checkbutton(options, text=self._get('cfg_strip_addresses'), variable=self._strip_var).grid(
            row=1, column=2, sticky='w', padx=(0, 14))
        self._secrets_warn = ttk.Label(frame, anchor='w')
        self._secrets_warn.grid(row=3, column=0, sticky='w')

        action = ttk.Frame(frame)
        action.grid(row=4, column=0, sticky='we', pady=(4, 0))
        action.columnconfigure(1, weight=1)
        ttk.Button(action, text=self._get('cfg_export_btn'), command=self._export).grid(row=0, column=0)
        self._export_state = ttk.Label(action, anchor='w', wraplength=760, justify='left')
        self._export_state.grid(row=0, column=1, sticky='we', padx=(10, 0))

    def _set_all_sections(self, value: bool):
        for var in self._section_vars.values():
            var.set(value)

    def _update_export_form(self):
        self._export_form['sections'] = {name: bool(var.get()) for name, var in self._section_vars.items()}
        self._export_form['with_secrets'] = bool(self._secrets_var.get())
        self._export_form['strip_addresses'] = bool(self._strip_var.get())
        if self._export_form['with_secrets']:
            show_state(self._secrets_warn, 'wait', self._get('cfg_secrets_warn'))
        else:
            self._secrets_warn.configure(text='')

    def _export(self):
        self._update_export_form()
        self.errors = model.export_errors(self._export_form)
        if self.errors:
            self._show_errors(self._export_state)
            return
        filename = filedialog.asksaveasfilename(
            parent=self, defaultextension='.json', initialfile=model.default_filename(),
            filetypes=[('JSON', '*.json'), ('*', '*')])
        if not filename:
            return
        self.errors = model.run_export(POPT_CFG, self._export_form, filename)
        if self.errors:
            self._show_errors(self._export_state)
            return
        show_state(self._export_state, 'up', self._get('cfg_export_done').format(filename))

    # ------------------------------------------------------------------ import
    def _build_import(self):
        frame = ttk.LabelFrame(self, text=self._get('cfg_import_title'), padding=(8, 4))
        frame.grid(row=1, column=0, sticky='nsew', pady=(4, 0))
        frame.columnconfigure(0, weight=1)
        frame.rowconfigure(3, weight=1)
        ttk.Label(frame, text=self._get('cfg_import_hint'), wraplength=HINT_WRAP, justify='left').grid(
            row=0, column=0, sticky='w')

        head = ttk.Frame(frame)
        head.grid(row=1, column=0, sticky='we', pady=(4, 0))
        head.columnconfigure(1, weight=1)
        ttk.Button(head, text=self._get('cfg_open_btn'), command=self._open).grid(row=0, column=0)
        self._file_label = ttk.Label(head, anchor='w', wraplength=760, justify='left')
        self._file_label.grid(row=0, column=1, sticky='we', padx=(10, 0))

        body = ttk.Frame(frame)
        body.grid(row=3, column=0, sticky='nsew', pady=(4, 0))
        body.columnconfigure(2, weight=1)
        body.rowconfigure(0, weight=1)
        columns = ('sel', 'section', 'mode', 'changes', 'restart')
        self._tree = ttk.Treeview(body, columns=columns, show='headings', height=5, selectmode='browse')
        heads = dict(sel='', section='cfg_col_section', mode='cfg_col_mode', changes='cfg_col_changes',
                     restart='cfg_col_restart')
        # column width from the longest text of the active language
        texts = dict(sel=['☑'],
                     section=[self._get(model.section_label_key(n)) for n in T.SECTIONS],
                     mode=[self._mode_text(T.MODE_MERGE), self._mode_text(T.MODE_REPLACE)],
                     changes=[self._get('cfg_no_changes'), '9999'],
                     restart=[self._get('cfg_restart_yes')])
        measure = tkfont.nametofont('TkDefaultFont').measure
        for col in columns:
            head = self._get(heads[col]) if heads[col] else ''
            width = max(measure(t) for t in texts[col] + [head]) + 20
            self._tree.heading(col, text=head)
            self._tree.column(col, width=width, stretch=False, anchor='center' if col == 'sel' else 'w')
        self._tree.grid(row=0, column=0, sticky='ns')
        tree_scroll = ttk.Scrollbar(body, orient='vertical', command=self._tree.yview)
        tree_scroll.grid(row=0, column=1, sticky='ns')
        self._tree.configure(yscrollcommand=tree_scroll.set)
        self._tree.bind('<<TreeviewSelect>>', lambda _e: self._on_row_select())
        fg, bg, cursor = text_colors(self)
        self._details = tk.Text(body, height=5, width=40, wrap='none', state='disabled',
                                foreground=fg, background=bg, insertbackground=cursor)
        self._details.grid(row=0, column=2, sticky='nsew', padx=(10, 0))
        scroll = ttk.Scrollbar(body, orient='vertical', command=self._details.yview)
        scroll.grid(row=0, column=3, sticky='ns')
        self._details.configure(yscrollcommand=scroll.set)

        # selection, mode and the import button in one row: classic/clam need the room (GUI-2>CONFIG-12)
        row_ctl = ttk.Frame(frame)
        row_ctl.grid(row=2, column=0, sticky='we', pady=(4, 0))
        row_ctl.columnconfigure(4, weight=1)
        self._sel_var = tk.BooleanVar(self, value=False)
        self._sel_check = ttk.Checkbutton(row_ctl, variable=self._sel_var, command=self._on_sel_change,
                                          state='disabled')
        self._sel_check.grid(row=0, column=0, sticky='w', padx=(0, 14))
        ttk.Label(row_ctl, text=self._get('cfg_col_mode') + ':').grid(row=0, column=1, padx=(0, 4))
        self._mode_texts = [self._mode_text(T.MODE_MERGE), self._mode_text(T.MODE_REPLACE)]
        self._mode_var = tk.StringVar(self, value='')
        self._mode_box = ttk.Combobox(row_ctl, textvariable=self._mode_var, values=self._mode_texts,
                                      state='disabled', width=max(len(t) for t in self._mode_texts) + 1)
        self._mode_box.grid(row=0, column=2, sticky='w')
        self._mode_box.bind('<<ComboboxSelected>>', lambda _e: self._on_mode_change())

        self._import_btn = ttk.Button(row_ctl, text=self._get('cfg_import_btn'), command=self._import,
                                      state='disabled')
        self._import_btn.grid(row=0, column=3, padx=(20, 0))
        self._import_state = ttk.Label(row_ctl, anchor='w', wraplength=560, justify='left')
        self._import_state.grid(row=0, column=4, sticky='we', padx=(10, 0))

        ttk.Label(frame, text=self._get('cfg_modes_hint'), wraplength=HINT_WRAP, justify='left').grid(
            row=4, column=0, sticky='w', pady=(4, 0))

    def _open(self):
        filename = filedialog.askopenfilename(parent=self, filetypes=[('JSON', '*.json'), ('*', '*')])
        if not filename:
            return
        self.load_file(filename)

    def load_file(self, filename: str):
        """ Reads and checks the file, shows its sections with the changes they would make. """
        doc, self.errors = model.load_file(filename)
        self._doc = doc
        self._doc_name = os.path.basename(filename)
        self._import_state.configure(text='')
        if self.errors:
            self._file_label.configure(text='')
            self._import_form = None
            self._rows = []
            self._build_rows()
            self._show_errors(self._import_state)
            return
        self._import_form = model.import_form(doc)
        self._show_file_info()
        self._refresh_rows()

    def _show_file_info(self):
        info = model.file_info(self._doc)
        text = self._get('cfg_file_info').format(self._doc_name, info['created'], info['popt_ver'])
        extra = []
        if not info['with_secrets']:
            extra.append(self._get('cfg_file_no_secrets'))
        if info['strip_addresses']:
            extra.append(self._get('cfg_file_no_addresses'))
        if extra:
            text += ' (' + ', '.join(extra) + ')'
        if info['ignored']:
            text += '\n' + self._get('cfg_file_ignored').format(', '.join(info['ignored']))
        show_state(self._file_label, 'off', text)

    def _refresh_rows(self, select=None):
        try:
            get_handler = getattr(self._settings_win, 'get_popt_handler', None)
            self._rows = model.import_rows(POPT_CFG, self._doc, self._import_form,
                                           popt_handler=get_handler() if callable(get_handler) else None)
        except T.TransferError as e:
            self._rows = []
            self.errors = [('file', 'cfg_err_invalid', (str(e),))]
            self._show_errors(self._import_state)
        self._build_rows(select)

    def _build_rows(self, select=None):
        self._tree.delete(*self._tree.get_children())
        self._set_details([])
        for row in self._rows:
            name = row['name']
            self._tree.insert('', 'end', iid=name, values=(
                '☑' if self._import_form['selected'].get(name) else '☐',
                self._get(row['label_key']),
                self._mode_text(row['mode']),
                str(row['changes']) if row['changes'] else self._get('cfg_no_changes'),
                self._get('cfg_restart_yes') if row['restart'] else '',
            ))
        if select and self._tree.exists(select):
            self._tree.selection_set(select)
            self._tree.see(select)
        elif self._rows:
            self._tree.selection_set(self._rows[0]['name'])
        else:
            self._on_row_select()
        self._update_import_btn()

    def _selected_row(self):
        sel = self._tree.selection()
        if not sel:
            return None
        return next((row for row in self._rows if row['name'] == sel[0]), None)

    def _on_row_select(self):
        row = self._selected_row()
        if row is None:
            self._sel_check.configure(text='', state='disabled')
            self._mode_box.configure(state='disabled')
            self._mode_var.set('')
            self._set_details([])
            return
        name = row['name']
        self._sel_check.configure(text=self._get(row['label_key']), state='normal')
        self._sel_var.set(bool(self._import_form['selected'].get(name)))
        self._mode_box.configure(state='readonly')
        self._mode_var.set(self._mode_text(self._import_form['modes'].get(name, T.MODE_MERGE)))
        self._show_details(row)

    def _on_sel_change(self):
        row = self._selected_row()
        if row is None:
            return
        self._import_form['selected'][row['name']] = bool(self._sel_var.get())
        if row['name'] in model.PREVIEW_DEPENDS_ON:
            # other sections depend on this choice (automation rules on ports of the same file)
            self._refresh_rows(select=row['name'])
            return
        self._tree.set(row['name'], 'sel', '☑' if self._sel_var.get() else '☐')
        self._update_import_btn()

    def _on_mode_change(self):
        row = self._selected_row()
        if row is None:
            return
        mode = T.MODE_REPLACE if self._mode_var.get() == self._mode_text(T.MODE_REPLACE) else T.MODE_MERGE
        if self._import_form['modes'].get(row['name']) == mode:
            return
        self._import_form['modes'][row['name']] = mode
        self._refresh_rows(select=row['name'])

    def select_row(self, name: str):
        self._tree.selection_set(name)
        self._on_row_select()

    def _update_import_btn(self):
        ok = self._doc is not None and bool(model.selected_sections(self._import_form or {}))
        self._import_btn.configure(state='normal' if ok else 'disabled')

    def _show_details(self, row: dict):
        kept, weaker = row.get('kept_local'), row.get('weaker')
        kept_line = [self._get('cfg_import_kept_local').format(model.kept_local_text(kept))] if kept else []
        if weaker:
            kept_line.append(self._get('cfg_import_weaker').format(model.kept_local_text(weaker)))
        if row.get('refused'):
            # automation rules not taken (GPIO, unknown port, schema): R41
            kept_line.append(self._get('cfg_import_refused').format(model.kept_local_text(row['refused'])))
        if not row['changes']:
            self._set_details([self._get(row['label_key']) + ': ' + self._get('cfg_no_changes')] + kept_line)
            return
        lines = [self._get(row['label_key']) + ':'] + row['details']
        if row['more']:
            lines.append(self._get('cfg_details_more').format(row['more']))
        self._set_details(lines + kept_line)

    def _set_details(self, lines):
        self._details.configure(state='normal')
        self._details.delete('1.0', 'end')
        self._details.insert('end', '\n'.join(lines))
        self._details.configure(state='disabled')

    def _import(self):
        self.errors = model.import_errors(self._doc, self._import_form or {})
        if self.errors:
            self._show_errors(self._import_state)
            return
        names = model.selected_sections(self._import_form)
        summary = '\n'.join('- {}: {}'.format(self._get(model.section_label_key(n)),
                                              self._mode_text(self._import_form['modes'][n])) for n in names)
        if not messagebox.askyesno(self._get('cfg_import_confirm_title'),
                                   self._get('cfg_import_confirm').format(summary), parent=self):
            return
        get_handler = getattr(self._settings_win, 'get_popt_handler', None)
        result, self.errors = model.run_import(POPT_CFG, self._doc, self._import_form,
                                               popt_handler=get_handler() if callable(get_handler) else None)
        if self.errors:
            self._show_errors(self._import_state)
            return
        text = self._get('cfg_import_done').format(result['backup'])
        if result['restart']:
            text += '\n' + self._get('cfg_restart_hint')
        if result.get('review'):
            # imported external programs come without autostart (DEV-Direwolf)
            text += '\n' + self._get('dw_import_review').format(', '.join(result['review']))
        if result.get('kept_local'):
            # files, devices, programs and network addresses stay local (pipe finding M10)
            text += '\n' + self._get('cfg_import_kept_local').format(model.kept_local_text(result['kept_local']))
        if result.get('weaker'):
            # security rule modes weaker than locally: taken, the user checks them (R27)
            text += '\n' + self._get('cfg_import_weaker').format(model.kept_local_text(result['weaker']))
        if result.get('refused'):
            # automation rules not taken (R41)
            text += '\n' + self._get('cfg_import_refused').format(model.kept_local_text(result['refused']))
        self._sys_msg(text)
        messagebox.showinfo(self._get('cfg_import_title'), text, parent=self)
        # the other tabs still hold the old values: rebuild them (this tab included)
        reinit = getattr(self._settings_win, 'reinit_tabs', None)
        if callable(reinit):
            self._settings_win.after_idle(reinit)

    # ------------------------------------------------------------------ helpers
    def _sys_msg(self, text: str):
        try:
            self._settings_win.get_root_gui().sysMsg_to_monitor(text)
        except AttributeError:
            pass

    def _show_errors(self, label):
        lines = [self._get(key).format(*args) for _field, key, args in self.errors]
        if lines:
            show_state(label, 'down', '  '.join(lines))
        else:
            label.configure(text='')
