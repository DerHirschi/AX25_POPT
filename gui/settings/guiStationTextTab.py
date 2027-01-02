"""
Settings › Stations › <station> › tab "Text variants" (PRIO 52 P52-4, DEV-CLI; sketch reviewed by DEV-GUI,
GUI>CLI-6). Inner notebook: Texts | Ports & schedule | Preview. grid/pack only, no place.

All logic is in gui/settings/station_text_model.py (Tk-free). This tab keeps a form and writes nothing:
the station window calls errors() and apply() when the station is saved, so Cancel leaves files and
configuration as they were (also after deleting a variant). Text fields get cut/copy/paste from
gui/gui_classes/guiCL_text_menu (installed once per Tk root), not from the old right-click menu.
No lock is taken here: the configuration is read once when the tab is made.
"""
import tkinter as tk
from datetime import datetime
from tkinter import messagebox, ttk

from cfg.popt_config import POPT_CFG
from cfg.station_text_cfg import PORT_NO_CTEXT, TEXT_KINDS
from fnc.str_fnc import get_strTab
from gui.gui_classes.guiCL_ask import ask_string
from gui.gui_classes.guiCL_info import info_icon
from gui.gui_classes.guiCL_scrollframe import ScrollFrame
from gui.gui_classes.guiCL_tooltip import Tooltip
from gui.settings import station_text_model as M
from gui.settings.port_settings.common import show_state
from gui import fonts
from gui.text_preview import TextView, open_text_preview

KIND_KEYS = {'ctx': 'c_text', 'btx': 'q_text', 'itx': 'i_text', 'litx': 'li_text', 'atx': 'news_text'}


class StationTextTab(ttk.Frame):
    def __init__(self, master, call: str, text_cfg: dict, load, ports, normal_texts=None, ansi_on=(),
                 normal_ansi=None, example_vars=None):
        """ load(file name) -> str or None; ports [(port_id, name)]; normal_texts() -> {kind: text};
        R83-2 D4: ansi_on the stored text keys with the switch 'ANSI' on, normal_ansi() -> the normal tabs' kinds
        with it on (for the preview); D6: example_vars(ansi) -> (text -> text with the example values) """
        ttk.Frame.__init__(self, master)
        self._lang = POPT_CFG.get_guiCFG_language()
        self._call = call
        self._normal_texts = normal_texts or (lambda: {})
        self._normal_ansi = normal_ansi or (lambda: ())
        self._example_vars = example_vars or (lambda ansi: (lambda text: M.example_text(text, call, ansi=ansi)))
        self.form = M.form_from_cfg(text_cfg, load, call)
        for variant in self.form['variants']:          # the switch 'ANSI' of each variant text (R83-2 D4)
            variant['ansi'] = {k for k in TEXT_KINDS if f"{variant['name']}.{k}" in set(ansi_on)}
        self._ports = list(ports)
        for port_id in sorted(self.form['ports']):
            if port_id not in [p for p, _ in self._ports]:
                self._ports.append((port_id, ''))
        self._cur_variant = None
        self._cur_kind = 'ctx'
        self._sched_rows = []
        self._port_vars = {}

        self._nb = ttk.Notebook(self)
        self._nb.pack(fill='both', expand=True)
        self._tab_texts = ttk.Frame(self._nb)
        self._tab_ports = ttk.Frame(self._nb)
        self._tab_preview = ttk.Frame(self._nb)
        self._nb.add(self._tab_texts, text=self._t('stx_sub_texts'))
        self._nb.add(self._tab_ports, text=self._t('stx_sub_ports'))
        self._nb.add(self._tab_preview, text=self._t('stx_sub_preview'))
        self._build_texts()
        self._build_ports()
        self._build_preview()
        self._refresh_variants()
        self._check()

    def _t(self, key: str) -> str:
        return get_strTab(key, self._lang)

    def _kind_label(self, kind: str) -> str:
        return self._t(KIND_KEYS[kind])

    # ------------------------------------------------------------------ texts
    def _build_texts(self):
        frm = self._tab_texts
        frm.columnconfigure(1, weight=1)
        frm.rowconfigure(0, weight=1)
        left = ttk.LabelFrame(frm, text=f" {self._t('stx_variants')} ")
        left.grid(row=0, column=0, sticky='ns', padx=5, pady=5)
        # height 4 (was 8, 6): a minimum, the list grows with the room (fit test, all languages, R40; built-in
        # themes +10 %: the button below was cut by 10 px, GUI-2 22.12.)
        self._var_list = tk.Listbox(left, height=4, width=18, exportselection=False)
        self._var_list.pack(fill='y', expand=True, padx=5, pady=5)
        self._var_list.bind('<<ListboxSelect>>', lambda e: self._select_variant())
        for key, cmd in (('stx_new', self._new_variant), ('stx_rename', self._rename_variant),
                         ('stx_delete', self._delete_variant)):
            ttk.Button(left, text=self._t(key), command=cmd).pack(fill='x', padx=5, pady=2)

        right = ttk.Frame(frm)
        right.grid(row=0, column=1, sticky='nsew', padx=5, pady=5)
        right.columnconfigure(0, weight=1)
        right.rowconfigure(1, weight=1)
        top = ttk.Frame(right)
        top.grid(row=0, column=0, sticky='ew')
        ttk.Label(top, text=self._t('stx_kind')).pack(side='left')
        self._kind_var = tk.StringVar(self, value=self._kind_label('ctx'))
        self._kind_box = ttk.Combobox(top, textvariable=self._kind_var, state='readonly', width=18,
                                      values=[self._kind_label(k) for k in TEXT_KINDS])
        self._kind_box.pack(side='left', padx=5)
        self._kind_box.bind('<<ComboboxSelected>>', lambda e: self._select_kind())
        # R83-2 D4: the switch 'ANSI' of the shown variant text (each variant and kind on its own)
        self._ansi_var = tk.BooleanVar(self, value=False)
        self._ansi_check = ttk.Checkbutton(top, text=self._t('stx_ansi_text'), variable=self._ansi_var)
        self._ansi_check.pack(side='left', padx=(10, 0))
        Tooltip(self._ansi_check, lambda: self._t('stx_ansi_text_tip'))
        self._preview_btn = ttk.Button(top, text=self._t('stx_preview_btn'), command=self.open_preview)
        self._preview_btn.pack(side='left', padx=(10, 0))
        Tooltip(self._preview_btn, lambda: self._t('stx_preview_tip'))
        self._editor = tk.Text(right, width=60, height=12, wrap='none', undo=True, font=fonts.mono(right, 12))
        self._editor.grid(row=1, column=0, sticky='nsew', pady=5)
        self._editor_hint = ttk.Label(right, text=self._t('stx_empty_hint'), wraplength=520)
        self._editor_hint.grid(row=2, column=0, sticky='w')

    def _store_editor(self):
        if self._cur_variant is None:
            return
        for variant in self.form['variants']:
            if variant['name'] == self._cur_variant:
                variant['texts'][self._cur_kind] = self._editor.get('1.0', 'end-1c')
                on = variant.setdefault('ansi', set())
                if self._ansi_var.get():
                    on.add(self._cur_kind)
                else:
                    on.discard(self._cur_kind)

    def _load_editor(self):
        self._editor.configure(state='normal')
        self._editor.delete('1.0', 'end')
        variant = next((v for v in self.form['variants'] if v['name'] == self._cur_variant), None)
        if variant is None:
            self._editor.insert('1.0', self._t('stx_no_variant'))
            self._editor.configure(state='disabled')
            self._ansi_var.set(False)
            self._ansi_check.state(['disabled'])
            self._preview_btn.state(['disabled'])
            return
        self._ansi_check.state(['!disabled'])
        self._preview_btn.state(['!disabled'])
        self._ansi_var.set(self._cur_kind in variant.get('ansi', ()))
        self._editor.insert('1.0', variant['texts'].get(self._cur_kind, ''))
        self._editor.edit_reset()

    def _select_variant(self):
        sel = self._var_list.curselection()
        if not sel:
            return
        self._store_editor()
        self._cur_variant = self._var_list.get(sel[0])
        self._load_editor()

    def _select_kind(self):
        self._store_editor()
        labels = [self._kind_label(k) for k in TEXT_KINDS]
        self._cur_kind = TEXT_KINDS[labels.index(self._kind_var.get())] if self._kind_var.get() in labels else 'ctx'
        self._load_editor()

    def _refresh_variants(self, select=None):
        names = M.names(self.form)
        self._var_list.delete(0, 'end')
        for name in names:
            self._var_list.insert('end', name)
        if select is None:
            select = self._cur_variant if self._cur_variant in names else (names[0] if names else None)
        self._cur_variant = select
        if select is not None:
            self._var_list.selection_set(names.index(select))
        self._load_editor()
        self._refresh_port_values()
        self._rebuild_schedule()
        self._refresh_afk_values()
        self._refresh_preview_values()

    def _ask_name(self, initial=''):
        return ask_string(self._t('stx_tab'), self._t('stx_name_prompt'), initialvalue=initial,
                          parent=self)

    def _new_variant(self, name=None):
        name = self._ask_name() if name is None else name
        if name is None:
            return ''
        self._store_editor()
        err = M.add_variant(self.form, name)
        if err:
            messagebox.showerror(self._t('stx_tab'), self._t(err), parent=self)
            return err
        self._refresh_variants(select=name.strip().lower())
        self._check()
        return ''

    def _rename_variant(self, new=None):
        if self._cur_variant is None:
            return ''
        new = self._ask_name(self._cur_variant) if new is None else new
        if new is None:
            return ''
        self._store_editor()
        self._sync_ports_schedule()
        err = M.rename_variant(self.form, self._cur_variant, new)
        if err:
            messagebox.showerror(self._t('stx_tab'), self._t(err), parent=self)
            return err
        self._refresh_variants(select=new.strip().lower())
        self._check()
        return ''

    def _delete_variant(self, ask=True):
        if self._cur_variant is None:
            return False
        if ask and not messagebox.askyesno(self._t('stx_tab'), self._t('stx_del_ask').format(self._cur_variant),
                                           parent=self):
            return False
        self._sync_ports_schedule()
        M.remove_variant(self.form, self._cur_variant)      # files: only when the station is saved
        self._cur_variant = None
        self._refresh_variants()
        self._check()
        return True

    # ------------------------------------------------------------------ ports & schedule
    def _port_display(self):
        return [f"– {self._t('stx_port_normal')} –", f"– {self._t('stx_port_off')} –"] + M.names(self.form)

    def _to_display(self, value):
        disp = self._port_display()
        if value == '':
            return disp[0]
        if value == PORT_NO_CTEXT:
            return disp[1]
        return value

    def _from_display(self, text):
        disp = self._port_display()
        if text == disp[0]:
            return ''
        if text == disp[1]:
            return PORT_NO_CTEXT
        return text

    def _build_ports(self):
        # many ports and 8 time windows need more than the tab: the page scrolls (GUI>CLI-7)
        self._tab_ports.columnconfigure(0, weight=1)
        self._tab_ports.rowconfigure(0, weight=1)
        self._ports_scroll = ScrollFrame(self._tab_ports)
        self._ports_scroll.grid(row=0, column=0, sticky='nsew')
        frm = self._ports_scroll.inner
        frm.columnconfigure(0, weight=1)
        ports = ttk.LabelFrame(frm, text=f" {self._t('stx_ports')} ")
        ports.grid(row=0, column=0, sticky='ew', padx=5, pady=(5, 2))
        self._port_boxes = {}
        cols = 3 if len(self._ports) > 8 else 2      # many ports: fewer rows, the schedule stays in the tab
        for i, (port_id, name) in enumerate(sorted(self._ports)):
            ttk.Label(ports, text=f'{port_id}  {name}'.rstrip()).grid(row=i // cols, column=(i % cols) * 2,
                                                                       sticky='w', padx=5, pady=1)
            var = tk.StringVar(self, value=self._to_display(self.form['ports'].get(port_id, '')))
            box = ttk.Combobox(ports, textvariable=var, state='readonly', width=18)
            box.grid(row=i // cols, column=(i % cols) * 2 + 1, sticky='w', padx=5, pady=1)
            box.bind('<<ComboboxSelected>>', lambda e: self._changed())
            self._port_vars[port_id] = var
            self._port_boxes[port_id] = box
        row = (len(self._ports) + cols - 1) // cols
        self._mode_var = tk.StringVar(self, value=self.form.get('port_mode', 'replace'))
        for j, (value, key) in enumerate((('replace', 'stx_mode_replace'), ('append', 'stx_mode_append'))):
            ttk.Radiobutton(ports, text=self._t(key), value=value, variable=self._mode_var,
                            command=self._changed).grid(row=row + j, column=0, columnspan=6, sticky='w', padx=5)

        sched = ttk.LabelFrame(frm, text=f" {self._t('stx_schedule')} ")
        sched.grid(row=1, column=0, sticky='nsew', padx=5, pady=2)
        frm.rowconfigure(1, weight=1)
        # the rules of the schedule as ⓘ beside the button, not as a paragraph: with the built-in themes and +10 %
        # fonts the tab scrolled by up to 32 px (Noto, ws; GUI-2 22.12.)
        top = ttk.Frame(sched)
        top.pack(fill='x', padx=5, pady=2)
        ttk.Button(top, text=self._t('stx_add_win'), command=self._add_window).pack(side='left')
        info_icon(top, self._t('stx_sched_hint')).pack(side='left', padx=8)
        self._build_afk(top)
        self._sched_frame = ttk.Frame(sched)
        self._sched_frame.pack(fill='x', padx=5, pady=2)
        self._state_label = ttk.Label(frm, text='')
        # small gaps: in UA with the built-in themes and +10 % fonts the tab scrolled by 6 px (GUI-2, 22.12.)
        self._state_label.grid(row=2, column=0, sticky='w', padx=5, pady=(2, 5))

    def _build_afk(self, parent):
        """ PRIO 184 (rest b2): 'AFK' variant ('-' = off) after n minutes without key or mouse in PoPT """
        afk = ttk.Frame(parent)
        afk.pack(side='left', padx=(12, 0))
        ttk.Label(afk, text=self._t('stx_afk')).pack(side='left')
        self._afk_var = tk.StringVar(self, value=self.form.get('afk_variant') or '-')
        self._afk_box = ttk.Combobox(afk, textvariable=self._afk_var, state='readonly', width=10,
                                     values=('-', *M.names(self.form)))
        self._afk_box.pack(side='left', padx=(3, 3))
        self._afk_box.bind('<<ComboboxSelected>>', lambda e: self._changed())
        self._afk_min_var = tk.StringVar(self, value=str(self.form.get('afk_min', '')))
        spin = ttk.Spinbox(afk, textvariable=self._afk_min_var, from_=M.AFK_MIN_RANGE[0], to=M.AFK_MIN_RANGE[1],
                           increment=5, width=4, command=self._changed)
        spin.pack(side='left')
        spin.bind('<KeyRelease>', lambda e: self._changed())
        ttk.Label(afk, text=self._t('stx_afk_min')).pack(side='left', padx=(2, 0))
        info_icon(afk, self._t('stx_afk_tip')).pack(side='left', padx=(6, 0))

    def _refresh_afk_values(self):
        if not hasattr(self, '_afk_box'):
            return
        self._afk_box.configure(values=('-', *M.names(self.form)))
        self._afk_var.set(self.form.get('afk_variant') or '-')

    def _refresh_port_values(self):
        values = self._port_display()
        for port_id, box in self._port_boxes.items():
            box.configure(values=values)
            self._port_vars[port_id].set(self._to_display(self.form['ports'].get(port_id, '')))

    def _rebuild_schedule(self):
        for child in self._sched_frame.winfo_children():
            child.destroy()
        self._sched_rows = []
        days = self._t('stx_weekdays').split()
        if len(days) != 7:
            days = ['1', '2', '3', '4', '5', '6', '7']
        head = (self._t('stx_variant'), self._t('stx_from'), self._t('stx_to'))
        for col, text in enumerate(head):
            ttk.Label(self._sched_frame, text=text).grid(row=0, column=col, sticky='w', padx=2)
        for d, text in enumerate(days):
            ttk.Label(self._sched_frame, text=text).grid(row=0, column=3 + d, padx=1)
        for i, entry in enumerate(self.form['schedule'], start=1):
            row = {'variant': tk.StringVar(self, value=entry['variant']),
                   'from': tk.StringVar(self, value=entry['from']), 'to': tk.StringVar(self, value=entry['to']),
                   'days': [tk.BooleanVar(self, value=d in entry['days']) for d in range(7)]}
            box = ttk.Combobox(self._sched_frame, textvariable=row['variant'], state='readonly', width=14,
                               values=M.names(self.form))
            box.grid(row=i, column=0, padx=2, pady=1)
            box.bind('<<ComboboxSelected>>', lambda e: self._changed())
            for col, key in ((1, 'from'), (2, 'to')):
                ent = ttk.Entry(self._sched_frame, textvariable=row[key], width=6)
                ent.grid(row=i, column=col, padx=2)
                ent.bind('<KeyRelease>', lambda e: self._changed())
            for d in range(7):
                ttk.Checkbutton(self._sched_frame, variable=row['days'][d],
                                command=self._changed).grid(row=i, column=3 + d)
            ttk.Button(self._sched_frame, text=self._t('stx_remove'),
                       command=lambda n=i - 1: self._remove_window(n)).grid(row=i, column=10, padx=4)
            self._sched_rows.append(row)

    def _sync_ports_schedule(self):
        for port_id, var in self._port_vars.items():
            value = self._from_display(var.get())
            if value or port_id in self.form['ports']:
                self.form['ports'][port_id] = value
        self.form['port_mode'] = self._mode_var.get()
        self.form['schedule'] = [{'variant': r['variant'].get(), 'from': r['from'].get().strip(),
                                  'to': r['to'].get().strip(),
                                  'days': [d for d, v in enumerate(r['days']) if v.get()]}
                                 for r in self._sched_rows]
        if hasattr(self, '_afk_var'):
            afk = self._afk_var.get()
            self.form['afk_variant'] = '' if afk == '-' else afk
            self.form['afk_min'] = self._afk_min_var.get().strip()

    def _add_window(self):
        self._sync_ports_schedule()
        err = M.add_window(self.form)
        if err:
            show_state(self._state_label, 'down', self._t(err))
            return err
        self._rebuild_schedule()
        self._check()
        return ''

    def _remove_window(self, index: int):
        self._sync_ports_schedule()
        if 0 <= index < len(self.form['schedule']):
            del self.form['schedule'][index]
        self._rebuild_schedule()
        self._check()

    def _changed(self):
        self._sync_ports_schedule()
        self._check()

    def _check(self) -> list:
        errors = M.validate(self.form)
        if errors:
            show_state(self._state_label, 'down', '  '.join(self._t(k).format(*a) for _f, k, a in errors))
        else:
            show_state(self._state_label, 'up', self._t('stx_ok'))
        return errors

    # ------------------------------------------------------------------ preview
    def _build_preview(self):
        frm = self._tab_preview
        frm.columnconfigure(1, weight=1)
        frm.rowconfigure(6, weight=1)
        ttk.Label(frm, text=self._t('stx_prev_port')).grid(row=0, column=0, sticky='w', padx=5, pady=2)
        self._prev_port = tk.StringVar(self)
        self._prev_port_box = ttk.Combobox(frm, textvariable=self._prev_port, state='readonly', width=24,
                                           values=[f'{p}  {n}'.rstrip() for p, n in sorted(self._ports)])
        self._prev_port_box.grid(row=0, column=1, sticky='w', padx=5)
        if self._ports:
            self._prev_port_box.current(0)
        ttk.Label(frm, text=self._t('stx_prev_state')).grid(row=1, column=0, sticky='w', padx=5, pady=2)
        self._prev_state = tk.StringVar(self, value=f"– {self._t('stx_prev_auto')} –")
        self._prev_state_box = ttk.Combobox(frm, textvariable=self._prev_state, state='readonly', width=24)
        self._prev_state_box.grid(row=1, column=1, sticky='w', padx=5)
        ttk.Label(frm, text=self._t('stx_prev_time')).grid(row=2, column=0, sticky='w', padx=5, pady=2)
        self._prev_time = tk.StringVar(self)
        ttk.Entry(frm, textvariable=self._prev_time, width=8).grid(row=2, column=1, sticky='w', padx=5)
        ttk.Label(frm, text=self._t('stx_kind')).grid(row=3, column=0, sticky='w', padx=5, pady=2)
        self._prev_kind = tk.StringVar(self, value=self._kind_label('ctx'))
        ttk.Combobox(frm, textvariable=self._prev_kind, state='readonly', width=24,
                     values=[self._kind_label(k) for k in TEXT_KINDS]).grid(row=3, column=1, sticky='w', padx=5)
        btn = ttk.Frame(frm)
        btn.grid(row=4, column=0, columnspan=2, sticky='w', padx=5, pady=4)
        ttk.Button(btn, text=self._t('stx_prev_show'), command=self.show_preview).pack(side='left')
        ttk.Label(btn, text=self._t('stx_prev_hint')).pack(side='left', padx=8)
        self._prev_reason = ttk.Label(frm, text='')
        self._prev_reason.grid(row=5, column=0, columnspan=2, sticky='w', padx=5)
        # R83-2 D6: the text part of gui/text_preview (ANSI like the QSO window, example values of the variables)
        self._prev_view = TextView(frm, width=60, height=10, size=12)
        self._prev_text = self._prev_view.text
        self._prev_view.grid(row=6, column=0, columnspan=2, sticky='nsew', padx=5, pady=5)

    def _refresh_preview_values(self):
        auto = f"– {self._t('stx_prev_auto')} –"
        self._prev_state_box.configure(values=[auto] + M.names(self.form))
        if self._prev_state.get() not in [auto] + M.names(self.form):
            self._prev_state.set(auto)

    def show_preview(self):
        """ -> (text, reason) of the current preview choice; also shown in the tab """
        self._store_editor()
        self._sync_ports_schedule()
        port_id = None
        if self._prev_port.get():
            port_id = int(self._prev_port.get().split()[0])
        now = datetime.now()
        time_text = self._prev_time.get().strip()
        if time_text:
            try:
                hour, minute = (int(x) for x in time_text.split(':'))
                now = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
            except (ValueError, TypeError):
                show_state(self._prev_reason, 'down', self._t('stx_err_time'))
                return None, None
        labels = [self._kind_label(k) for k in TEXT_KINDS]
        kind = TEXT_KINDS[labels.index(self._prev_kind.get())] if self._prev_kind.get() in labels else 'ctx'
        state = self._prev_state.get() if self._prev_state.get() in M.names(self.form) else ''
        text, reason = M.preview(self.form, self._call, kind, port_id, now, state, self._normal_texts(),
                                 self._normal_ansi())
        word, _sep, variant = reason.partition(':')
        sentence = self._t(f'stx_reason_{word}').format(variant)
        show_state(self._prev_reason, 'off' if word == 'off' else 'up', sentence)
        if text:
            # ESC only with the text's switch 'ANSI' on (or in the stored bytes): shown in colour as it goes out
            ansi = '\x1b' in text
            self._prev_view.show(self._example_vars(False)(text), ansi=ansi)
        else:
            self._prev_view.show(self._t('stx_prev_empty'))
        return text, reason

    def open_preview(self):
        """ R83-2 D6: the preview window of the shown variant text (its switch 'ANSI', the example values) """
        self._store_editor()
        if self._cur_variant is None:
            return None
        variant = next((v for v in self.form['variants'] if v['name'] == self._cur_variant), None)
        if variant is None:
            return None
        ansi = self._cur_kind in variant.get('ansi', ())
        title = f"{self._t('tpv_title')}: {self._call} - {self._cur_variant} - {self._kind_label(self._cur_kind)}"
        return open_text_preview(self, variant['texts'].get(self._cur_kind, ''), ansi=ansi,
                                 variables=self._example_vars(ansi), title=title, tr=self._t)

    # ------------------------------------------------------------------ station window
    def ansi_keys(self, normal=()) -> list:
        """ R83-2 D4: the text keys with the switch 'ANSI' on - normal (the normal tabs' kinds) and the variants """
        self._store_editor()
        return M.ansi_keys(self.form, normal)

    def errors(self) -> list:
        self._store_editor()
        self._sync_ports_schedule()
        return self._check()

    def apply(self, call: str, save_file, delete_file):
        """ On save of the station: write and delete the variant files, return the configuration
            ({} = none). save_file(name, text), delete_file(name). Nothing when there are errors (None). """
        self._store_editor()
        self._sync_ports_schedule()
        cfg, writes, deletes, errors = M.collect(self.form, call)
        if errors:
            return None
        for name in deletes:
            delete_file(name)
        for name, text in writes.items():
            save_file(name, text)
        self._call = call
        self.form['orig'] = M.names(self.form)
        return cfg
