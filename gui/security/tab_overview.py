"""
Security window: situation tab ("Lage", Security Center C4) – state sentence, 24 h watch strip, facts
(click opens the tab), "to do" from the open notices, the newest admin changes and recent events.
Sketch: DEV-Security berichte/SKIZZE_SECURITY_CENTER.md §3a. Nothing dangerous here: unban all, system off
and the like stay in their tabs.
"""
import logging
import time
import tkinter as tk
from tkinter import ttk

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger
from gui.routing.common import SortableTree
from gui.security import row_menus as rmenu
from gui.security import model
from gui.security.model import tr
from gui.security.tab_lists import fix_notice, open_notice_cause
from gui.security.widgets import StackedBars, legend, update_legend, sec_palette, apply_tags
from gui.gui_classes.guiCL_scroll_notebook import ScrollNotebook

RECENT_EVENTS = 6
RGUI_EVERY_S = 5.0          # PRIO 133 a: web.status (the remote GUI listener) asked again after this
# facts row -> tab a click opens (model.overview_facts order)
FACT_TABS = ('bans', 'calls', 'rules', 'events', 'notices', 'traffic', 'allow')    # allow: Calls > Allow list


class OverviewTab(ttk.Frame):
    def __init__(self, master, win):
        super().__init__(master, padding=10)
        self._win = win
        self.pending_select = ''
        head = ttk.Frame(self)
        head.pack(fill=tk.X)
        self._state_sym = ttk.Label(head, text='', font='TkHeadingFont')
        self._state_sym.pack(side=tk.LEFT, padx=(0, 6))
        self._state = ttk.Label(head, text='', font='TkHeadingFont', wraplength=640, justify=tk.LEFT)
        self._state.pack(side=tk.LEFT, fill=tk.X, expand=True)
        ttk.Button(head, text=tr('sec_btn_events'), command=lambda: win.show('events')).pack(side=tk.RIGHT)
        ttk.Button(head, text=tr('sec_btn_new_ban'), command=lambda: win.show('bans', target='')).pack(
            side=tk.RIGHT, padx=(0, 6))
        # watch strip
        strip_box = ttk.Frame(self)
        strip_box.pack(fill=tk.X, pady=(4, 0))
        ttk.Label(strip_box, text=tr('sec_strip_title')).pack(anchor='w')
        self._strip = StackedBars(strip_box, height=88, bucket=3600, label_every=3)   # 88: lists keep 3 rows in clam/alt/classic at 1280x720 +10 % (GUI-2>SECURITY-16)
        self._strip.pack(fill=tk.X, pady=(4, 2))
        frame, self._legend = legend(strip_box)
        frame.pack(anchor='w', pady=(2, 0))
        # facts | recent events
        body = ttk.Frame(self)
        body.pack(fill=tk.BOTH, expand=True, pady=(6, 0))
        facts = ttk.Frame(body)
        facts.pack(side=tk.LEFT, fill=tk.Y, padx=(0, 16))
        self._facts = []
        for row, tab in enumerate(FACT_TABS):
            lab = ttk.Label(facts, text='', cursor='hand2')
            val = ttk.Label(facts, text='', font='TkFixedFont', cursor='hand2')
            lab.grid(row=row, column=0, sticky='w', pady=1)
            val.grid(row=row, column=1, sticky='e', padx=(12, 0), pady=1)
            for widget in (lab, val):
                widget.bind('<Button-1>', lambda _e, t=tab: self._open_fact(t))
            self._facts.append((lab, val))
        ttk.Label(facts, text=tr('sec_services')).grid(row=7, column=0, columnspan=2, sticky='w', pady=(12, 2))
        self._services = ttk.Label(facts, text='', font='TkFixedFont', justify=tk.LEFT)
        self._services.grid(row=8, column=0, columnspan=2, sticky='w')
        self._rgui_status = None            # PRIO 133 a: web.status()['gui'], None: off / not known
        self._rgui_asked = 0.0
        self._rgui_busy = False
        right = ttk.Frame(body)
        right.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        # -- to do (open notices, C4)
        # grid: the to-do list keeps its height; changes and events share an inner notebook below it
        right.columnconfigure(0, weight=1)
        right.rowconfigure(3, weight=1)
        todo_head = ttk.Frame(right)
        todo_head.grid(row=0, column=0, sticky='ew')
        ttk.Label(todo_head, text=tr('sec_lage_todo'), font='TkHeadingFont').pack(side=tk.LEFT)
        ttk.Button(todo_head, text=tr('sec_btn_ntc_cause'), command=self._todo_cause).pack(side=tk.RIGHT)
        self._fix_btn = ttk.Button(todo_head, text=tr('sec_btn_ntc_fix'), command=self._todo_fix,
                                   state=tk.DISABLED)
        self._fix_btn.pack(side=tk.RIGHT, padx=(0, 6))
        ttk.Button(todo_head, text=tr('sec_btn_ntc_seen'), command=self._todo_seen).pack(side=tk.RIGHT, padx=(0, 6))
        self._todo = SortableTree(right, [
            ('severity', tr('sec_col_ntc_severity'), 90), ('last', tr('sec_col_last'), 80),
            ('area', tr('sec_col_origin'), 80), ('text', tr('sec_col_ntc_text'), 420),
        ], height=4, translate=False)     # 4 rows: the lists below keep 3 rows in every theme (GUI-2>SECURITY-16)
        self._todo.grid(row=1, column=0, sticky='ew', pady=(4, 0))
        apply_tags(self._todo.tree, self)
        self._todo.tree.bind('<Double-1>', lambda _e: self._todo_cause())
        self._todo.row_menu([('action', tr('sec_btn_ntc_cause'), lambda _iid: self._todo_cause())])
        self._todo.tree.bind('<<TreeviewSelect>>', lambda _e: self._update_fix())
        self._todo_note = ttk.Label(right, text='', cursor='hand2')
        self._todo_note.grid(row=2, column=0, sticky='w', pady=(2, 4))
        self._todo_note.bind('<Button-1>', lambda _e: self._win.show('notices'))
        self._notices = {}
        # -- newest admin changes (audit, C1)
        # a fixed name: the newest audit records and events are live lists - the PRIO 176 comparison takes the
        # local and the remote picture moments apart (tests/gui_compare/windows.VOLATILE, KOORDINATION>SECURITY-234)
        # GUI-2-151: a narrow right column pages its list tabs with arrows ◀ ▶ (the row was cut, RU / +10 %)
        self._lists = ScrollNotebook(right, name='recent_lists')
        self._lists.grid(row=3, column=0, sticky='nsew')
        changes_tab = ttk.Frame(self._lists, padding=(4, 4, 4, 0))
        changes_tab.columnconfigure(0, weight=1)
        changes_tab.rowconfigure(0, weight=1)
        self._lists.add(changes_tab, text=tr('sec_lage_changes'))
        self._changes = SortableTree(changes_tab, [
            ('time', tr('sec_col_time'), 80), ('origin', tr('sec_col_origin'), 70),
            ('action', tr('sec_col_action'), 120), ('call', tr('sec_col_call'), 80),
            ('detail', tr('sec_col_detail'), 300),
        ], height=model.RECENT_AUDIT, translate=False)
        self._changes.grid(row=0, column=0, sticky='nsew')
        self._changes.tree.bind('<Double-1>', lambda _e: self._win.show('audit'))
        self._changes.row_menu([rmenu.open_userdb(win, self._changes)])
        self._changes_empty = ttk.Label(changes_tab, text=tr('sec_lage_no_changes'))
        self._changes_empty.grid(row=1, column=0, sticky='w', pady=(2, 4))
        events_tab = ttk.Frame(self._lists, padding=(4, 4, 4, 0))
        events_tab.columnconfigure(0, weight=1)
        events_tab.rowconfigure(0, weight=1)
        self._lists.add(events_tab, text=tr('sec_recent_events'))
        self._events = SortableTree(events_tab, [
            ('time', tr('sec_col_time'), 70), ('service', tr('sec_col_service'), 70),
            ('ip', tr('sec_col_ip'), 130), ('kind', tr('sec_col_kind'), 200), ('detail', tr('sec_col_detail'), 160),
        ], height=RECENT_EVENTS, translate=False)
        self._events.grid(row=0, column=0, sticky='nsew')
        apply_tags(self._events.tree, self)
        self._events.tree.bind('<Double-1>', self._open_event)
        self._events.row_menu([rmenu.events_of_ip(win, self._events), rmenu.events_of_service(win, self._events),
                               rmenu.rule_of_event(win, self._events)])
        self._empty = ttk.Label(events_tab, text=tr('sec_no_events'))
        self._empty.grid(row=1, column=0, sticky='w', pady=(2, 4))
        self._empty.grid_remove()

    def _open_fact(self, tab: str):
        if tab == 'allow':
            self._win.show('calls', section='allow')
        else:
            self._win.show(tab)

    def update_snapshot(self, snap: dict):
        try:
            self._update(snap)
        except Exception as ex:
            # B-0318: an error is never shown as "all fine" - say the state is not readable
            log_throttled(logger, logging.ERROR, ('sec_gui_lage', type(ex).__name__),
                          f'Security window: situation not readable: {ex!r}')
            pal = sec_palette(self)
            self._state_sym.configure(text=model.STATE_SYMBOL['down'], foreground=pal['login'])
            self._state.configure(text=tr('sec_lage_unreadable'))

    def _update(self, snap: dict):
        now = time.time()
        self._update_todo(snap, now)
        rows = model.audit_rows(snap.get('audit') or [], now, limit=model.RECENT_AUDIT)
        self._changes.set_rows(rows)
        if rows:
            self._changes_empty.grid_remove()
        else:
            self._changes_empty.grid()
        text, state = model.state_sentence(snap, now)
        pal = sec_palette(self)
        color = {'ok': pal['ok'], 'busy': pal['garbage'], 'off': pal['knock'], 'down': pal['login']}[state]
        self._state_sym.configure(text=model.STATE_SYMBOL[state], foreground=color)
        self._state.configure(text=text)
        buckets = model.strip_hours(snap, now)
        self._strip.set_data(buckets)
        update_legend(self._legend, model.group_totals(buckets))
        for (lab, val), (label, value) in zip(self._facts, model.overview_facts(snap)):
            lab.configure(text=label)
            val.configure(text=value)
        self._ask_rgui()
        lines = [ln for ln in model.service_lines(snap) if not ln.startswith('gui ')] \
            if self._rgui_known() else model.service_lines(snap)
        rgui = model.rgui_line(self._rgui_status, self._rgui_cfg())
        if rgui:            # the remote GUI always, with its address, TLS and state - also while it is off
            lines = [ln for ln in lines if ln != tr('sec_no_services')] + [rgui]
        self._services.configure(text='\n'.join(lines))
        rows = []
        for iid, values, tags in model.event_rows(snap.get('events', []), now, limit=RECENT_EVENTS):
            rows.append((iid, (values[0], values[1], values[3], values[4], values[6]), tags))
        self._events.set_rows(rows)
        if rows:
            self._empty.grid_remove()
        else:
            self._empty.grid()

    # ---------------------------------------------------------------- PRIO 133 a: the remote GUI listener
    def _rgui_cfg(self):
        try:
            from gui.guiMain.ui_access import mirror_of
            return (mirror_of(self._win).get_web_cfg() or {}).get('gui')
        except Exception:       # noqa: BLE001 - no config readable: only what web.status says
            return None

    def _rgui_known(self) -> bool:
        return self._rgui_cfg() is not None or self._rgui_status is not None

    def _ask_rgui(self):
        """ web.status without waiting, at most every RGUI_EVERY_S (admin; a viewer/operator gets a refusal: the
            line then comes from the configuration only) """
        now = time.monotonic()
        if self._rgui_busy or now - self._rgui_asked < RGUI_EVERY_S:
            return
        self._rgui_asked = now
        from gui.guiMain.ui_access import core_query_async

        def done(ok, _error='', value=None):
            self._rgui_busy = False
            if ok:
                self._rgui_status = (value or {}).get('gui') if isinstance(value, dict) else None
        self._rgui_busy = bool(core_query_async(self._win, 'web.status', done))

    def _open_event(self, _event=None):
        iid = self._events.selected()
        if not iid:
            return
        ip = self._events.tree.set(iid, 'ip')
        if ip and ip != '–':
            self._win.show('events', search=ip)

    # ---- to do (C4)
    def _update_todo(self, snap: dict, now: float):
        self._notices = {str(n.get('id')): n for n in snap.get('notices') or []}
        rows, more = model.todo_rows(snap.get('notices') or [], now)
        self._todo.set_rows(rows)
        if not rows:
            note = tr('sec_lage_nothing_todo')
        elif more:
            note = tr('sec_lage_todo_more').format(more)
        else:
            note = ''
        self._todo_note.configure(text=note)
        self._update_fix()

    def _todo_selected(self):
        iid = self._todo.selected()
        return self._notices.get(iid) if iid else None

    def _update_fix(self):
        ntc = self._todo_selected()
        self._fix_btn.configure(state=tk.NORMAL if model.is_fixable(ntc) else tk.DISABLED, text=model.fix_label(ntc))

    def _todo_cause(self):
        ntc = self._todo_selected()
        if ntc is None:
            self._win.set_status(tr('sec_select_notice'), 'knock')
            return
        open_notice_cause(self._win, ntc)

    def _todo_fix(self):
        fix_notice(self._win, self._todo_selected(), self)

    def _todo_seen(self):
        ntc = self._todo_selected()
        if ntc is None:
            self._win.set_status(tr('sec_select_notice'), 'knock')
            return
        self._win.do('security.notice_state', ids=[str(ntc.get('id'))], state='seen',
                     done_text=tr('sec_done_ntc_seen').format(1))
