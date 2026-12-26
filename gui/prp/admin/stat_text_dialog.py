"""
B3 (R43, SECURITY>PRP-42): the five station texts of an own station of the other side - load, edit, send.
The texts are files over there, not part of stat_cfgs: one GET/SET_CONFIG per text
(stat_cfgs.<CALL>.<field>). The same checks as the server before sending (length, control characters); the
other side checks again and stays the authority. The confirmation shows only length and first line.
"""
import tkinter as tk
from tkinter import ttk, messagebox

from prp.prp_admin.prp_admin_modules.stat_text_const import (STAT_TEXT_MAX_CHARS, STAT_TEXT_SUFFIX,
                                                                 clean_stat_text)
from .common import dialog_keys
from .theme import tr

FIELD_KEYS = {
    'stat_parm_ctext':  'prpa_st_f_ctext',
    'stat_parm_btext':  'prpa_st_f_btext',
    'stat_parm_itext':  'prpa_st_f_itext',
    'stat_parm_litext': 'prpa_st_f_litext',
    'stat_parm_atext':  'prpa_st_f_atext',
}


def text_key(call, field) -> str:
    return f'stat_cfgs.{call}.{field}'


class StatTextDialog(tk.Toplevel):
    def __init__(self, tab, call):
        super().__init__(tab)
        self.tab = tab
        self.call = call
        self.title(tr('prpa_st_title').format(call))
        self.transient(tab.winfo_toplevel())
        self._loaded = {}                   # field -> text as loaded (None = not loaded)
        self._field = tk.StringVar(self)
        names = [tr(FIELD_KEYS[f]) for f in STAT_TEXT_SUFFIX]
        self._by_name = dict(zip(names, STAT_TEXT_SUFFIX))
        frame = ttk.Frame(self, padding=12)
        frame.grid(row=0, column=0, sticky='nsew')
        self.columnconfigure(0, weight=1)
        self.rowconfigure(0, weight=1)
        top = ttk.Frame(frame)
        top.grid(row=0, column=0, sticky='ew')
        self._box = ttk.Combobox(top, textvariable=self._field, values=names, state='readonly', width=24)
        self._box.grid(row=0, column=0, sticky='w')
        self._box.bind('<<ComboboxSelected>>', lambda _e: self._load())
        self._load_btn = ttk.Button(top, text=tr('prpa_load'), command=self._load)
        self._load_btn.grid(row=0, column=1, padx=(8, 0))
        self.text = tk.Text(frame, width=72, height=12, wrap='word', undo=True)
        self.text.grid(row=1, column=0, sticky='nsew', pady=(8, 4))
        self.text.bind('<<Modified>>', self._on_modified)
        frame.columnconfigure(0, weight=1)
        frame.rowconfigure(1, weight=1)
        self._count = ttk.Label(frame, text='', style='PRPQuiet.TLabel')
        self._count.grid(row=2, column=0, sticky='e')
        # MUSS 2 (Security): say that variables are replaced like in local texts and can send sensor values
        ttk.Label(frame, text=tr('prpa_st_vars'), style='PRPQuiet.TLabel', wraplength=520, justify='left').grid(
            row=3, column=0, sticky='w', pady=(4, 8))
        foot = ttk.Frame(frame)
        foot.grid(row=4, column=0, sticky='e')
        self._send_btn = ttk.Button(foot, text=tr('prpa_st_send'), command=self.send, state='disabled')
        self._send_btn.grid(row=0, column=0)
        ttk.Button(foot, text=tr('prpa_st_close'), command=self.destroy).grid(row=0, column=1, padx=(8, 0))
        self._box.current(0)
        self._load()
        # R66: focus on the field choice; Enter = send (only when enabled, send asks again), in the text a new line
        dialog_keys(self, self._box, self._enter_send)

    def _enter_send(self):
        if str(self._send_btn.cget('state')) != 'disabled':
            self.send()

    # ------------------------------------------------------------------
    @property
    def field(self):
        return self._by_name.get(self._field.get(), 'stat_parm_ctext')

    def _set_text(self, text):
        self.text.delete('1.0', tk.END)
        self.text.insert('1.0', text)
        self.text.edit_modified(False)
        self._update()

    def get_text(self) -> str:
        return self.text.get('1.0', tk.END)[:-1]

    def _on_modified(self, _event=None):
        if self.text.edit_modified():
            self.text.edit_modified(False)
            self._update()

    def _update(self):
        text = self.get_text()
        _clean, reason = clean_stat_text(text)
        self._count.configure(text=tr('prpa_st_count').format(len(text), STAT_TEXT_MAX_CHARS),
                              style='PRPDanger.TLabel' if reason else 'PRPQuiet.TLabel')
        loaded = self._loaded.get(self.field)
        changed = loaded is not None and text != loaded
        self._send_btn.configure(state='normal' if changed and not reason else 'disabled')

    def _load(self):
        field = self.field
        self._loaded[field] = None
        self._set_text('')
        self.tab.request(self.tab._sub_get, {'op': 'get', 'key': text_key(self.call, field)},
                         label=tr('prpa_job_cfg_get').format(text_key(self.call, field)),
                         on_done=lambda job, f=field: self._on_loaded(job, f))

    def _on_loaded(self, job, field):
        try:
            if not self.winfo_exists():
                return
        except tk.TclError:
            return
        if not job.ok:
            self.tab.win.report_error(job)
            return
        value = job.result.get('value') if isinstance(job.result, dict) else None
        self._loaded[field] = value if isinstance(value, str) else ''
        if field == self.field:
            self._set_text(self._loaded[field])

    def confirm_text(self, text) -> str:
        first = text.replace('\r', '\n').split('\n', 1)[0][:80]
        return tr('prpa_st_ask').format(tr(FIELD_KEYS[self.field]), self.call, len(text), first)

    def send(self, ask=True):
        text = self.get_text()
        clean, reason = clean_stat_text(text)
        if reason:
            messagebox.showerror(tr('prpa_st_send'), tr('prpa_st_invalid').format(reason), parent=self)
            return None
        if ask and not messagebox.askokcancel(tr('prpa_st_send'), self.confirm_text(clean), parent=self):
            return None
        field = self.field
        return self.tab.request(self.tab._sub_set, {'op': 'set', 'key': text_key(self.call, field), 'value': clean},
                                label=tr('prpa_job_cfg_set').format(text_key(self.call, field)),
                                on_done=lambda job, f=field, t=clean: self._on_sent(job, f, t))

    def _on_sent(self, job, field, text):
        if not job.ok:
            self.tab.win.report_error(job)
            return
        self._loaded[field] = text
        self.tab.win.set_status(tr('prpa_st_sent'), 'ready')
        try:
            if self.winfo_exists() and field == self.field:
                self._update()
        except tk.TclError:  # dialog closed meanwhile: nothing to update
            pass
