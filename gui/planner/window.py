"""
Window "Planner" (PRIO 69, step S4; sketch DEV-Scheduler/berichte/SKIZZE_SCHEDULER.md §5.1).

Top: the next runs of every planner entry (beacons, APRS beacons, forward, AutoMail; jobs and rules display
only), buttons 'run now…' / 'suspend…' / 'resume' with a confirmation. Bottom: the history with a result
filter. Reads only copies (planner.upcoming()/history()), refreshes in tasker() when the planner's generation
changes or every gui_refresh_s (the 'in …' column), only while visible. Commands go through the planner's
queue (never blocks the Tk thread). Rows and texts come from schedule/plan_view.py. Only the two tables scroll.
"""
import time
import tkinter as tk
from tkinter import messagebox, ttk

from cfg.popt_config import POPT_CFG
from gui.guiMain.ui_access import core_call_then_try, core_query, core_query_then, mirror_of
from gui.guiMain.ui_round import RoundQuery
from gui.guiToplevelBase import PoPTToplevel
from gui.planner.rules_remote import RemoteRules
from gui.planner.rules_tab import RulesTab, dialog_keys
from gui.gui_classes.guiCL_tooltip import Tooltip
import schedule.plan_view as m
from gui.routing.common import palette

UP_WIDTHS = (95, 80, 90, 250, 150, 170, 130)
HIST_WIDTHS = (110, 90, 260, 100, 330)
TAG_COLOR = {'warn': 'wait', 'error': 'down', 'skipped': 'wait', 'quiet': 'off', 'observe': 'static'}


def _table(parent, tr, cols, widths, height):
    frame = ttk.Frame(parent)
    tree = ttk.Treeview(frame, columns=cols, show='headings', height=height, selectmode='browse')
    for col, width in zip(cols, widths):
        tree.heading(col, text=tr(f'pl_col_{col}'))
        tree.column(col, width=width, minwidth=40, stretch=col in ('title', 'reason'))
    scroll = ttk.Scrollbar(frame, orient=tk.VERTICAL, command=tree.yview)
    tree.configure(yscrollcommand=scroll.set)
    tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
    scroll.pack(side=tk.RIGHT, fill=tk.Y)
    return frame, tree


def fill_keyed(tree, rows) -> None:
    """ rows (iid, values, tags) into the tree; keeps the selection when the iid is still there. The iids are
    kept by the caller's rows, no get_children() walk after inserts (GUI guide). """
    old = tuple(tree.get_children())
    new = tuple(r['iid'] for r in rows)
    if old == new:
        for r in rows:
            if tuple(tree.item(r['iid'], 'values')) != tuple(str(v) for v in r['values']):
                tree.item(r['iid'], values=r['values'], tags=r['tags'])
            elif tuple(tree.item(r['iid'], 'tags') or ()) != tuple(r['tags']):
                tree.item(r['iid'], tags=r['tags'])
        return
    sel = tree.selection()
    tree.delete(*old)
    for r in rows:
        tree.insert('', tk.END, iid=r['iid'], values=r['values'], tags=r['tags'])
    keep = [i for i in sel if i in new]
    if keep:
        tree.selection_set(keep)


class _SuspendDialog(tk.Toplevel):
    """ 'For how long?' 1 h / until midnight / until further notice; result: choice or None """

    def __init__(self, master, tr, title):
        super().__init__(master)
        self.transient(master)
        self.title(tr('pl_conf_suspend_title'))
        self.resizable(False, False)
        self.result = None
        self._var = tk.StringVar(self, value=m.SUSPEND_CHOICES[0])
        body = ttk.Frame(self, padding=12)
        body.pack(fill=tk.BOTH, expand=True)
        ttk.Label(body, text=tr('pl_conf_suspend').format(title=title), wraplength=360).pack(anchor=tk.W)
        self.first = None
        for choice in m.SUSPEND_CHOICES:
            radio = ttk.Radiobutton(body, text=tr(f'pl_susp_{choice}'), value=choice, variable=self._var)
            radio.pack(anchor=tk.W, pady=(6, 0))
            self.first = self.first or radio
        foot = ttk.Frame(body)
        foot.pack(fill=tk.X, pady=(12, 0))
        ttk.Button(foot, text=tr('OK'), command=self._ok).pack(side=tk.RIGHT)
        ttk.Button(foot, text=tr('cancel'), command=self.destroy).pack(side=tk.RIGHT, padx=(0, 6))
        self.protocol('WM_DELETE_WINDOW', self.destroy)
        dialog_keys(self, self.first, lambda: self._ok())       # R66 sweep: focus, Enter = OK, Esc = cancel

    def _ok(self):
        self.result = self._var.get()
        self.destroy()

    def ask(self):
        try:
            self.grab_set()
        except tk.TclError:     # not viewable yet (window manager): modal without grab
            pass
        self.wait_window(self)
        return self.result


class _OptionsDialog(tk.Toplevel):
    """ B11 / A25 / U11: the planner options that had no setter (status bar field, skips in the history, history
    file and its size, connect/command entries). Result: the options dict or None. """

    def __init__(self, master, tr, options: dict):
        super().__init__(master)
        self.transient(master)
        self.title(tr('pl_opt_title'))
        self.resizable(False, False)
        self.result = None
        self._vars = {key: tk.BooleanVar(self, value=bool(options.get(key))) for key in m.OPTION_SWITCHES}
        self._kb = tk.StringVar(self, value=str(options.get('history_file_max_kb', 256)))
        body = ttk.Frame(self, padding=12)
        body.pack(fill=tk.BOTH, expand=True)
        self.first = None
        for key in ('status_next', 'log_skips'):
            box = ttk.Checkbutton(body, text=tr(f'pl_opt_{key}'), variable=self._vars[key])
            box.pack(anchor=tk.W, pady=(0, 4))
            self.first = self.first or box
        # R43 gap audit: history in memory (history_max)
        self._hmax = tk.StringVar(self, value=str(options.get('history_max', 500)))
        hrow = ttk.Frame(body)
        hrow.pack(anchor=tk.W, pady=(0, 4))
        ttk.Label(hrow, text=tr('pl_opt_history_max')).pack(side=tk.LEFT)
        self.hmax_box = ttk.Spinbox(hrow, from_=m.OPTION_HISTORY_MAX[0], to=m.OPTION_HISTORY_MAX[1], increment=50,
                                    width=6, textvariable=self._hmax)
        self.hmax_box.pack(side=tk.LEFT, padx=(6, 4))
        ttk.Label(hrow, text=tr('pl_opt_history_max_unit')).pack(side=tk.LEFT)
        ttk.Checkbutton(body, text=tr('pl_opt_history_file'), variable=self._vars['history_file']).pack(
            anchor=tk.W, pady=(0, 4))
        row = ttk.Frame(body)
        row.pack(anchor=tk.W, padx=(24, 0), pady=(0, 8))
        ttk.Label(row, text=tr('pl_opt_history_kb')).pack(side=tk.LEFT)
        self.kb_box = ttk.Spinbox(row, from_=m.OPTION_KB[0], to=m.OPTION_KB[1], increment=16, width=6,
                                  textvariable=self._kb)
        self.kb_box.pack(side=tk.LEFT, padx=(6, 0))
        # L5: catch up a date missed while PoPT was down (needs the history file)
        self._catchup = tk.BooleanVar(self, value=bool(options.get('catchup')))
        self._catchup_min = tk.StringVar(self, value=str(options.get('catchup_max_min', 10)))
        crow = ttk.Frame(body)
        crow.pack(anchor=tk.W, padx=(24, 0), pady=(0, 8))
        self.catchup_box = ttk.Checkbutton(crow, text=tr('pl_opt_catchup'), variable=self._catchup)
        self.catchup_box.pack(side=tk.LEFT)
        self.catchup_spin = ttk.Spinbox(crow, from_=m.OPTION_CATCHUP_MIN[0], to=m.OPTION_CATCHUP_MIN[1], width=5,
                                        textvariable=self._catchup_min)
        self.catchup_spin.pack(side=tk.LEFT, padx=(6, 4))
        ttk.Label(crow, text=tr('pl_opt_catchup_min')).pack(side=tk.LEFT)
        self._vars['history_file'].trace_add('write', lambda *_a: self._update_catchup())
        self._update_catchup()
        # R43 F6: planned radio sends per port at least burst_spread_s apart
        self._spread = tk.StringVar(self, value=str(options.get('burst_spread_s', 0)))
        srow = ttk.Frame(body)
        srow.pack(anchor=tk.W, pady=(0, 8))
        ttk.Label(srow, text=tr('pl_opt_spread')).pack(side=tk.LEFT)
        self.spread_box = ttk.Spinbox(srow, from_=m.OPTION_SPREAD_S[0], to=m.OPTION_SPREAD_S[1], increment=10,
                                      width=5, textvariable=self._spread)
        self.spread_box.pack(side=tk.LEFT, padx=(6, 4))
        ttk.Label(srow, text=tr('pl_opt_spread_unit')).pack(side=tk.LEFT)
        # gap audit r53 (KOORDINATION>GUI-2-66 point 5): refresh of this window (gui_refresh_s)
        self._refresh = tk.StringVar(self, value=str(options.get('gui_refresh_s', 1)))
        rrow = ttk.Frame(body)
        rrow.pack(anchor=tk.W, pady=(0, 8))
        ttk.Label(rrow, text=tr('pl_opt_refresh')).pack(side=tk.LEFT)
        self.refresh_box = ttk.Spinbox(rrow, from_=m.OPTION_REFRESH_S[0], to=m.OPTION_REFRESH_S[1], width=4,
                                       textvariable=self._refresh)
        self.refresh_box.pack(side=tk.LEFT, padx=(6, 4))
        ttk.Label(rrow, text=tr('pl_opt_refresh_unit')).pack(side=tk.LEFT)
        Tooltip(self.refresh_box, tr('pl_opt_refresh_tip'))
        ttk.Separator(body).pack(fill=tk.X, pady=(0, 8))
        ttk.Checkbutton(body, text='⚠ ' + tr('pl_opt_cmd_enabled'), variable=self._vars['cmd_enabled']).pack(
            anchor=tk.W)
        ttk.Label(body, text=tr('pl_opt_cmd_warn'), wraplength=380).pack(anchor=tk.W, padx=(24, 0), pady=(2, 0))
        foot = ttk.Frame(body)
        foot.pack(fill=tk.X, pady=(12, 0))
        ttk.Button(foot, text=tr('OK'), command=self._ok).pack(side=tk.RIGHT)
        ttk.Button(foot, text=tr('cancel'), command=self.destroy).pack(side=tk.RIGHT, padx=(0, 6))
        self.protocol('WM_DELETE_WINDOW', self.destroy)
        dialog_keys(self, self.first, lambda: self._ok())       # R66 sweep: focus, Enter = OK, Esc = cancel

    def _update_catchup(self):
        """ catch up only with the history file (it tells whether a date was missed) """
        state = 'normal' if self._vars['history_file'].get() else 'disabled'
        self.catchup_box.configure(state=state)
        self.catchup_spin.configure(state=state)

    def values(self) -> dict:
        out = {key: bool(var.get()) for key, var in self._vars.items()}
        out['history_file_max_kb'] = self._kb.get()
        out['catchup'] = bool(self._catchup.get())
        out['catchup_max_min'] = self._catchup_min.get()
        out['history_max'] = self._hmax.get()
        out['burst_spread_s'] = self._spread.get()
        out['gui_refresh_s'] = self._refresh.get()
        return out

    def _ok(self):
        self.result = self.values()
        self.destroy()

    def ask(self):
        try:
            self.grab_set()
        except tk.TclError:     # not viewable yet (window manager): modal without grab
            pass
        self.wait_window(self)
        return self.result


NO_PLAN = {'available': False, 'running': False, 'generation': None, 'gui_refresh_s': 1, 'history_max': 0,
           'entries': []}


def command_reason(error: str) -> str:
    """ the planner's reason in the error of a refused sched.* command ('sched_trigger_refused: <reason>') """
    error = str(error or '')
    head, sep, rest = error.partition(': ')
    return rest if sep and head.endswith('_refused') else error


def typed_options(options: dict) -> dict:
    """ the dialog's values for sched.set_options: numbers of the entry fields as int; a text that is no number
    stays text, the core refuses it (nothing changes) """
    out = {}
    for key, value in dict(options).items():
        if isinstance(value, str):
            try:
                value = int(value.strip())
            except ValueError:
                pass
        out[key] = value
    return out


class PlannerWin(PoPTToplevel):

    def __init__(self, root_win):
        super().__init__(root_win, size=(1000, 600), manager_attr='planner_win')
        self.tr = self._getTabStr
        tr = self.tr
        self.title(tr('pl_win_title'))
        self.minsize(760, 440)
        self._gui_root = root_win                                   # ui_access: the main window's UiClient
        self._plan = dict(NO_PLAN)                                  # the last sched.plan answer
        # PRIO 98 (200 ms bar, R67): sched.plan is read every round - the open waits once, later rounds show the
        # last answer and ask again over query_async (gui/guiMain/ui_round.py)
        self._plan_round = self._plan_query()
        self._hist_recs = []                                        # the last sched.history answer
        self._hist_job = 0                                          # its open slow question
        self._hist_again = False                                    # asked again while it was open
        self._gen = None
        self._next = 0.0
        self._entries = {}          # eid -> planner entry of the last refresh
        self._filter = tk.StringVar(self, value='all')
        self._note = tk.StringVar(self, value='')
        self._kind_texts = [m.kind_filter_text(k, tr) for k in m.KIND_FILTERS]
        self._kind = tk.StringVar(self, value=self._kind_texts[0])
        self._show_system = tk.BooleanVar(self, value=False)     # §9.5: system jobs hidden ab Werk
        self._cleared = None                                    # 'clear view' time (§9.4: display only)
        self._ticking = True

        self.tabs = ttk.Notebook(self)                          # B2: tabs 'Plan' and 'Rules'
        self.tabs.pack(fill=tk.BOTH, expand=True, padx=8, pady=(8, 0))
        panes = ttk.Panedwindow(self.tabs, orient=tk.VERTICAL)
        self.tabs.add(panes, text=tr('pl_tab_plan'))
        lang = lambda: 'de' if POPT_CFG.get_guiCFG_language() == 0 else 'en'
        self.rules_tab = RulesTab(self.tabs, tr, api_getter=lambda: RemoteRules(self, lang))   # automation.rules.* (R64)
        self.tabs.add(self.rules_tab, text=tr('pl_tab_rules'))
        top = ttk.Frame(panes)
        bottom = ttk.Frame(panes)
        panes.add(top, weight=3)
        panes.add(bottom, weight=2)

        up_head = ttk.Frame(top)
        up_head.pack(fill=tk.X)
        ttk.Label(up_head, text=tr('pl_upcoming')).pack(side=tk.LEFT)
        ttk.Checkbutton(up_head, text=tr('pl_show_system'), variable=self._show_system,
                        command=self.refresh).pack(side=tk.RIGHT, padx=(12, 0))
        self.kind_box = ttk.Combobox(up_head, textvariable=self._kind, values=self._kind_texts, state='readonly',
                                     width=max(len(t) for t in self._kind_texts) + 2)
        self.kind_box.pack(side=tk.RIGHT)
        self.kind_box.bind('<<ComboboxSelected>>', lambda _e: self.refresh())
        ttk.Label(up_head, text=tr('pl_f_kind')).pack(side=tk.RIGHT, padx=(0, 4))
        self.not_running = ttk.Label(top, text='⚠ ' + tr('pl_not_running'), wraplength=900)
        frame, self.up_tree = _table(top, tr, m.UP_COLUMNS, UP_WIDTHS, 9)
        frame.pack(fill=tk.BOTH, expand=True, pady=(2, 4))
        self._up_frame = frame
        self.up_empty = ttk.Label(top, text=tr('pl_empty_up'), wraplength=700)
        btns = ttk.Frame(top)
        btns.pack(fill=tk.X, pady=(0, 6))
        self.btn_trigger = ttk.Button(btns, text=tr('pl_btn_trigger'), command=self._on_trigger)
        self.btn_suspend = ttk.Button(btns, text=tr('pl_btn_suspend'), command=self._on_suspend)
        self.btn_resume = ttk.Button(btns, text=tr('pl_btn_resume'), command=self._on_resume)
        self.btn_settings = ttk.Button(btns, text=tr('pl_btn_settings'), command=self._on_settings)
        for btn in (self.btn_trigger, self.btn_suspend, self.btn_resume, self.btn_settings):
            btn.pack(side=tk.LEFT, padx=(0, 6))
        ttk.Label(btns, textvariable=self._note).pack(side=tk.LEFT, padx=(8, 0))
        self.up_tree.bind('<<TreeviewSelect>>', lambda _e: self._update_buttons())
        self.up_tree.bind('<Double-1>', lambda _e: self._on_settings())

        head = ttk.Frame(bottom)
        head.pack(fill=tk.X, pady=(6, 2))
        ttk.Label(head, text=tr('pl_history')).pack(side=tk.LEFT)
        ttk.Button(head, text=tr('pl_btn_clear_hist'), command=self._on_clear_history).pack(side=tk.LEFT, padx=(12, 0))
        for value in reversed(m.HISTORY_FILTERS):
            label = tr('pl_f_all') if value == 'all' else m.result_text(value, tr)
            ttk.Radiobutton(head, text=label, value=value, variable=self._filter,
                            command=self._refresh_history).pack(side=tk.RIGHT, padx=(6, 0))
        frame, self.hist_tree = _table(bottom, tr, m.HIST_COLUMNS, HIST_WIDTHS, 7)
        frame.pack(fill=tk.BOTH, expand=True, pady=(0, 4))
        self._hist_frame = frame
        self.hist_empty = ttk.Label(bottom, text=tr('pl_empty_hist'))

        foot = ttk.Frame(self)
        foot.pack(fill=tk.X, padx=8, pady=8)
        ttk.Button(foot, text=tr('close'), command=self.destroy_win).pack(side=tk.RIGHT)
        self.btn_options = ttk.Button(foot, text=tr('pl_btn_options'), command=self._on_options)
        self.btn_options.pack(side=tk.LEFT)

        self._tags()
        self.refresh()

    # ------------------------------------------------------------ data
    def plan(self) -> dict:
        """ the planner's table through the core (sched.plan, R63); NO_PLAN without an answer """
        got = self._plan_round.get()
        return got if isinstance(got, dict) else dict(NO_PLAN)

    def _plan_query(self) -> RoundQuery:
        return RoundQuery(self, 'sched.plan', on_answer=self._plan_answer, ask=lambda: core_query(self, 'sched.plan'))

    def _plan_answer(self, plan):
        """ PRIO 98: a round's answer came - drawn at once when the plan changed (a command's effect) """
        try:
            if isinstance(plan, dict) and plan.get('available') and plan.get('generation') != self._gen \
                    and self.winfo_exists():
                self.refresh(plan)
        except tk.TclError:                 # the window was closed meanwhile
            pass

    def destroy_win(self):
        self._plan_round.close()            # no round answer after the close
        super().destroy_win()

    def ask_history(self, limit: int):
        """ sched.history is slow (up to 5000 rows): asked in the background, the table follows its answer """
        if not self._plan.get('available') or limit < 1:
            self._hist_recs = []
            self._fill_history()
            return
        if self._hist_job:
            self._hist_again = True                             # one question at a time, the newest after it
            return

        def done(ok, _error, result):
            self._hist_job = 0
            if ok and isinstance(result, list):
                self._hist_recs = result
            try:
                self._fill_history()
                if self._hist_again:
                    self._hist_again = False
                    self.ask_history(int(self._plan.get('history_max') or 0))
            except tk.TclError:                                 # the window was closed meanwhile
                pass
        job = core_query_then(self, 'sched.history', done, limit=int(limit))
        self._hist_job = job if job > 0 else 0

    def _tags(self):
        colors = palette(self)
        for tree in (self.up_tree, self.hist_tree):
            for tag, state in TAG_COLOR.items():
                tree.tag_configure(tag, foreground=colors[state])

    # ------------------------------------------------------------ view
    def refresh(self, plan=None):
        self._plan = plan = plan if plan is not None else self.plan()
        available = bool(plan.get('available'))
        now = time.time()
        entries = list(plan.get('entries') or [])
        entries = m.filter_entries(entries, self.kind(), self._show_system.get())
        self._entries = {e['eid']: e for e in entries}
        rows = m.upcoming_rows(entries, now, self.tr, POPT_CFG.get_guiCFG_language())
        fill_keyed(self.up_tree, rows)
        self._show_empty(self.up_empty, self._up_frame, not rows)
        self._ticking = bool(plan.get('running')) if available else False
        self._show_empty(self.not_running, self._up_frame, available and not self._ticking)
        self._refresh_history(now)
        self._update_buttons()
        self._gen = plan.get('generation') if available else None

    def _refresh_history(self, now=None):
        """ the history table: its rows from the last answer at once, then a new answer from the core """
        self._fill_history(now)
        self.ask_history(int(self._plan.get('history_max') or 0))

    def _fill_history(self, now=None):
        now = time.time() if now is None else now
        recs = self._hist_recs
        rows = m.history_rows(recs, now, self.tr, self._filter.get(), self.kind(), self._show_system.get(),
                              self._cleared)
        fill_keyed(self.hist_tree, rows)
        self._show_empty(self.hist_empty, self._hist_frame, not rows and self._filter.get() == 'all')

    def kind(self) -> str:
        try:
            return m.KIND_FILTERS[self._kind_texts.index(self._kind.get())]
        except ValueError:
            return 'all'

    def _on_clear_history(self):
        """ §9.4: only the view; the planner keeps its history (file, CLI) """
        recs = self._hist_recs[:1]                                  # the newest record of the last answer
        self._cleared = recs[0]['ts'] if recs else time.time()
        self._refresh_history()

    @staticmethod
    def _show_empty(label, table_frame, empty: bool):
        """ the hint for an empty table, above it """
        packed = bool(label.winfo_manager())
        if empty and not packed:
            label.pack(anchor=tk.W, pady=(0, 4), before=table_frame)
        elif not empty and packed:
            label.pack_forget()

    def show_entry(self, eid: str) -> bool:
        """ S4e: select and show the entry eid (status bar click); clears a kind filter or shows system jobs
        if they hide it. False if the planner has no such entry. """
        if not eid:
            return False
        if eid not in self._entries:
            self._kind.set(self._kind_texts[0])
            if m.is_system({'eid': eid}):
                self._show_system.set(True)
            self.refresh()
        if eid not in self._entries:
            return False
        self.up_tree.selection_set(eid)
        self.up_tree.see(eid)
        self._update_buttons()
        return True

    def selected(self):
        sel = self.up_tree.selection()
        return self._entries.get(sel[0]) if sel else None

    def _update_buttons(self):
        entry = self.selected()
        run = self._ticking
        for btn, ok in ((self.btn_trigger, run and m.can_trigger(entry)),
                        (self.btn_suspend, run and m.can_suspend(entry)),
                        (self.btn_resume, run and m.can_resume(entry)),
                        (self.btn_settings, m.source_settings(entry) is not None and self._manager() is not None)):
            btn.state(['!disabled'] if ok else ['disabled'])

    def _manager(self):
        manager = getattr(self._root_win, 'toplevel_manager', None)
        return manager if hasattr(manager, 'open_settings_window') else None

    def _on_settings(self):
        """ the settings dialog of the entry's source, on its tab (S4d; nothing is changed here) """
        target, manager = m.source_settings(self.selected()), self._manager()
        if target is None or manager is None:
            return
        win_key, tab_key = target
        manager.open_settings_window(win_key)
        for win in manager.get_settings_windows():
            if type(win).__name__ == m.SETTINGS_CLASS.get(win_key) and hasattr(win, 'show_tab'):
                win.show_tab(tab_key)
                break

    # ------------------------------------------------------------ commands (core/ui_port sched.*, R63)
    def _command(self, name: str, **args):
        """ a sched.* command; its job_done sets the status line and refreshes the tables """
        def done(ok, error):
            self._note.set(m.command_note(bool(ok), command_reason(error), self.tr))
            self.refresh()
        job, why = core_call_then_try(self, name, done, **args)
        if not job:
            self._note.set(m.command_note(False, command_reason(why or 'no connection to the core'), self.tr))

    def _on_options(self):
        """ B11 / A25 / U11: local planner options; saved into planner_cfg and applied at once """
        cfg = mirror_of(self).get_planner_cfg()
        options = _OptionsDialog(self, self.tr, m.options_from_cfg(cfg)).ask()
        if options is None:
            return
        self.save_options(options)

    def save_options(self, options: dict):
        """ sched.set_options: set, saved and applied in the core in one step (nothing changes on a bad value) """
        self._command('sched.set_options', options=typed_options(options))

    def _on_trigger(self):
        entry = self.selected()
        if not m.can_trigger(entry) or not self._plan.get('available'):
            return
        if messagebox.askokcancel(self.tr('pl_conf_trigger_title'), m.trigger_question(entry, self.tr),
                                  parent=self, icon=messagebox.WARNING):
            self._command('sched.trigger', eid=str(entry['eid']))

    def _on_suspend(self):
        entry = self.selected()
        if not m.can_suspend(entry) or not self._plan.get('available'):
            return
        choice = _SuspendDialog(self, self.tr, entry.get('title') or entry['eid']).ask()
        if choice:
            until = m.suspend_until(choice)
            self._command('sched.suspend', eid=str(entry['eid']), until=float(until or 0.0))

    def _on_resume(self):
        entry = self.selected()
        if m.can_resume(entry) and self._plan.get('available'):
            self._command('sched.resume', eid=str(entry['eid']))

    # ------------------------------------------------------------ tasker (1 s, ToplevelManager)
    def tasker(self) -> bool:
        try:
            if not self.winfo_viewable():
                return False
        except tk.TclError:
            return False
        plan = self.plan()
        if not plan.get('available'):
            return False
        now = time.time()
        if plan.get('generation') == self._gen and now < self._next:
            return False
        self._next = now + float(plan.get('gui_refresh_s') or 1)
        self.refresh(plan)
        return True
