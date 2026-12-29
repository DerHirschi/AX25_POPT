"""
KOORDINATION>GUI-281 (R80, BBS T4, doc/protokolle/bbs_netx.md 3.11.2): the dialog "WP query at a forward partner",
opened by 'WP query ...' in the forward queue window. A configured partner, calls / patterns (empty = all), the
buttons Start, End the run and Restart (bbs.wp_ask_start / cancel / restart, commands with a result), and the run's
counters of bbs.wp_ask_state (no calls: SECURITY>BBS-121). The limits are the core's (fixed); the dialog never waits
in the Tk thread: queries over ask_soon, commands over core_call_result.
"""
import tkinter as tk
from tkinter import ttk

from cfg.popt_config import POPT_CFG
from fnc.str_fnc import get_strTab
from gui.bbs_gui import bbs_t346_model as t346
from gui.bbs_gui.bbs_async_snap import ask_soon
from gui.guiMain import ui_access

STATE_QUERY = 'bbs.wp_ask_state'
REFRESH_MS = 5000           # the counters again while the dialog is open
WRAP = 440


class WpAskDialog(tk.Toplevel):
    def __init__(self, parent, root_win, partners=None, lang=None):
        tk.Toplevel.__init__(self, parent)
        self._lang = POPT_CFG.get_guiCFG_language() if lang is None else lang
        self._root_win = root_win
        self._partners = partners if callable(partners) else (lambda: [])
        self.title(self._t('bbs_wpa_title'))
        self.state_of = {}          # the last answer of bbs.wp_ask_state
        self._after = None
        self._ticket = 0
        self._closed = False
        self._build()
        self.protocol('WM_DELETE_WINDOW', self.close)
        self.bind('<Escape>', lambda _e: self.close())
        try:
            self.transient(parent.winfo_toplevel())
        except tk.TclError:
            pass    # no parent window to follow (a test, a closed one)
        self.ask_state()

    def _t(self, key: str) -> str:
        return get_strTab(key, self._lang)

    def _build(self):
        page = ttk.Frame(self, padding=(10, 8))
        page.pack(fill=tk.BOTH, expand=True)
        page.columnconfigure(1, weight=1)
        ttk.Label(page, text=self._t('bbs_wpa_note'), wraplength=WRAP, justify='left').grid(
            row=0, column=0, columnspan=2, sticky='w', pady=(0, 8))
        ttk.Label(page, text=self._t('bbs_wpa_partner')).grid(row=1, column=0, sticky='w')
        self.partner_var = tk.StringVar(self)
        self.partner_box = ttk.Combobox(page, textvariable=self.partner_var, width=12, values=self._partners())
        self.partner_box.grid(row=1, column=1, sticky='w', padx=(6, 0))
        self.partner_box.bind('<<ComboboxSelected>>', lambda _e: self.show_state())
        self.partner_var.trace_add('write', lambda *_a: self.show_state())
        ttk.Label(page, text=self._t('bbs_wpa_calls')).grid(row=2, column=0, sticky='w', pady=(6, 0))
        self.calls_var = tk.StringVar(self)
        ttk.Entry(page, textvariable=self.calls_var, width=34).grid(row=2, column=1, sticky='we', padx=(6, 0),
                                                                     pady=(6, 0))
        self.state_label = ttk.Label(page, text='', wraplength=WRAP, justify='left')
        self.state_label.grid(row=3, column=0, columnspan=2, sticky='w', pady=(8, 0))
        self.result_label = ttk.Label(page, text='', wraplength=WRAP, justify='left', foreground='#b00000')
        self.result_label.grid(row=4, column=0, columnspan=2, sticky='w', pady=(4, 0))
        bar = ttk.Frame(page)
        bar.grid(row=5, column=0, columnspan=2, sticky='we', pady=(10, 0))
        self.buttons = {}
        for key, name in (('bbs_wpa_start', 'start'), ('bbs_wpa_cancel', 'cancel'), ('bbs_wpa_restart', 'restart')):
            btn = ttk.Button(bar, text=self._t(key), command=lambda n=name: self.send(n))
            btn.pack(side=tk.LEFT, padx=(0, 6))
            self.buttons[name] = btn
        ttk.Button(bar, text=self._t('bbs_wpa_close'), command=self.close).pack(side=tk.RIGHT)
        partners = self._partners()
        if partners:
            self.partner_var.set(partners[0])

    # ------------------------------------------------------------------ state
    def ask_state(self):
        if self._closed:
            return
        self._after = None

        def came(ok, _error, value=None):
            self._ticket = 0
            if self._closed:
                return
            if ok and isinstance(value, dict):
                self.state_of = value
                known = set(self._partners()) | set(value)
                self.partner_box.configure(values=sorted(known))
            self.show_state()
            self._plan()
        ticket = ask_soon(self._root_win, STATE_QUERY, came)
        if ticket > 0:
            self._ticket = ticket

    def _plan(self):
        try:
            self._after = self.after(REFRESH_MS, self.ask_state)
        except tk.TclError:
            self._after = None

    def show_state(self):
        partner = self.partner_var.get().strip().upper()
        text = t346.state_line(self.state_of.get(partner), self._t) if partner else ''
        try:
            self.state_label.configure(text=text)
        except tk.TclError:
            pass    # closed meanwhile: nothing to show

    # ------------------------------------------------------------------ commands
    def send(self, what: str) -> bool:
        partner = self.partner_var.get().strip().upper()
        if not partner:
            return False
        args = {'partner': partner}
        if what == 'start':
            calls, bad = t346.parse_calls(self.calls_var.get())
            if bad:
                self.say(self._t('bbs_wpa_bad').format(' '.join(bad[:5])))
                return False
            args['calls'] = calls

        def done(ok, error, result=None):
            if self._closed:
                return
            if not ok:
                self.say(self._t('bbs_wpa_failed').format(error or '-'))
            elif result is False:
                self.say(self._t('bbs_wpa_busy').format(partner))
            else:
                self.say(self._t('bbs_wpa_done').format(partner), ok=True)
            self.ask_state()
        job, why = ui_access.core_call_result_try(self._root_win, f'bbs.wp_ask_{what}', done, **args)
        if not job:
            self.say(self._t('bbs_wpa_failed').format(why or '-'))
            return False
        return True

    def say(self, text: str, ok: bool = False):
        try:
            self.result_label.configure(text=text, foreground='' if ok else '#b00000')
        except tk.TclError:
            pass    # closed meanwhile: nothing to show

    def close(self):
        self._closed = True
        if self._after is not None:
            try:
                self.after_cancel(self._after)
            except tk.TclError:
                pass    # closed meanwhile: nothing to show
        if self._ticket > 0:
            ui_access.core_query_cancel(self._root_win, self._ticket)
        try:
            self.destroy()
        except tk.TclError:
            pass    # closed meanwhile: nothing to show
