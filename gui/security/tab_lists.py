"""
Security window: list tabs – IP bans, call block list (former guiBlockList), events.

Writes go through win.submit (runner thread): sec.ban/unban/block_call/unblock_call,
admin.reset_history/set_ban_note, sec.load_archive.
"""
import time
import tkinter as tk
from tkinter import messagebox, ttk

from gui.gui_classes.guiCL_ask import ask_string
from gui.routing.common import SortableTree, Tooltip
from gui.security import model
from gui.security import row_menus as rmenu
from gui.security.model import tr
from gui.security.widgets import DetailText, danger_frame, apply_tags
from gui.security.tab_allow import PortAllowPage
from gui.security.incoming_bar import IncomingModeBar
from core.call_pattern import is_broad, normalize_pattern
from core.security.calls import is_pattern, norm_call

DURATIONS = ('', '30m', '2h', '1d', '7d', '30d', 'P')
CALL_DURATIONS = ('', '1h', '1d', '7d', '30d')


RIGHT_MIN = 330         # px: detail column of the bans / calls tabs


def _split(master):
    """ List (left, grows) | detail and actions (right, at least RIGHT_MIN wide). """
    master.columnconfigure(0, weight=1)
    master.columnconfigure(1, minsize=RIGHT_MIN)
    master.rowconfigure(0, weight=1)
    left = ttk.Frame(master)
    left.grid(row=0, column=0, sticky='nsew')
    right = ttk.Frame(master, padding=(10, 0, 0, 0), width=RIGHT_MIN)
    right.grid(row=0, column=1, sticky='nsew')
    return left, right


def _tree(master, columns, height=14):
    tree = SortableTree(master, columns, height=height, translate=False)
    apply_tags(tree.tree, master)
    return tree


# ============================================================================== bans
class BansTab(ttk.Frame):
    def __init__(self, master, win):
        super().__init__(master, padding=8)
        self._win = win
        self.pending_select = ''
        self._bans = {}
        self._calls = []
        self._note_for = ''
        left, right = _split(self)
        self._count = ttk.Label(left, text='')
        self._count.pack(anchor='w', pady=(0, 4))
        self._tree = _tree(left, [
            ('target', tr('sec_col_target'), 150), ('until', tr('sec_col_until'), 150),
            ('count', tr('sec_col_count'), 40, tk.E), ('reason', tr('sec_col_reason'), 330),
            ('source', tr('sec_col_source'), 80),
        ])
        self._tree.pack(fill=tk.BOTH, expand=True)
        self._tree.row_menu([rmenu.events_of_ip(win, self._tree, 'target')])
        self._tree.tree.bind('<<TreeviewSelect>>', lambda _e: self._show_detail())
        self._empty = ttk.Label(left, text=tr('sec_no_bans'), wraplength=520, justify=tk.LEFT)
        # new ban (below the list: fits small screens)
        form = ttk.LabelFrame(left, text=tr('sec_new_ban'), padding=6)
        form.pack(side=tk.BOTTOM, fill=tk.X, pady=(8, 0), before=self._tree)
        self._target = tk.StringVar(self)
        self._duration = tk.StringVar(self, value='')
        self._reason = tk.StringVar(self)
        ttk.Label(form, text=tr('sec_lbl_target')).grid(row=0, column=0, sticky='w', padx=(0, 6))
        ttk.Entry(form, textvariable=self._target, font='TkFixedFont', width=20).grid(row=0, column=1, sticky='ew')
        ttk.Label(form, text=tr('sec_lbl_duration')).grid(row=0, column=2, sticky='w', padx=(12, 6))
        ttk.Combobox(form, textvariable=self._duration, values=DURATIONS, width=8).grid(row=0, column=3, sticky='w')
        ttk.Label(form, text=tr('sec_lbl_reason')).grid(row=1, column=0, sticky='w', padx=(0, 6), pady=(4, 0))
        ttk.Entry(form, textvariable=self._reason).grid(row=1, column=1, columnspan=2, sticky='ew', pady=(4, 0))
        ttk.Button(form, text=tr('sec_btn_ban'), command=self._ban).grid(row=1, column=3, sticky='e', pady=(4, 0))
        ttk.Label(form, text=tr('sec_hint_duration'), wraplength=560, justify=tk.LEFT).grid(
            row=2, column=0, columnspan=4, sticky='w', pady=(4, 0))
        form.columnconfigure(1, weight=1)
        self._detail = DetailText(right, height=6)
        self._detail.pack(fill=tk.BOTH, expand=True)
        acts = ttk.Frame(right)
        acts.pack(fill=tk.X, pady=(6, 0))
        self._note_var = tk.StringVar(self)
        ttk.Label(acts, text=tr('sec_col_note')).pack(side=tk.LEFT, padx=(0, 6))
        ttk.Entry(acts, textvariable=self._note_var).pack(side=tk.LEFT, fill=tk.X, expand=True)
        acts2 = ttk.Frame(right)
        acts2.pack(fill=tk.X, pady=(4, 0))
        ttk.Button(acts2, text=tr('sec_btn_extend'), command=self._extend).pack(side=tk.RIGHT)
        ttk.Button(acts2, text=tr('sec_btn_save_note'), command=self._save_note).pack(side=tk.RIGHT, padx=(0, 6))
        # dangerous actions
        danger = danger_frame(right, tr('sec_danger'))
        danger.pack(fill=tk.X, pady=(10, 0))
        for idx, (key, cmd) in enumerate((('sec_btn_unban', self._unban), ('sec_btn_permanent', self._permanent),
                                          ('sec_btn_reset', self._reset))):
            ttk.Button(danger, text=tr(key), command=cmd).grid(row=idx, column=0, sticky='ew', pady=2)
        danger.columnconfigure(0, weight=1)

    # ---- data
    def update_snapshot(self, snap: dict):
        now = time.time()
        bans = snap.get('bans', [])
        self._bans = {b['key']: b for b in bans}
        self._calls = snap.get('calls', [])
        self._tree.set_rows(model.ban_rows(bans, now))
        self._count.configure(text=tr('sec_bans_count').format(len(bans)))
        if bans:
            self._empty.pack_forget()
        else:
            self._empty.pack(anchor='w', pady=8, before=self._tree)
        self._show_detail()

    def select_item(self, key: str) -> bool:
        """ False while the row is not there yet (the window keeps trying, see PENDING_SELECT_SEC). """
        if self._tree.tree.exists(key):
            self._tree.tree.selection_set(key)
            self._tree.tree.see(key)
            return True
        return False

    def prefill(self, target: str = '', reason: str = '', **_kw):
        self._target.set(target)
        if reason:
            self._reason.set(reason)

    def _selected(self):
        return self._bans.get(self._tree.selected())

    def _show_detail(self):
        ban = self._selected()
        self._detail.set_lines(model.ban_detail(ban, calls=self._calls))
        iid = self._tree.selected()
        if iid != self._note_for:
            self._note_for = iid
            self._note_var.set((ban or {}).get('note', ''))

    # ---- actions
    def _ban(self, force=False):
        target = self._target.get().strip()
        try:
            duration = model.parse_duration(self._duration.get())
        except ValueError:
            self._win.set_status(tr('sec_err_duration'), 'login')
            return
        reason = self._reason.get().strip()

        def done(result, error):
            if error is not None or not result:
                return
            ban, err = result
            if ban:
                self._win.set_status(tr('sec_done_ban').format(ban['key']), 'ok')
                self._target.set('')
                self._reason.set('')
                self.pending_select = ban['key']
                self._win.refresh()
                return
            if 'protected' in err and not force:
                answer = ask_string(tr('sec_confirm_title'), tr('sec_confirm_protected').format(target),
                                    parent=self._win.window)
                if answer is not None and answer.strip() == target:
                    self._ban(force=True)
                else:
                    self._win.set_status(tr('sec_ban_cancelled'), 'knock')
                return
            self._win.set_status(tr('sec_err_ban').format(err), 'login')

        if not target:
            self._win.set_status(tr('sec_err_target'), 'login')
            return
        self._win.submit(self._win.sec.ban, target, duration, reason=reason, force=force, who='GUI', on_done=done)

    def _extend(self):
        ban = self._selected()
        if ban:
            self._win.submit(self._win.sec.ban, ban['key'], None, reason=ban.get('reason', ''), force=True, who='GUI',
                             done_text=tr('sec_done_extend').format(ban['key']))

    def _permanent(self):
        ban = self._selected()
        if ban:
            self._win.submit(self._win.sec.ban, ban['key'], 0, reason=ban.get('reason', ''), force=True, who='GUI',
                             done_text=tr('sec_done_permanent').format(ban['key']))

    def _unban(self):
        ban = self._selected()
        if ban:
            self._win.submit(self._win.sec.unban, ban['key'], who='GUI', done_text=tr('sec_done_unban').format(ban['key']))

    def _reset(self):
        ban = self._selected()
        if ban and self._win.admin is not None:
            self._win.submit(self._win.admin.reset_history, ban['key'], who='GUI',
                             done_text=tr('sec_done_reset').format(ban['key']))

    def _save_note(self):
        ban = self._selected()
        if ban and self._win.admin is not None:
            self._win.submit(self._win.admin.set_ban_note, ban['key'], self._note_var.get().strip(), who='GUI',
                             done_text=tr('sec_done_note'))


# ============================================================================== calls
class CallsTab(ttk.Frame):
    """ AX.25 call block list (POPT_CFG['block_list'], core/security/calls.py). """

    def __init__(self, master, win):
        super().__init__(master, padding=8)
        self._win = win
        self.pending_select = ''
        self._calls = {}
        self._bans = []
        self._form_for = ''            # row the form was last filled from
        # R43: the global mode for incoming connects of all ports (menu Connections, icon of the main window)
        self.incoming = IncomingModeBar(self, win)
        self.incoming.pack(fill=tk.X, pady=(0, 3))
        # R39: two sub tabs - the block list and the allow list per port (no scrolling main frame, B-0400)
        self._sub = ttk.Notebook(self)
        self._sub.pack(fill=tk.BOTH, expand=True)
        block = ttk.Frame(self._sub, padding=6)
        self._sub.add(block, text=tr('sec_calls_sub_block'))
        self.allow = PortAllowPage(self._sub, win)
        self._sub.add(self.allow, text=tr('sec_calls_sub_allow'))
        self._pages = {'block': block, 'allow': self.allow}
        left, right = _split(block)
        # A23: the rights block list of the level editor is another list - named here (SECURITY>GUI-2-9)
        ttk.Label(left, text=f"{tr('sec_calls_intro')} {tr('sec_calls_intro_rights')}", wraplength=600,
                  justify=tk.LEFT).pack(anchor='w', pady=(0, 4))
        self._tree = _tree(left, [
            ('call', tr('sec_col_call'), 90), ('port', tr('sec_col_port'), 45, tk.CENTER),
            ('state', tr('sec_col_state'), 130), ('until', tr('sec_col_until'), 120),
            ('hits', tr('sec_col_hits'), 60, tk.E), ('last', tr('sec_col_last'), 90),
            ('reason', tr('sec_col_reason'), 200),
        ])
        self._tree.pack(fill=tk.BOTH, expand=True)
        self._tree.row_menu([rmenu.open_userdb(win, self._tree)])
        self._tree.tree.bind('<<TreeviewSelect>>', lambda _e: self._show_detail())
        self._empty = ttk.Label(left, text=tr('sec_no_calls'), wraplength=520, justify=tk.LEFT)
        form = ttk.LabelFrame(left, text=tr('sec_new_call'), padding=6)
        form.pack(side=tk.BOTTOM, fill=tk.X, pady=(8, 0), before=self._tree)
        self._call = tk.StringVar(self)
        self._state = tk.IntVar(self, value=1)
        self._ports = tk.StringVar(self)
        self._duration = tk.StringVar(self)
        self._reason = tk.StringVar(self)
        ttk.Label(form, text=tr('sec_lbl_call')).grid(row=0, column=0, sticky='w', padx=(0, 6))
        ttk.Entry(form, textvariable=self._call, font='TkFixedFont', width=10).grid(row=0, column=1, sticky='w')
        ttk.Label(form, text=tr('sec_lbl_ports')).grid(row=0, column=2, sticky='w', padx=(12, 6))
        ports = ttk.Entry(form, textvariable=self._ports, width=8)
        ports.grid(row=0, column=3, sticky='w')
        Tooltip(ports, tr('sec_hint_ports'))
        radio = ttk.Frame(form)
        radio.grid(row=1, column=0, columnspan=4, sticky='w', pady=(4, 0))
        ttk.Radiobutton(radio, text=tr('sec_call_state_1'), variable=self._state, value=1).pack(side=tk.LEFT)
        ttk.Radiobutton(radio, text=tr('sec_call_state_2'), variable=self._state, value=2).pack(side=tk.LEFT,
                                                                                               padx=(10, 0))
        ttk.Label(form, text=tr('sec_lbl_duration')).grid(row=2, column=0, sticky='w', padx=(0, 6), pady=(4, 0))
        ttk.Combobox(form, textvariable=self._duration, values=CALL_DURATIONS, width=6).grid(
            row=2, column=1, sticky='w', pady=(4, 0))
        ttk.Label(form, text=tr('sec_lbl_reason')).grid(row=2, column=2, sticky='w', padx=(12, 6), pady=(4, 0))
        ttk.Entry(form, textvariable=self._reason).grid(row=2, column=3, sticky='ew', pady=(4, 0))
        ttk.Label(form, text=tr('sec_hint_ports'), justify=tk.LEFT).grid(row=3, column=0, columnspan=3, sticky='w',
                                                                         pady=(6, 0))
        ttk.Button(form, text=tr('sec_btn_block_call'), command=self._block).grid(row=3, column=3, sticky='e',
                                                                                  pady=(6, 0))
        form.columnconfigure(3, weight=1)
        # R43 fit (GUI-2>SECURITY-19): 4 lines asked, it grows with the window - the incoming row above costs
        # one line, at +10 % in classic on 1280x720 the danger buttons were cut off with 6
        self._detail = DetailText(right, height=4)
        self._detail.pack(fill=tk.BOTH, expand=True)
        self._ban_ip_btn = ttk.Button(right, text=tr('sec_btn_ban_ip'), command=self._ban_ip)
        self._ban_ip_btn.pack(anchor='e', pady=(6, 0))
        # calls that wait after failed logins (login_guard, review L25) - over radio too
        waits = ttk.LabelFrame(right, text=tr('sec_login_waits'), padding=6)
        waits.pack(fill=tk.X, pady=(10, 0))
        self._waits = _tree(waits, [('call', tr('sec_col_call'), 80), ('service', tr('sec_col_service'), 90),
                                    ('fails', tr('sec_col_fails'), 50, tk.E), ('left', tr('sec_col_left'), 60, tk.E)],
                            height=4)
        self._waits.pack(fill=tk.X)
        self._waits.row_menu([rmenu.open_userdb(win, self._waits), rmenu.events_of_service(win, self._waits)])
        self._waits_empty = ttk.Label(waits, text=tr('sec_no_login_waits'), wraplength=300, justify=tk.LEFT)
        ttk.Button(waits, text=tr('sec_btn_login_unlock'), command=self._login_unlock).pack(anchor='e', pady=(4, 0))
        danger = danger_frame(right, tr('sec_danger'))
        danger.pack(fill=tk.X, pady=(10, 0))
        ttk.Button(danger, text=tr('sec_btn_unblock_call'), command=self._unblock).pack(fill=tk.X, pady=2)
        ttk.Button(danger, text=tr('sec_btn_unblock_all'), command=self._unblock_all).pack(fill=tk.X, pady=2)

    def update_snapshot(self, snap: dict):
        calls = snap.get('calls', [])
        self._calls = {f"{c.get('port_id')}|{c.get('call')}": c for c in calls}
        self._bans = snap.get('bans', [])
        self._tree.set_rows(model.call_rows(calls))
        self.incoming.update_snapshot(snap)
        self.allow.update_snapshot(snap)
        rows = model.login_wait_rows(snap)
        self._waits.set_rows(rows)
        if rows:
            self._waits_empty.pack_forget()
        else:
            self._waits_empty.pack(anchor='w', before=self._waits)
        if calls:
            self._empty.pack_forget()
        else:
            self._empty.pack(anchor='w', pady=8, before=self._tree)
        self._show_detail()

    def select_item(self, key: str) -> bool:
        """ False while the row is not there yet (the window keeps trying, see PENDING_SELECT_SEC). """
        if self._tree.tree.exists(key):
            self._tree.tree.selection_set(key)
            self._tree.tree.see(key)
            return True
        return False

    def prefill(self, call: str = '', section: str = '', **_kw):
        if section in self._pages:
            self._sub.select(self._pages[section])
        if call:
            self._call.set(call)

    def _selected(self):
        return self._calls.get(self._tree.selected())

    def _show_detail(self):
        entry = self._selected()
        self._detail.set_lines(model.call_detail(entry, bans=self._bans))
        state = tk.NORMAL if entry and entry.get('ips') else tk.DISABLED
        self._ban_ip_btn.configure(state=state)
        iid = self._tree.selected()
        if entry and iid != self._form_for:
            self._call.set(entry.get('call', ''))
            self._state.set(entry.get('state', 1))
        self._form_for = iid

    def _login_unlock(self):
        iid = self._waits.selected()
        if not iid:
            self._win.set_status(tr('sec_select_login_wait'), 'knock')
            return
        service, _sep, call = iid.partition('|')
        self._win.submit(self._win.admin.login_unlock, service, call, source='GUI',
                         done_text=tr('sec_done_login_unlock').format(call))

    def _ports_arg(self):
        text = self._ports.get().strip()
        if not text:
            return 'all'
        ports = []
        for part in text.replace(';', ',').split(','):
            part = part.strip()
            if not part.isdigit():
                raise ValueError(part)
            ports.append(int(part))
        return ports

    def _block(self):
        call = self._call.get().strip().upper()
        if not call:
            self._win.set_status(tr('sec_err_call'), 'login')
            return
        if is_pattern(call):            # R41 S6: wildcards; a broad one is asked first
            pattern = normalize_pattern(call)
            if pattern is None:
                self._win.set_status(tr('sec_err_block_pattern').format(call), 'login')
                return
            if is_broad(pattern) and not messagebox.askyesno(tr('sec_confirm_title'),
                                                             tr('sec_confirm_broad_pattern').format(pattern),
                                                             parent=self._win.window):
                return
            call = pattern
        try:
            ports = self._ports_arg()
            duration = model.parse_duration(self._duration.get()) if self._duration.get().strip() else None
        except ValueError:
            self._win.set_status(tr('sec_err_ports'), 'login')
            return

        def done(result, error):
            if error is None:
                if result:
                    self._win.set_status(tr('sec_done_block_call').format(call, ', '.join(map(str, result))), 'ok')
                    self.pending_select = f'{result[0]}|{norm_call(call)}'
                else:
                    self._win.set_status(tr('sec_err_block_pattern' if is_pattern(call) else 'sec_err_block_call')
                                         .format(call), 'login')

        self._win.submit(self._win.sec.block_call, call, self._state.get(), ports, duration or None,
                         self._reason.get().strip(), who='GUI', on_done=done)

    def _unblock(self):
        entry = self._selected()
        if entry:
            self._win.submit(self._win.sec.unblock_call, entry['call'], [entry['port_id']], who='GUI',
                             done_text=tr('sec_done_unblock_call').format(entry['call'], entry['port_id']))

    def _unblock_all(self):
        entry = self._selected()
        if entry:
            self._win.submit(self._win.sec.unblock_call, entry['call'], 'all', who='GUI',
                             done_text=tr('sec_done_unblock_all').format(entry['call']))

    def _ban_ip(self):
        entry = self._selected()
        if entry and entry.get('ips'):
            self._win.show('bans', target=entry['ips'][0],
                           reason=tr('sec_reason_call').format(entry['call']))


# ============================================================================== events
PERIODS = ('live', '24h', '7d', '30d', '180d')
AUDIT_PERIODS = {'live': 0, '24h': 86400, '7d': 7 * 86400, '30d': 30 * 86400, '180d': 180 * 86400,
                 '360d': 360 * 86400}      # the audit archive keeps 360 days


class EventsTab(ttk.Frame):
    def __init__(self, master, win):
        super().__init__(master, padding=8)
        self._win = win
        self.pending_select = ''
        self._archive = None            # loaded archive records or None (= live)
        self._snap = {}
        bar = ttk.Frame(self)
        bar.pack(fill=tk.X, pady=(0, 6))
        self._period = tk.StringVar(self, value='live')
        self._service = tk.StringVar(self, value='')
        self._group = tk.StringVar(self, value='')
        self._search = tk.StringVar(self)
        ttk.Label(bar, text=tr('sec_lbl_period')).pack(side=tk.LEFT)
        period = ttk.Combobox(bar, textvariable=self._period, state='readonly', width=8,
                              values=[tr(f'sec_period_{p}') for p in PERIODS])
        period.set(tr('sec_period_live'))
        period.pack(side=tk.LEFT, padx=(4, 12))
        period.bind('<<ComboboxSelected>>', lambda _e: self._period_changed(period.current()))
        ttk.Label(bar, text=tr('sec_lbl_service')).pack(side=tk.LEFT)
        self._service_box = ttk.Combobox(bar, width=10, state='readonly', values=(tr('sec_all'),))
        self._service_box.current(0)
        self._service_box.pack(side=tk.LEFT, padx=(4, 12))
        self._service_box.bind('<<ComboboxSelected>>', lambda _e: (
            self._service.set('' if self._service_box.current() <= 0 else self._service_box.get()), self._redraw()))
        ttk.Label(bar, text=tr('sec_lbl_group')).pack(side=tk.LEFT)
        self._groups = [''] + list(model.GROUP_IDS) + ['other']
        group = ttk.Combobox(bar, state='readonly', width=22,
                             values=[tr('sec_all')] + [f"{model.GROUP_SYMBOL.get(g, '·')} {tr('sec_group_' + g)}"
                                                        for g in self._groups[1:]])
        group.current(0)
        group.pack(side=tk.LEFT, padx=(4, 12))
        group.bind('<<ComboboxSelected>>', lambda _e: (self._group.set(self._groups[group.current()]),
                                                       self._redraw()))
        ttk.Label(bar, text=tr('sec_lbl_search')).pack(side=tk.LEFT)
        entry = ttk.Entry(bar, textvariable=self._search, width=18, font='TkFixedFont')
        entry.pack(side=tk.LEFT, padx=(4, 0))
        self._search.trace_add('write', lambda *_a: self._redraw())
        self._info = ttk.Label(self, text='')
        self._info.pack(anchor='w', pady=(0, 4))
        self._tree = _tree(self, [
            ('time', tr('sec_col_time'), 110), ('service', tr('sec_col_service'), 70),
            ('port', tr('sec_col_port'), 40, tk.CENTER), ('ip', tr('sec_col_ip'), 140),
            ('kind', tr('sec_col_kind'), 220), ('n', tr('sec_col_n'), 40, tk.E),
            ('detail', tr('sec_col_detail'), 240),
        ], height=20)
        self._tree.pack(fill=tk.BOTH, expand=True)
        self._tree.tree.bind('<Double-1>', lambda _e: self._filter_ip())
        self._tree.row_menu([('action', tr('sec_menu_filter_ip'), lambda _iid: self._filter_ip(), rmenu.has_host),
                             rmenu.show_ban(win, self._tree),
                             ('action', tr('sec_menu_ban_ip'), lambda _iid: self._ban_ip(), rmenu.has_host),
                             rmenu.events_of_service(win, self._tree), rmenu.rule_of_event(win, self._tree)])

    def prefill(self, search: str = '', service=None, **_kw):
        self._search.set(search)
        if service is not None:         # '' = all services
            self._service.set(service)
            self._service_box.set(service or tr('sec_all'))
            self._redraw()

    def update_snapshot(self, snap: dict):
        self._snap = snap
        services = [tr('sec_all')] + model.event_services(snap.get('events', []))
        if tuple(self._service_box.cget('values')) != tuple(services):
            self._service_box.configure(values=services)
        if self._archive is None:
            self._redraw()

    def _period_changed(self, index: int):
        key = PERIODS[index]
        if key == 'live':
            self._archive = None
            self._redraw()
            return
        span = model.RANGES[key][0]
        since = time.time() - span
        self._info.configure(text=tr('sec_loading'))

        def done(result, error):
            if error is None:
                self._archive = result or []
                self._redraw()

        self._win.submit(self._win.sec.load_archive, 'events', since, None, None, model.MAX_EVENT_ROWS * 5,
                         on_done=done)

    def _redraw(self):
        records = self._archive if self._archive is not None else self._snap.get('events', [])
        rows = model.event_rows(records, service=self._service.get(), group=self._group.get(),
                                text=self._search.get())
        self._tree.set_rows(rows)
        if self._archive is None:
            info = tr('sec_events_live').format(len(rows))
        else:
            info = tr('sec_events_archive').format(len(rows), len(self._archive))
        if not records:
            info = tr('sec_no_events')
        self._info.configure(text=info)

    def _filter_ip(self):
        iid = self._tree.selected()
        if iid:
            ip = rmenu.host_of(self._tree.tree.set(iid, 'ip'))
            if ip:
                self._search.set(ip)

    def _ban_ip(self):
        iid = self._tree.selected()
        if iid:
            ip = rmenu.host_of(self._tree.tree.set(iid, 'ip'))
            if ip:
                kind = self._tree.tree.set(iid, 'kind')
                self._win.show('bans', target=ip, reason=kind.split(' ', 1)[-1])


# ============================================================================== audit (C1)
class AuditTab(ttk.Frame):
    """ Who changed what: the audit channel (A5) of the security system and the other areas. """

    def __init__(self, master, win):
        super().__init__(master, padding=8)
        self._win = win
        self.pending_select = ''
        self._archive = None            # loaded archive records or None (= live)
        self._snap = {}
        ttk.Label(self, text=tr('sec_audit_intro'), wraplength=900, justify=tk.LEFT).pack(anchor='w', pady=(0, 4))
        bar = ttk.Frame(self)
        bar.pack(fill=tk.X, pady=(0, 6))
        self._origin = tk.StringVar(self, value='')
        self._search = tk.StringVar(self)
        ttk.Label(bar, text=tr('sec_lbl_period')).pack(side=tk.LEFT)
        period = ttk.Combobox(bar, state='readonly', width=8, values=[tr(f'sec_period_{p}') for p in AUDIT_PERIODS])
        period.current(0)
        period.pack(side=tk.LEFT, padx=(4, 12))
        period.bind('<<ComboboxSelected>>', lambda _e: self._period_changed(period.current()))
        ttk.Label(bar, text=tr('sec_lbl_origin')).pack(side=tk.LEFT)
        self._origin_box = ttk.Combobox(bar, width=10, state='readonly', values=(tr('sec_all'),))
        self._origin_box.current(0)
        self._origin_box.pack(side=tk.LEFT, padx=(4, 12))
        self._origin_box.bind('<<ComboboxSelected>>', lambda _e: (
            self._origin.set('' if self._origin_box.current() <= 0 else self._origin_box.get()), self._redraw()))
        ttk.Label(bar, text=tr('sec_lbl_audit_search')).pack(side=tk.LEFT)
        ttk.Entry(bar, textvariable=self._search, width=18, font='TkFixedFont').pack(side=tk.LEFT, padx=(4, 0))
        self._search.trace_add('write', lambda *_a: self._redraw())
        self._info = ttk.Label(self, text='')
        self._info.pack(anchor='w', pady=(0, 4))
        self._tree = _tree(self, [
            ('time', tr('sec_col_time'), 110), ('origin', tr('sec_col_origin'), 70),
            ('action', tr('sec_col_action'), 140), ('call', tr('sec_col_call'), 90),
            ('ip', tr('sec_col_ip'), 130), ('detail', tr('sec_col_detail'), 420),
        ], height=20)
        self._tree.pack(fill=tk.BOTH, expand=True)
        self._tree.row_menu([rmenu.open_userdb(win, self._tree), rmenu.events_of_ip(win, self._tree)])

    def update_snapshot(self, snap: dict):
        self._snap = snap
        records = self._archive if self._archive is not None else snap.get('audit', [])
        origins = [tr('sec_all')] + model.audit_origins(records)
        if tuple(self._origin_box.cget('values')) != tuple(origins):
            self._origin_box.configure(values=origins)
        if self._archive is None:
            self._redraw()

    def _period_changed(self, index: int):
        key = list(AUDIT_PERIODS)[index]
        if key == 'live':
            self._archive = None
            self.update_snapshot(self._snap)
            return
        since = time.time() - AUDIT_PERIODS[key]
        self._info.configure(text=tr('sec_loading'))

        def done(result, error):
            if error is None:
                self._archive = result or []
                self.update_snapshot(self._snap)
                self._redraw()

        self._win.submit(self._win.sec.load_archive, 'audit', since, None, None, model.MAX_EVENT_ROWS * 5,
                         on_done=done)

    def _redraw(self):
        records = self._archive if self._archive is not None else self._snap.get('audit', [])
        rows = model.audit_rows(records, origin=self._origin.get(), text=self._search.get())
        self._tree.set_rows(rows)
        if not records:
            info = tr('sec_no_audit')
        elif self._archive is None:
            info = tr('sec_audit_live').format(len(rows))
        else:
            info = tr('sec_audit_archive').format(len(rows), len(self._archive))
        self._info.configure(text=info)


# ============================================================================== notices (C2)
def open_notice_cause(win, ntc) -> bool:
    """ Jump to the tab of a notice's cause (its ref); status line if there is none. Also used by "Lage" (C4). """
    target = model.notice_target((ntc or {}).get('ref'))
    if target is None:
        win.set_status(tr('sec_ntc_no_cause'), 'knock')
        return False
    tab, kwargs = target
    win.show(tab, **kwargs)
    return True


def fix_notice(win, ntc, parent) -> bool:
    """ One-click fix of a setup hint (C3), only after the question. Also used by "Lage" (C4). """
    if not model.is_fixable(ntc):
        return False
    if ntc.get('area') == 'own_call':
        return known_device(win, ntc, parent)
    kind = ntc.get('kind')
    if not messagebox.askyesno(tr('sec_confirm_title'), tr(f'sec_fix_confirm_{kind}'), parent=parent):
        return False
    obj = str(ntc.get('key') or '').split('|', 2)[2] if str(ntc.get('key') or '').count('|') >= 2 else ''
    win.submit(win.admin.fix_hint, kind, who='GUI', obj=obj, done_text=tr('sec_done_ntc_fix'))
    return True


def known_device(win, ntc, parent) -> bool:
    """ O2: own call notice -> 'known device' (A8) after the question: this path only (yes) or every path (no) """
    call, path = model.own_call_of(ntc)
    answer = messagebox.askyesnocancel(tr('sec_confirm_title'),
                                       tr('sec_own_call_known_confirm').format(call=call, path=path), parent=parent)
    if answer is None:
        return False
    win.submit(win.admin.own_call_known, call, path if answer else '', who='GUI',
               done_text=tr('sec_done_own_call_known').format(call))
    return True


class NoticesTab(ttk.Frame):
    """ Notices that stay until a person has seen them: alerts, setup hints, other areas. """

    def __init__(self, master, win):
        super().__init__(master, padding=8)
        self._win = win
        self.pending_select = ''
        self._notices = {}
        self._open = -1
        ttk.Label(self, text=tr('sec_ntc_intro'), wraplength=900, justify=tk.LEFT).pack(anchor='w', pady=(0, 4))
        bar = ttk.Frame(self)
        bar.pack(fill=tk.X, pady=(0, 6))
        self._with_done = tk.BooleanVar(self, value=False)
        ttk.Checkbutton(bar, text=tr('sec_ntc_with_done'), variable=self._with_done,
                        command=self._redraw).pack(side=tk.LEFT)
        ttk.Button(bar, text=tr('sec_btn_ntc_check'), command=self._check).pack(side=tk.LEFT, padx=(12, 0))
        self._fix_btn = ttk.Button(bar, text=tr('sec_btn_ntc_fix'), command=self._fix, state=tk.DISABLED)
        self._fix_btn.pack(side=tk.LEFT, padx=(6, 0))
        ttk.Button(bar, text=tr('sec_btn_ntc_cause'), command=self._cause).pack(side=tk.RIGHT)
        ttk.Button(bar, text=tr('sec_btn_ntc_all_seen'), command=self._all_seen).pack(side=tk.RIGHT, padx=(0, 6))
        ttk.Button(bar, text=tr('sec_btn_ntc_done'), command=lambda: self._set('done')).pack(side=tk.RIGHT,
                                                                                            padx=(0, 6))
        ttk.Button(bar, text=tr('sec_btn_ntc_seen'), command=lambda: self._set('seen')).pack(side=tk.RIGHT,
                                                                                            padx=(0, 6))
        self._empty = ttk.Label(self, text=tr('sec_no_notices'), wraplength=700, justify=tk.LEFT)
        self._tree = _tree(self, [
            ('state', tr('sec_col_ntc_state'), 110), ('severity', tr('sec_col_ntc_severity'), 80),
            ('last', tr('sec_col_last'), 90), ('n', tr('sec_col_n'), 40, tk.E),
            ('area', tr('sec_col_origin'), 80), ('text', tr('sec_col_ntc_text'), 560),
        ], height=18)
        self._tree.pack(fill=tk.BOTH, expand=True)
        self._tree.tree.configure(selectmode='extended')
        self._tree.tree.bind('<Double-1>', lambda _e: self._cause())
        self._tree.row_menu([('action', tr('sec_btn_ntc_cause'), lambda _iid: self._cause())])
        self._tree.tree.bind('<<TreeviewSelect>>', lambda _e: self._update_fix())
        self._snap = {}

    def update_snapshot(self, snap: dict):
        self._snap = snap
        self._notices = {str(n.get('id')): n for n in snap.get('notices') or []}
        self._redraw()
        count = (snap.get('status') or {}).get('notices_open', 0)
        if count != self._open:
            self._open = count
            self._win.set_tab_title(self, tr('sec_tab_notices') + (f' ({count})' if count else ''))

    def select_item(self, key: str) -> bool:
        if self._tree.tree.exists(key):
            self._tree.tree.selection_set(key)
            self._tree.tree.see(key)
            return True
        return False

    def _redraw(self):
        rows = model.notice_rows(self._snap.get('notices') or [], with_done=self._with_done.get())
        self._tree.set_rows(rows)
        if rows:
            self._empty.pack_forget()
        else:
            self._empty.pack(anchor='w', pady=8, before=self._tree)

    def _selected_ids(self):
        return [iid for iid in self._tree.tree.selection() if iid in self._notices]

    def _fix_kind(self):
        ids = self._selected_ids()
        ntc = self._notices.get(ids[0]) if len(ids) == 1 else None
        return ntc.get('kind') if model.is_fixable(ntc) else ''

    def _update_fix(self):
        ids = self._selected_ids()
        ntc = self._notices.get(ids[0]) if len(ids) == 1 else None
        self._fix_btn.configure(state=tk.NORMAL if self._fix_kind() else tk.DISABLED, text=model.fix_label(ntc))

    def _check(self):
        self._win.submit(self._win.admin.run_checks, done_text=tr('sec_done_ntc_check'))

    def _fix(self):
        ids = self._selected_ids()
        if len(ids) == 1:
            fix_notice(self._win, self._notices.get(ids[0]), self)

    def _set(self, state: str):
        ids = self._selected_ids()
        if not ids:
            self._win.set_status(tr('sec_select_notice'), 'knock')
            return
        self._win.submit(self._win.admin.notice_state, ids, state, who='GUI',
                         done_text=tr(f'sec_done_ntc_{state}').format(len(ids)))

    def _all_seen(self):
        ids = [nid for nid, n in self._notices.items() if n.get('state') == 'open']
        if ids:
            self._win.submit(self._win.admin.notice_state, ids, 'seen', who='GUI',
                             done_text=tr('sec_done_ntc_seen').format(len(ids)))

    def _cause(self):
        ids = self._selected_ids()
        if not ids:
            self._win.set_status(tr('sec_select_notice'), 'knock')
            return
        open_notice_cause(self._win, self._notices[ids[0]])

