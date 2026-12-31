"""
KOORDINATION>GUI-281 (R80, BBS T4, doc/protokolle/bbs_netx.md 3.11.2): the dialog "WP query at a forward partner",
opened by 'WP query ...' in the forward queue window (PRIO 120 cut 3: also Coordination > WP of the BBS window,
WpAskEmbed - the same panel). A configured partner, calls / patterns (empty = all), the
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
SWITCH_QUERY = 'bbs.netx_state'     # R83 F5: box 'wp_ask' (as the core applies it), the partners' 'wp' (P120 f)
REFRESH_MS = 5000           # the counters again while the dialog is open
WRAP = 440


class WpAskPanel:
    """ PRIO 120 cut 3: the fields, the state and the commands of the WP query, built into a frame the host gives -
        the dialog below and the BBS window (Coordination > WP). The host is a Tk widget. """
    _OWN_REFRESH = True             # the dialog asks again by itself; the BBS window asks for the tab in front
    _WRAP = WRAP                    # the text width of the notes (the BBS window: narrower, WpAskEmbed)

    def _init_panel(self, root_win, partners=None, lang=None, on_netx=None):
        self._lang = POPT_CFG.get_guiCFG_language() if lang is None else lang
        self._root_win = root_win
        self._partners = partners if callable(partners) else (lambda: [])
        self.state_of = {}          # the last answer of bbs.wp_ask_state
        self.switch_on = None       # F5: box key wp_ask from bbs.netx_state; None = not known yet (buttons locked)
        self._on_netx = on_netx if callable(on_netx) else None
        self._after = None
        self._ticket = 0
        self._sw_ticket = 0
        self._closed = False

    def _t(self, key: str) -> str:
        return get_strTab(key, self._lang)

    def _build(self, page, close_btn: bool = True):
        page.columnconfigure(1, weight=1)
        ttk.Label(page, text=self._t('bbs_wpa_note'), wraplength=self._WRAP, justify='left').grid(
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
        self.state_label = ttk.Label(page, text='', wraplength=self._WRAP, justify='left')
        self.state_label.grid(row=3, column=0, columnspan=2, sticky='w', pady=(8, 0))
        self.result_label = ttk.Label(page, text='', wraplength=self._WRAP, justify='left', foreground='#b00000')
        self.result_label.grid(row=4, column=0, columnspan=2, sticky='w', pady=(4, 0))
        self.off_label = ttk.Label(page, text='', wraplength=self._WRAP, justify='left')
        self.off_label.grid(row=5, column=0, columnspan=2, sticky='w', pady=(4, 0))
        bar = ttk.Frame(page)
        bar.grid(row=6, column=0, columnspan=2, sticky='we', pady=(10, 0))
        self.buttons = {}
        for key, name in (('bbs_wpa_start', 'start'), ('bbs_wpa_cancel', 'cancel'), ('bbs_wpa_restart', 'restart')):
            btn = ttk.Button(bar, text=self._t(key), command=lambda n=name: self.send(n))
            btn.pack(side=tk.LEFT, padx=(0, 6))
            self.buttons[name] = btn
        if close_btn:
            ttk.Button(bar, text=self._t('bbs_wpa_close'), command=self.close).pack(side=tk.RIGHT)
        partners = self._partners()
        if partners:
            self.partner_var.set(partners[0])
        self.set_switch(None)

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
        self._ticket = -1               # before the ask: an answer may come at once (came() sets 0)
        ticket = ask_soon(self._root_win, STATE_QUERY, came)
        self._ticket = ticket if ticket > 0 and self._ticket == -1 else 0
        self.ask_switch()

    def ask_switch(self):
        """ F5: the box key wp_ask (and, for the host, the whole bbs.netx_state) """
        if self._closed or self._sw_ticket:
            return

        def came(ok, _error, value=None):
            self._sw_ticket = 0
            if self._closed:
                return
            if ok and isinstance(value, dict):
                self.set_switch((value.get('box') or {}).get('wp_ask') is True)
                if self._on_netx is not None:
                    self._on_netx(value)
        self._sw_ticket = -1
        ticket = ask_soon(self._root_win, SWITCH_QUERY, came)
        self._sw_ticket = ticket if ticket > 0 and self._sw_ticket == -1 else 0

    def set_switch(self, on):
        """ on False (or not known yet): Start and Restart grey with the hint; End the run stays (it only stops) """
        self.switch_on = on
        state = ['!disabled'] if on is True else ['disabled']
        try:
            for name in ('start', 'restart'):
                self.buttons[name].state(state)
            self.off_label.configure(text='' if on is not False else self._t('bw_wp_off'))
        except tk.TclError:
            pass    # closed meanwhile: nothing to show

    def _plan(self):
        if not self._OWN_REFRESH:
            return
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
        if what in ('start', 'restart') and self.switch_on is not True:
            self.say(self._t('bw_wp_off'))          # F5: the core refuses it as well (fail closed)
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

    def busy(self) -> bool:
        """ PRIO 176: the state query or the switch query is out """
        return self._ticket > 0 or self._sw_ticket > 0

    def _stop(self):
        self._closed = True
        if self._after is not None:
            try:
                self.after_cancel(self._after)
            except tk.TclError:
                pass    # closed meanwhile: nothing to show
            self._after = None
        for attr in ('_ticket', '_sw_ticket'):
            if getattr(self, attr) > 0:
                ui_access.core_query_cancel(self._root_win, getattr(self, attr))
            setattr(self, attr, 0)

    def close(self):
        self._stop()
        try:
            self.destroy()
        except tk.TclError:
            pass    # closed meanwhile: nothing to show


class WpAskDialog(WpAskPanel, tk.Toplevel):
    """ the dialog of the forward queue window ('WP query ...') """

    def __init__(self, parent, root_win, partners=None, lang=None):
        tk.Toplevel.__init__(self, parent)
        self._init_panel(root_win, partners, lang)
        self.title(self._t('bbs_wpa_title'))
        page = ttk.Frame(self, padding=(10, 8))
        page.pack(fill=tk.BOTH, expand=True)
        self._build(page)
        self.protocol('WM_DELETE_WINDOW', self.close)
        self.bind('<Escape>', lambda _e: self.close())
        try:
            self.transient(parent.winfo_toplevel())
        except tk.TclError:
            pass    # no parent window to follow (a test, a closed one)
        self.ask_state()


class WpAskEmbed(WpAskPanel, ttk.Frame):
    """ PRIO 120 cut 3: Coordination > WP of the BBS window - no close button; the window asks (ask_state) while
        the tab is in front """
    _OWN_REFRESH = False
    _WRAP = 400                 # Mac fit: the WP tab of the BBS window has the partner table right of it

    def __init__(self, master, root_win, partners=None, lang=None, on_netx=None):
        ttk.Frame.__init__(self, master, padding=(6, 4))
        self._init_panel(root_win, partners, lang, on_netx)
        self._build(self, close_btn=False)

    def close(self):
        self._stop()
