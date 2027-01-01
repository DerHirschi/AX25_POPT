"""
Tab System: folgenreiche Aktionen auf der Gegenstation.
Jede Aktion steht mit ihrer Folge in Worten da und wird durch Eintippen des Rufzeichens bestätigt.
"Befehl ausführen" nur, wenn die Gegenstation es freigegeben hat (S1, standardmäßig aus).
"""
import tkinter as tk
from tkinter import ttk

from .common import TabBase, confirm_by_call
from .theme import style_text, tr
from gui.gui_classes.guiCL_wrap import set_wrap


ACTIONS = (
    # sub_op,           Titel-Key,             Folge-Key
    ('DISCONNECT_ALL', 'prpa_sys_disco',     'prpa_sys_disco_txt'),
    ('RESTART_POPT',   'prpa_sys_restart',   'prpa_sys_restart_txt'),
    ('REBOOT',         'prpa_sys_reboot',    'prpa_sys_reboot_txt'),
    ('SHUTDOWN',       'prpa_sys_shutdown',  'prpa_sys_shutdown_txt'),
)


class SystemTab(TabBase):
    def __init__(self, master, win):
        super().__init__(master, win)
        self.columnconfigure(0, weight=1, uniform='sys')
        self.columnconfigure(1, weight=1, uniform='sys')
        self.rowconfigure(0, weight=1)

        # == Links: folgenreiche Aktionen
        acts = ttk.Frame(self)
        acts.grid(row=0, column=0, sticky='nsew', padx=(0, 20))
        acts.columnconfigure(1, weight=1)
        ttk.Label(acts, text=tr('prpa_sys_title'), style='PRPTitle.TLabel').grid(row=0, column=0, columnspan=2,
                                                                                 sticky='w')
        ttk.Label(acts, text=tr('prpa_sys_intro'), style='PRPQuiet.TLabel', wraplength=360,
                  justify='left').grid(row=1, column=0, columnspan=2, sticky='w', pady=(2, 6))
        self._buttons = []
        self._descs = []
        for i, (sub_op, title_k, txt_k) in enumerate(ACTIONS):
            btn = ttk.Button(acts, text=tr(title_k), style='PRPDanger.TButton',
                             command=lambda s=sub_op, t=title_k, c=txt_k: self._run_action(s, t, c))
            btn.grid(row=2 + i, column=0, sticky='new', pady=5)
            desc = ttk.Label(acts, text=tr(txt_k), style='PRPQuiet.TLabel', wraplength=200, justify='left')
            desc.grid(row=2 + i, column=1, sticky='nw', padx=(10, 0), pady=5)
            self._buttons.append(btn)
            self._descs.append(desc)
        acts.bind('<Configure>', self._rewrap)

        # == Rechts: Befehl ausführen
        cmd = ttk.Frame(self)
        cmd.grid(row=0, column=1, sticky='nsew')
        cmd.columnconfigure(0, weight=1)
        cmd.rowconfigure(3, weight=1)
        ttk.Label(cmd, text=tr('prpa_cmd_title'), style='PRPTitle.TLabel').grid(row=0, column=0, sticky='w')
        self._cmd_state = ttk.Label(cmd, style='PRPQuiet.TLabel', wraplength=360, justify='left')
        self._cmd_state.grid(row=1, column=0, sticky='w', pady=(2, 8))
        entry_f = ttk.Frame(cmd)
        entry_f.grid(row=2, column=0, sticky='ew')
        entry_f.columnconfigure(0, weight=1)
        self._cmd_var = tk.StringVar(self)
        self._cmd_entry = ttk.Entry(entry_f, textvariable=self._cmd_var, font=self.fonts.mono)
        self._cmd_entry.grid(row=0, column=0, sticky='ew')
        self._cmd_entry.bind('<Return>', lambda e: self._run_cmd())
        self._cmd_btn = ttk.Button(entry_f, text=tr('prpa_cmd_run'), command=self._run_cmd)
        self._cmd_btn.grid(row=0, column=1, padx=(8, 0))
        self._out = tk.Text(cmd, height=4, width=30, wrap='none', font=self.fonts.mono, relief='flat',
                            borderwidth=0, state='disabled', padx=6, pady=4)
        self._out.grid(row=3, column=0, sticky='nsew', pady=(8, 0))

    def _rewrap(self, event):
        btn_w = max((b.winfo_width() for b in self._buttons), default=150)
        wrap = max(120, event.width - btn_w - 16)
        for d in self._descs:
            set_wrap(d, wrap, event.width)      # GUI-2-200: never swings

    def on_station(self):
        style_text(self._out)
        self._set_out('')
        self._update_cmd_state()

    def tick(self, now):
        self._update_cmd_state()

    def _update_cmd_state(self):
        ok = self.client.run_cmd_ok if self.client is not None else None
        if ok is False:
            self._cmd_state.configure(text=tr('prpa_cmd_disabled'), style='PRPDanger.TLabel')
        else:
            self._cmd_state.configure(text=tr('prpa_cmd_hint'), style='PRPQuiet.TLabel')

    # ------------------------------------------------------------------
    def _run_action(self, sub_op, title_k, txt_k):
        if self.prp is None:
            return
        if not confirm_by_call(self, self.fonts, self.call, tr(title_k), tr(txt_k)):
            return
        self.request(sub_op, {}, label=f'{tr(title_k)} {self.call}', on_done=self._on_action)

    def _on_action(self, job):
        if job.ok:
            self.win.set_status(tr('prpa_sys_done').format(job.label), 'ready')
        else:
            self.win.report_error(job)

    def _run_cmd(self):
        cmd = self._cmd_var.get().strip()
        if not cmd or self.prp is None:
            return
        if not confirm_by_call(self, self.fonts, self.call, tr('prpa_cmd_run'),
                               tr('prpa_cmd_confirm').format(cmd)):
            return
        self._set_out(f'$ {cmd}\n')
        self.request('RUN_COMMAND', {'cmd': cmd}, label=f"{tr('prpa_cmd_run')}: {cmd[:24]}",
                     on_done=self._on_cmd)

    def _on_cmd(self, job):
        res = job.result or {}
        if job.ok:
            text = res.get('output', '')
            if res.get('truncated'):
                text += '\n' + tr('prpa_cmd_truncated')
            text += '\n' + tr('prpa_cmd_rc').format(res.get('rc', '?'))
            self._append_out(text)
        else:
            self._append_out(tr('prpa_error_reason').format(job.error or res.get('reason', '')))
            self.win.report_error(job)

    def _set_out(self, text):
        self._out.configure(state='normal')
        self._out.delete('1.0', tk.END)
        self._out.insert(tk.END, text)
        self._out.configure(state='disabled')

    def _append_out(self, text):
        self._out.configure(state='normal')
        self._out.insert(tk.END, text + '\n')
        self._out.see(tk.END)
        self._out.configure(state='disabled')
