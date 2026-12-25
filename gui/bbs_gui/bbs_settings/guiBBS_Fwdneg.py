"""
PRIO 58e FWDNEG, GUI part (gap audit R42 B1/A12-A18, BBS>GUI-43): 'Negotiate partner ...' window of the BBS
settings, partner tab. Kernel and rows: DEV-BBS (BBS.fwdneg_start, fwdneg_issue_code, get_fwdneg_drafts,
drop_fwdneg_draft; partner_model.fwdneg_rows / partner_from_draft; doc/protokolle/bbs_fwdneg.md). The window reaches
them only through the facade (KOORDINATION>BBS-116: bbs.fwdneg_* by bbs_link.BbsLink).

- Start: call, port (the chosen partner's, else a choice), AUTH (S&F password from the user DB) or CODE (one-time
  code from the other sysop). bbs.fwdneg_start runs in the core's worker, never in the Tk thread (it connects).
- One-time code for the other box: shown here only - never logged, never in a tooltip or the monitor.
- Drafts: 'Take ...' pre-fills the partner editor (nothing is saved; the draft is dropped only after the window
  was saved, BBSPartnerSettings.saved), 'Discard' drops it.
- One request at a time; the buttons are locked while it runs. The main frame never scrolls, only the list does.
"""
import tkinter as tk
from tkinter import ttk

from gui.bbs_gui.bbs_settings import partner_model as pm
from gui.bbs_gui.bbs_settings.bbs_link import BBS_OFF
from gui.bbs_gui.bbs_settings.guiBBS_Suggest import BTN_STYLE, BTN_WRAP, POLL_MS, info_text
from gui.gui_classes.guiCL_tooltip import attach_texts
from gui.settings.port_settings.common import show_state

KINDS = ('AUTH', 'CODE')
WRAP = 560


class BBSFwdnegDialog(tk.Toplevel):
    def __init__(self, tab, link, tr, port_choice: dict, port_text: str = ''):
        """ tab: BBSPartnerSettings (take_fwdneg, fwdneg_closed); link: bbs_link.BbsLink; tr: text getter;
            port_choice: shown text -> port id (the partner tab's); port_text: the chosen partner's port """
        tk.Toplevel.__init__(self, tab)
        self._tab = tab
        self._link = link
        self._off = False               # the BBS is not running (answer of the first request)
        self._tr = tr
        self._ports = dict(port_choice or {})
        self._drafts = {}               # iid (call) -> raw draft
        self._rows = {}                 # iid -> row of fwdneg_rows
        self._worker = None
        self._on_done = None
        self._after_id = None
        self.title(tr('bbs_fwdneg_btn').rstrip(' .…'))
        self.transient(tab.winfo_toplevel())
        self.protocol('WM_DELETE_WINDOW', self.close)
        self._build(port_text)
        self.bind('<Escape>', lambda _e: self.close())
        self._load()

    # ------------------------------------------------------------------ build
    def _build(self, port_text: str):
        ttk.Style(self).configure(BTN_STYLE, wraplength=BTN_WRAP, justify=tk.CENTER)
        page = ttk.Frame(self, padding=8)
        page.pack(fill=tk.BOTH, expand=True)
        page.columnconfigure(0, weight=1)
        page.rowconfigure(2, weight=1)
        hint = ttk.Label(page, text=self._tr('bbs_fwdneg_tip'), wraplength=WRAP, justify=tk.LEFT)
        hint.grid(row=0, column=0, sticky='w', pady=(0, 6))

        start = ttk.Frame(page)
        start.grid(row=1, column=0, sticky='we')
        ttk.Label(start, text=self._tr('bbs_p_col_call') + ':').grid(row=0, column=0, sticky='w')
        self._call_var = tk.StringVar(self, value=str(getattr(self._tab, '_call', '') or ''))
        ttk.Entry(start, textvariable=self._call_var, width=12).grid(row=0, column=1, sticky='w', padx=(4, 12))
        ttk.Label(start, text=self._tr('bbs_p_col_port') + ':').grid(row=0, column=2, sticky='w')
        self._port_var = tk.StringVar(self, value=port_text if port_text in self._ports else '')
        ttk.Combobox(start, textvariable=self._port_var, values=list(self._ports), state='readonly', width=14) \
            .grid(row=0, column=3, sticky='w', padx=(4, 0))
        self._kind_var = tk.StringVar(self, value='AUTH')
        ttk.Radiobutton(start, text=self._tr('bbs_fwdneg_kind_auth'), value='AUTH', variable=self._kind_var,
                        command=self._kind_changed).grid(row=1, column=0, columnspan=4, sticky='w', pady=(4, 0))
        code_row = ttk.Frame(start)
        code_row.grid(row=2, column=0, columnspan=4, sticky='w')
        ttk.Radiobutton(code_row, text=self._tr('bbs_fwdneg_kind_code'), value='CODE', variable=self._kind_var,
                        command=self._kind_changed).pack(side=tk.LEFT)
        self._code_var = tk.StringVar(self)
        self._code_entry = ttk.Entry(code_row, textvariable=self._code_var, width=10, show='•')
        self._code_entry.pack(side=tk.LEFT, padx=(6, 0))
        btns = ttk.Frame(start)
        btns.grid(row=3, column=0, columnspan=4, sticky='w', pady=(6, 4))
        self._btn = {}
        self._btn['start'] = ttk.Button(btns, text=self._tr('bbs_fwdneg_btn'), style=BTN_STYLE, command=self._start)
        self._btn['start'].pack(side=tk.LEFT)
        self._btn['code'] = ttk.Button(btns, text=self._tr('bbs_fwdneg_code_btn'), style=BTN_STYLE,
                                       command=self._issue_code)
        self._btn['code'].pack(side=tk.LEFT, padx=(8, 0))

        drafts = ttk.LabelFrame(page, text=self._tr('bbs_fwdneg_drafts'), padding=4)
        drafts.grid(row=2, column=0, sticky='nsew', pady=(4, 0))
        drafts.columnconfigure(0, weight=1)
        drafts.rowconfigure(0, weight=1)
        tree = ttk.Treeview(drafts, columns=('call', 'info'), show='headings', selectmode='browse', height=5)
        tree.heading('call', text=self._tr('bbs_p_col_call'))
        tree.heading('info', text=self._tr('bbs_fwdneg_col_info'))
        tree.column('call', width=90, minwidth=60, stretch=False)
        tree.column('info', width=440, minwidth=120, stretch=True)
        bar = ttk.Scrollbar(drafts, orient=tk.VERTICAL, command=tree.yview)
        tree.configure(yscrollcommand=bar.set)
        tree.grid(row=0, column=0, sticky='nsew')
        bar.grid(row=0, column=1, sticky='ns')
        tree.bind('<<TreeviewSelect>>', lambda _e: self._update_buttons())
        self._tree = tree
        row = ttk.Frame(drafts)
        row.grid(row=1, column=0, columnspan=2, sticky='w', pady=(4, 0))
        for action in ('take', 'reject'):
            btn = ttk.Button(row, text=self._tr(f'bbs_fwdneg_{action}'), style=BTN_STYLE,
                             command=lambda a=action: self._draft_action(a))
            btn.pack(side=tk.LEFT, padx=(0, 6))
            self._btn[action] = btn

        # code and results: selectable, so the sysop can copy the code; never logged
        self._msg = ttk.Label(page, text='', wraplength=WRAP, justify=tk.LEFT)
        self._msg.grid(row=3, column=0, sticky='w', pady=(6, 0))
        self._code_out = tk.Text(page, height=2, width=60, wrap='word', relief='flat', takefocus=0)
        self._code_out.grid(row=4, column=0, sticky='we')
        self._code_out.grid_remove()
        ttk.Button(page, text=self._tr('close'), style=BTN_STYLE, command=self.close) \
            .grid(row=5, column=0, sticky='e', pady=(8, 0))
        self._tips = [attach_texts(self._btn['start'], self._tr('bbs_fwdneg_tip'))]
        page.bind('<Configure>', lambda e: [lbl.configure(wraplength=max(200, e.width - 24))
                                            for lbl in (hint, self._msg)])
        self._kind_changed()
        self._update_buttons()

    # ------------------------------------------------------------------ state
    def _kind_changed(self):
        self._code_entry.state(['!disabled'] if self._kind_var.get() == 'CODE' else ['disabled'])

    def _lock(self, on: bool):
        for btn in self._btn.values():
            btn.state(['disabled'] if on else ['!disabled'])
        if not on:
            self._update_buttons()

    def _update_buttons(self):
        if self._worker is not None or self._off:
            return
        chosen = bool(self._tree.selection())
        for action in ('take', 'reject'):
            self._btn[action].state(['!disabled'] if chosen else ['disabled'])

    # ------------------------------------------------------------------ worker (as the suggestion list)
    def _run(self, name: str, args: dict, on_done) -> bool:
        if self._worker is not None or self._off:
            return False
        self._worker, self._on_done = self._link.request(name, **args), on_done
        self._lock(True)
        self._poll()                    # an answer that is there already (the BBS is off) shows at once
        return True

    def _poll(self):
        self._after_id = None
        res = self._worker.poll() if self._worker is not None else ('err', '')
        if res is None:
            self._after_id = self.after(POLL_MS, self._poll)
            return
        on_done, self._worker, self._on_done = self._on_done, None, None
        self._lock(False)
        if res[0] == 'err' and res[1] == BBS_OFF:
            self._off = True
            show_state(self._msg, 'off', self._tr('bbs_fwdneg_no_bbs'))
            self._lock(True)
            return
        if res[0] == 'err':
            show_state(self._msg, 'down', self._tr('bbs_fwdneg_not_started').format(res[1]))
            return
        if on_done is not None:
            on_done(res[1])

    # ------------------------------------------------------------------ drafts
    def _load(self):
        self._run('bbs.fwdneg_drafts', {}, lambda drafts: self._loaded(list(drafts or ())))

    def _loaded(self, drafts):
        self._drafts = {}
        self._rows = {}
        self._tree.delete(*self._tree.get_children())
        raw = {str(d.get('call') or '').strip().upper(): d for d in drafts if isinstance(d, dict)}
        for row in pm.fwdneg_rows(drafts):
            iid = row['call']
            if iid in self._rows:
                continue
            self._rows[iid] = row
            self._drafts[iid] = raw.get(iid, {})
            self._tree.insert('', tk.END, iid=iid, values=(row['call'], info_text(row, self._tr)))
        self._update_buttons()

    def _draft_action(self, action: str):
        sel = self._tree.selection()
        if not sel or self._off:
            return
        call = sel[0]
        if action == 'take':
            if self._tab.take_fwdneg(dict(self._drafts.get(call) or {})):
                self.close()
            return
        self._run('bbs.fwdneg_drop', {'call': call}, lambda _ok: self._load())

    # ------------------------------------------------------------------ start / code
    def _start(self):
        call = self._call_var.get().strip().upper()
        kind = self._kind_var.get() if self._kind_var.get() in KINDS else 'AUTH'
        code = self._code_var.get().strip() if kind == 'CODE' else ''
        try:
            port_id = int(self._ports.get(self._port_var.get(), -1))
        except (TypeError, ValueError):
            port_id = -1

        def done(res):
            ok, text = (tuple(res) + ('', ''))[:2] if isinstance(res, (tuple, list)) else (False, str(res))
            if ok:
                show_state(self._msg, 'up', self._tr('bbs_fwdneg_started').format(call))
            else:
                show_state(self._msg, 'down', self._tr('bbs_fwdneg_not_started').format(text or '-'))
        self._code_var.set('')          # a one-time code is used once
        self._run('bbs.fwdneg_start', {'call': call, 'kind': kind, 'code': code, 'port_id': port_id}, done)

    def _issue_code(self):
        call = self._call_var.get().strip().upper()

        def done(code):
            if not code:
                show_state(self._msg, 'down', self._tr('bbs_fwdneg_not_started').format('-'))
                return
            self._msg.configure(text='')
            out = self._code_out
            out.configure(state='normal')
            out.delete('1.0', tk.END)
            out.insert('1.0', self._tr('bbs_fwdneg_code_text').format(call, code))
            out.configure(state='disabled')
            out.grid()
        self._run('bbs.fwdneg_code', {'call': call}, lambda code: done(str(code or '')))

    # ------------------------------------------------------------------ close
    def close(self):
        if self._after_id is not None:
            try:
                self.after_cancel(self._after_id)
            except tk.TclError:
                pass                    # already gone
            self._after_id = None
        closed = getattr(self._tab, 'fwdneg_closed', None)
        if callable(closed):
            closed()
        try:
            self.destroy()
        except tk.TclError:
            pass                        # already destroyed with the settings window
