"""
NETX GUI (bbs_netx.md 3.9.4, 3.11.2, 3.2; KOORDINATION>BBS-195/201/262 a): window 'NETX exchange' of one forward
partner, opened by the button in the partner tab (no new tab, the main frame never scrolls). Two groups side by side:
- WP: WP out off / on / auto, interval daily / weekly (for on), the help says that name, QTH and zip of the own users
  go public (SECURITY>BBS-94 KANN 1); asking WP automatically after the first contact, the gap between two requests
  (1-168 h) and 'For all partners' (the ticked state to every configured partner).
- NETX: the switch and the kinds routes / links, interval daily / weekly / monthly (the kinds only while the switch is on).
  netx_udb since R83 A6 (bbs_netx.md 3.7).
The NETX switches share data of the station (a warning line: every change is audited, bbs_share_audit - no step-up,
user 29.12.); the WP group says that WP goes only when entries changed (FBB /U, KOORDINATION>BBS-264). A partner
whose SID names no NETX software has the NETX group shut with a note, one without a SID yet a note that it works once
the partner speaks NETX (bbs.netx_state, KOORDINATION>BBS-265 4).
Under the NETX group (KOORDINATION>GUI-308 1): the send state of bbs.netx_state (last whole run per kind, a change
update waiting) and 'Send now' (bbs.netx_send_now, admin, local only; a remote admin may, N172; audited by the BBS).
Send now takes the core's saved config: it is shut while the dialog's NETX switches differ from it or the settings
window holds unsaved input, and for a partner that is not sendable; the answer stands in a line, then the state is
asked again.
OK writes into the config of the settings window (saved with the window over bbs.cfg_apply); Cancel / Escape drops
the change - also the one of 'For all partners'. Model: netx_model (pure).
"""
import copy
import time
import tkinter as tk
from tkinter import ttk

from gui.bbs_gui.bbs_settings import netx_model as nm
from gui.bbs_gui.bbs_settings.bbs_link import when_done
from gui.guiMain.ask_again import AskAgain, after_again
from gui.gui_classes.guiCL_tooltip import Tooltip
from gui.gui_classes.text_colors import hint_fg
import fnc.date_fmt as date_fmt  # PRIO 184 (rest d): the date format of the GUI

WRAP = 400


def _when(ts: float) -> str:
    return date_fmt.strftime('%d.%m. %H:%M', time.localtime(ts))


class BBSNetxDialog(tk.Toplevel):
    def __init__(self, tab, call: str, tr):
        """ tab: BBSPartnerSettings (_pms_cfg, netx_closed); call: the partner; tr: text getter """
        tk.Toplevel.__init__(self, tab)
        self._tab = tab
        self._call = str(call or '')
        self._tr = tr
        self._all_undo = None           # the partners before 'For all partners' (Cancel puts them back)
        self.title(tr('bbs_netx_title').format(self._call))
        self.transient(tab.winfo_toplevel())
        self.protocol('WM_DELETE_WINDOW', self.close)
        form = nm.form_from_entry(self._entry())
        self._mode = tk.StringVar(self, value=form['wp_out'])
        self._interval = tk.StringVar(self, value=tr('bbs_netx_' + form['wp_out_interval']))
        self._ask = tk.BooleanVar(self, value=form['wp_ask_auto'])
        self._gap = tk.StringVar(self, value=str(form['wp_ask_gap_h']))
        self._netx = tk.BooleanVar(self, value=form['netx'])
        self._routes = tk.BooleanVar(self, value=form['netx_routes'])
        self._links = tk.BooleanVar(self, value=form['netx_links'])
        self._udb = tk.BooleanVar(self, value=form['netx_udb'])
        self._netx_iv = tk.StringVar(self, value=tr('bbs_netx_' + form['netx_interval']))
        self._note = tk.StringVar(self, value='')
        self._cap = None                # netx_model.capability: None until bbs.netx_state answered
        self._cap_pending = False       # the question is on its way (busy: the remote answer comes a round later)
        self._cap_text = tk.StringVar(self, value='')
        self._entry_state = None        # this partner in bbs.netx_state (None: no answer yet)
        self._sending = False           # bbs.netx_send_now on its way
        self._send_text = tk.StringVar(self, value='')
        self._send_hint = tk.StringVar(self, value='')
        self._build()
        self._mode_changed()
        self._netx_changed()
        self.bind('<Escape>', lambda _e: self.close())
        self._ask_capability()

    def _cfg(self) -> dict:
        return getattr(self._tab, '_pms_cfg', None) or {}

    def _entry(self) -> dict:
        partners = self._cfg().get('fwd_bbs_cfg') or {}
        entry = partners.get(self._call)
        return entry if isinstance(entry, dict) else {}

    # ------------------------------------------------------------------ build
    def _build(self):
        page = ttk.Frame(self, padding=8)
        page.pack(fill=tk.BOTH, expand=True)
        page.columnconfigure(0, weight=1)
        page.columnconfigure(1, weight=1)
        ttk.Label(page, text=self._tr('bbs_netx_hint'), wraplength=2 * WRAP, justify=tk.LEFT) \
            .grid(row=0, column=0, columnspan=2, sticky='w', pady=(0, 6))
        self._build_wp(page)
        self._build_netx(page)
        ttk.Label(page, textvariable=self._note, wraplength=2 * WRAP, justify=tk.LEFT) \
            .grid(row=2, column=0, columnspan=2, sticky='w', pady=(6, 0))
        btns = ttk.Frame(page)
        btns.grid(row=3, column=0, columnspan=2, sticky='e', pady=(8, 0))
        ttk.Button(btns, text=self._tr('OK'), command=self.ok).pack(side=tk.LEFT)
        ttk.Button(btns, text=self._tr('cancel'), command=self.close).pack(side=tk.LEFT, padx=(8, 0))

    def _build_wp(self, page):
        wp = ttk.LabelFrame(page, text=self._tr('bbs_netx_wp_group'), padding=6)
        wp.grid(row=1, column=0, sticky='nswe', padx=(0, 4))
        modes = ttk.Frame(wp)
        modes.grid(row=0, column=0, columnspan=2, sticky='w')
        self._radios = {}
        for i, mode in enumerate(nm.WP_MODES):
            rb = ttk.Radiobutton(modes, text=self._tr('bbs_netx_wp_' + mode), value=mode, variable=self._mode,
                                 command=self._mode_changed)
            rb.grid(row=0, column=i, sticky='w', padx=(0, 12))
            self._radios[mode] = rb
        ttk.Label(wp, text=self._tr('bbs_netx_interval') + ':').grid(row=1, column=0, sticky='w', pady=(6, 0))
        self._intervals = {self._tr('bbs_netx_' + v): v for v in nm.WP_INTERVALS}
        self._combo = ttk.Combobox(wp, textvariable=self._interval, values=list(self._intervals),
                                   state='readonly', width=12)
        self._combo.grid(row=1, column=1, sticky='w', padx=(6, 0), pady=(6, 0))
        ttk.Label(wp, text=self._tr('bbs_netx_wp_only_changed'), foreground=hint_fg(wp), wraplength=WRAP,
                  justify=tk.LEFT).grid(row=2, column=0, columnspan=2, sticky='w', pady=(2, 0))
        ttk.Label(wp, text=self._tr('bbs_netx_wp_help'), wraplength=WRAP, justify=tk.LEFT) \
            .grid(row=3, column=0, columnspan=2, sticky='w', pady=(6, 0))
        ask = ttk.Frame(wp)
        ask.grid(row=4, column=0, columnspan=2, sticky='w', pady=(8, 0))
        self._ask_box = ttk.Checkbutton(ask, text=self._tr('bbs_netx_ask_auto'), variable=self._ask)
        self._ask_box.grid(row=0, column=0, sticky='w')
        self._btn_all = ttk.Button(ask, text=self._tr('bbs_netx_ask_all'), command=self.ask_all)
        self._btn_all.grid(row=0, column=1, sticky='w', padx=(8, 0))
        gap = ttk.Frame(wp)
        gap.grid(row=5, column=0, columnspan=2, sticky='w', pady=(6, 0))
        self._gap_label = ttk.Label(gap, text=self._tr('bbs_netx_ask_gap') + ':')
        self._gap_label.grid(row=0, column=0, sticky='w')
        self._gap_box = ttk.Spinbox(gap, from_=nm.GAP_LOW, to=nm.GAP_HIGH, increment=1, width=5,
                                    textvariable=self._gap)
        self._gap_box.grid(row=0, column=1, sticky='w', padx=(6, 0))
        self._ask_off = ttk.Label(wp, text='', foreground=hint_fg(wp), wraplength=WRAP, justify=tk.LEFT)
        self._ask_off.grid(row=6, column=0, columnspan=2, sticky='w', pady=(2, 0))
        self._ask_off.grid_remove()             # R83 F5: only while the box key wp_ask is off

    def show_ask_switch(self, on):
        """ R83 F5 (bbs_netx.md 3.11.2): the box key wp_ask off - the automatic query and its gap grey with the
            hint (the stored values stay as they are); None (no answer): as they are """
        if on is None:
            return
        state = ['!disabled'] if on else ['disabled']
        for widget in (self._ask_box, self._btn_all, self._gap_box):
            widget.state(state)
        if on:
            self._ask_off.grid_remove()
        else:
            self._ask_off.configure(text=self._tr('bw_wp_off'))
            self._ask_off.grid()

    def _build_netx(self, page):
        nx = ttk.LabelFrame(page, text=self._tr('bbs_netx_grp_netx'), padding=6)
        nx.grid(row=1, column=1, sticky='nswe', padx=(4, 0))
        self._chk_netx = ttk.Checkbutton(nx, text=self._tr('bbs_netx_netx'), variable=self._netx,
                                         command=self._netx_changed)
        self._chk_netx.grid(row=0, column=0, columnspan=2, sticky='w')
        # R83 A6: routes and links side by side, the user data (udb, 3.7) below - the group keeps its height
        self._chk_routes = ttk.Checkbutton(nx, text=self._tr('bbs_netx_routes'), variable=self._routes)
        self._chk_routes.grid(row=1, column=0, sticky='w', padx=(16, 0), pady=(4, 0))
        self._chk_links = ttk.Checkbutton(nx, text=self._tr('bbs_netx_links'), variable=self._links)
        self._chk_links.grid(row=1, column=1, sticky='w', padx=(8, 0), pady=(4, 0))
        self._chk_udb = ttk.Checkbutton(nx, text=self._tr('bbs_netx_udb'), variable=self._udb)
        self._chk_udb.grid(row=2, column=0, columnspan=2, sticky='w', padx=(16, 0), pady=(2, 0))
        ttk.Label(nx, text=self._tr('bbs_netx_interval') + ':').grid(row=3, column=0, sticky='w', padx=(16, 0),
                                                                      pady=(6, 0))
        self._netx_ivs = {self._tr('bbs_netx_' + v): v for v in nm.NETX_INTERVALS}
        self._netx_combo = ttk.Combobox(nx, textvariable=self._netx_iv, values=list(self._netx_ivs),
                                        state='readonly', width=12)
        self._netx_combo.grid(row=3, column=1, sticky='w', padx=(6, 0), pady=(6, 0))
        ttk.Label(nx, text=self._tr('bbs_netx_netx_help'), wraplength=WRAP, justify=tk.LEFT) \
            .grid(row=4, column=0, columnspan=2, sticky='w', pady=(6, 0))
        ttk.Label(nx, text=self._tr('bbs_share_warn'), foreground=hint_fg(nx), wraplength=WRAP, justify=tk.LEFT) \
            .grid(row=5, column=0, columnspan=2, sticky='w', pady=(4, 0))
        ttk.Label(nx, textvariable=self._cap_text, wraplength=WRAP, justify=tk.LEFT) \
            .grid(row=6, column=0, columnspan=2, sticky='w', pady=(4, 0))
        ttk.Label(nx, textvariable=self._send_text, wraplength=WRAP, justify=tk.LEFT) \
            .grid(row=7, column=0, columnspan=2, sticky='w', pady=(6, 0))
        send = ttk.Frame(nx)
        send.grid(row=8, column=0, columnspan=2, sticky='we', pady=(4, 0))
        send.columnconfigure(1, weight=1)
        self._btn_send = ttk.Button(send, text=self._tr('bbs_netx_send_now'), command=self.send_now)
        self._btn_send.grid(row=0, column=0, sticky='nw')
        self._send_tip = Tooltip(self._btn_send, self._tr('bbs_netx_send_tip'))
        self._send_hint_lbl = ttk.Label(send, textvariable=self._send_hint, foreground=hint_fg(nx),
                                        wraplength=WRAP - 120, justify=tk.LEFT)
        self._send_hint_lbl.grid(row=0, column=1, sticky='w', padx=(8, 0))
        for var in (self._routes, self._links, self._udb, self._netx_iv):
            var.trace_add('write', lambda *_a: self._update_send())

    def _mode_changed(self):
        on = nm.interval_active(self.form_now())
        self._combo.configure(state='readonly' if on else 'disabled')

    def _netx_changed(self):
        shut = self._cap == nm.NOT_CAPABLE
        self._chk_netx.state(['disabled'] if shut else ['!disabled'])
        on = nm.netx_sub_active(self.form_now()) and not shut
        for widget in (self._chk_routes, self._chk_links, self._chk_udb):
            widget.state(['!disabled'] if on else ['disabled'])
        self._netx_combo.configure(state='readonly' if on else 'disabled')
        self._update_send()

    def _ask_capability(self):
        """ BBS-265 4: the partner's SID (bbs.netx_state) - without a link (tests, no core) nothing is shown """
        link = getattr(self._tab, '_link', None)
        if link is None or not hasattr(link, 'query_then'):
            return
        self._cap_pending = True
        when_done(self, link.query_then('bbs.netx_state'), self._capability_answer)

    def _capability_answer(self, res):
        """ NETMAP-LEER (R73): without an answer nothing is shown and the state is asked again later """
        ok = bool(res) and res[0] == 'ok'
        again = getattr(self, '_cap_again', None)
        if ok and again is not None:
            again.answered()
        self.show_capability(res[1] if ok else None)
        if not ok:
            if again is None:
                again = self._cap_again = AskAgain()
            after_again(self, again, self._ask_capability)

    def show_capability(self, state):
        """ the answer of bbs.netx_state: shut the group / show the note (the stored values stay as they are) """
        self._cap_pending = False
        try:
            if not self.winfo_exists():
                return
        except tk.TclError:
            return
        self._cap = nm.capability(state, self._call)
        self._cap_text.set(self._tr(nm.CAP_HINT[self._cap]) if self._cap in nm.CAP_HINT else '')
        self._entry_state = nm.partner_state(state, self._call)
        self._send_text.set('\n'.join(nm.send_lines(self._entry_state, self._tr, _when)))
        box = (state or {}).get('box') if isinstance(state, dict) else None
        self.show_ask_switch((box.get('wp_ask') is True) if isinstance(box, dict) and 'wp_ask' in box else None)
        self._netx_changed()

    def busy(self) -> bool:
        """ PRIO 176 (pattern of GUI-300 / PRP-136): True while the capability of the partner is asked or
            'Send now' is on its way """
        return bool(self._cap_pending or self._sending)

    # ------------------------------------------------------------------ send now (GUI-308 1)
    def _saved(self) -> bool:
        may = getattr(self._tab, 'reach_may_apply', None)      # the settings window holds no unsaved input
        return bool(may()) if callable(may) else True

    def send_blocked(self):
        """ the text key why 'Send now' is shut, None when it may go """
        if self._sending:
            return 'bbs_netx_send_wait'
        entry = self._entry_state
        same = nm.same_netx(entry.get('keys') if isinstance(entry, dict) else None, self.form_now())
        return nm.send_blocked(entry, same, self._saved())

    def _update_send(self):
        try:
            if not self.winfo_exists():
                return
        except tk.TclError:
            return
        why = self.send_blocked()
        self._btn_send.state(['disabled'] if why else ['!disabled'])
        if why or not self._send_hint.get().startswith(self._sent_mark):
            self._send_hint.set(self._tr(why) if why else '')

    _sent_mark = '\u2192 '         # the line of the last answer, kept until something blocks again

    def send_now(self) -> bool:
        """ bbs.netx_send_now(call): whole runs of the kinds on, at most one a UTC day per kind (the BBS audits) """
        link = getattr(self._tab, '_link', None)
        if self.send_blocked() or link is None or not hasattr(link, 'request'):
            return False
        self._sending = True
        self._update_send()
        when_done(self, link.request('bbs.netx_send_now', call=self._call), self._sent)
        return True

    def _sent(self, res):
        self._sending = False
        _side, text = nm.sent_text(res, self._tr)
        try:
            if not self.winfo_exists():
                return
        except tk.TclError:
            return
        self._send_hint.set(self._sent_mark + text)
        self._update_send()
        self._ask_capability()          # the new state: last sent

    # ------------------------------------------------------------------ form
    def _gap_value(self):
        text = self._gap.get().strip()
        return int(text) if text.isdigit() and len(text) <= 4 else None

    def form_now(self) -> dict:
        return {'wp_out': self._mode.get(),
                'wp_out_interval': self._intervals.get(self._interval.get(), nm.WP_INTERVALS[0]),
                'wp_ask_auto': bool(self._ask.get()), 'wp_ask_gap_h': self._gap_value(),
                'netx': bool(self._netx.get()), 'netx_routes': bool(self._routes.get()),
                'netx_links': bool(self._links.get()), 'netx_udb': bool(self._udb.get()),
                'netx_interval': self._netx_ivs.get(self._netx_iv.get(), nm.NETX_INTERVAL_FACTORY)}

    def ask_all(self):
        """ 'For all partners': the ticked state to every configured partner of the window config (OK keeps it,
            Cancel puts the partners back) """
        partners = self._cfg().get('fwd_bbs_cfg')
        if not isinstance(partners, dict):
            return []
        if self._all_undo is None:
            self._all_undo = {c: copy.deepcopy(e) for c, e in partners.items() if isinstance(e, dict)}
        done = nm.ask_all(self._cfg(), bool(self._ask.get()))
        self._note.set(self._tr('bbs_netx_ask_all_done').format(len(done)))
        return done

    def ok(self):
        form = self.form_now()
        errors = nm.check_form(form)
        if errors:
            _key, text_key, value = errors[0]
            self._note.set(f"{self._tr('bbs_netx_ask_gap')}: {self._tr(text_key)} ({value})")
            self._gap_box.focus_set()
            return False
        entry = self._entry()
        if entry:
            nm.apply_form(entry, form)      # the tab sees it: has_changes compares the partners with its base
        self._all_undo = None
        self.close()
        return True

    def close(self):
        if self._all_undo is not None:          # Cancel after 'For all partners': nothing of it stays
            partners = self._cfg().get('fwd_bbs_cfg') or {}
            for call, entry in self._all_undo.items():
                if isinstance(partners.get(call), dict):
                    partners[call].clear()          # in place: the tab holds the same dicts
                    partners[call].update(entry)
            self._all_undo = None
        closed = getattr(self._tab, 'netx_closed', None)
        if callable(closed):
            closed()
        self.destroy()
