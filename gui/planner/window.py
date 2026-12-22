"""
Window "Planner" (PRIO 69, step S4; sketch DEV-Scheduler/berichte/SKIZZE_SCHEDULER.md §5.1).

Top: the next runs of every planner entry (beacons, APRS beacons, forward, AutoMail; jobs and rules display
only), buttons 'run now…' / 'suspend…' / 'resume' with a confirmation. Bottom: the history with a result
filter. Reads only copies (planner.upcoming()/history()), refreshes in tasker() when the planner's generation
changes or every gui_refresh_s (the 'in …' column), only while visible. Commands go through the planner's
queue (never blocks the Tk thread). Rows and texts come from gui/planner/model.py. Only the two tables scroll.
"""
import time
import tkinter as tk
from tkinter import messagebox, ttk

from gui.guiToplevelBase import PoPTToplevel
from gui.planner import model as m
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
        for choice in m.SUSPEND_CHOICES:
            ttk.Radiobutton(body, text=tr(f'pl_susp_{choice}'), value=choice, variable=self._var).pack(
                anchor=tk.W, pady=(6, 0))
        foot = ttk.Frame(body)
        foot.pack(fill=tk.X, pady=(12, 0))
        ttk.Button(foot, text=tr('OK'), command=self._ok).pack(side=tk.RIGHT)
        ttk.Button(foot, text=tr('cancel'), command=self.destroy).pack(side=tk.RIGHT, padx=(0, 6))
        self.protocol('WM_DELETE_WINDOW', self.destroy)
        self.bind('<Escape>', lambda _e: self.destroy())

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


class PlannerWin(PoPTToplevel):

    def __init__(self, root_win):
        super().__init__(root_win, size=(1000, 600), manager_attr='planner_win')
        self.tr = self._getTabStr
        tr = self.tr
        self.title(tr('pl_win_title'))
        self.minsize(760, 440)
        self._ph = root_win.get_PH_mainGUI() if hasattr(root_win, 'get_PH_mainGUI') else None
        self._gen = None
        self._next = 0.0
        self._entries = {}          # eid -> planner entry of the last refresh
        self._filter = tk.StringVar(self, value='all')
        self._note = tk.StringVar(self, value='')

        panes = ttk.Panedwindow(self, orient=tk.VERTICAL)
        panes.pack(fill=tk.BOTH, expand=True, padx=8, pady=(8, 0))
        top = ttk.Frame(panes)
        bottom = ttk.Frame(panes)
        panes.add(top, weight=3)
        panes.add(bottom, weight=2)

        ttk.Label(top, text=tr('pl_upcoming')).pack(anchor=tk.W)
        frame, self.up_tree = _table(top, tr, m.UP_COLUMNS, UP_WIDTHS, 9)
        frame.pack(fill=tk.BOTH, expand=True, pady=(2, 4))
        self._up_frame = frame
        self.up_empty = ttk.Label(top, text=tr('pl_empty_up'), wraplength=700)
        btns = ttk.Frame(top)
        btns.pack(fill=tk.X, pady=(0, 6))
        self.btn_trigger = ttk.Button(btns, text=tr('pl_btn_trigger'), command=self._on_trigger)
        self.btn_suspend = ttk.Button(btns, text=tr('pl_btn_suspend'), command=self._on_suspend)
        self.btn_resume = ttk.Button(btns, text=tr('pl_btn_resume'), command=self._on_resume)
        for btn in (self.btn_trigger, self.btn_suspend, self.btn_resume):
            btn.pack(side=tk.LEFT, padx=(0, 6))
        ttk.Label(btns, textvariable=self._note).pack(side=tk.LEFT, padx=(8, 0))
        self.up_tree.bind('<<TreeviewSelect>>', lambda _e: self._update_buttons())

        head = ttk.Frame(bottom)
        head.pack(fill=tk.X, pady=(6, 2))
        ttk.Label(head, text=tr('pl_history')).pack(side=tk.LEFT)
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

        self._tags()
        self.refresh()

    # ------------------------------------------------------------ data
    def planner(self):
        tasker = getattr(self._ph, 'get_scheduled_tasker', lambda: None)() if self._ph is not None else None
        get = getattr(tasker, 'get_planner', None)
        return get() if callable(get) else None

    def _tags(self):
        colors = palette(self)
        for tree in (self.up_tree, self.hist_tree):
            for tag, state in TAG_COLOR.items():
                tree.tag_configure(tag, foreground=colors[state])

    # ------------------------------------------------------------ view
    def refresh(self):
        pl = self.planner()
        now = time.time()
        entries = pl.upcoming(200, include_disabled=True, now=now) if pl is not None else []
        self._entries = {e['eid']: e for e in entries}
        rows = m.upcoming_rows(entries, now, self.tr)
        fill_keyed(self.up_tree, rows)
        self._show_empty(self.up_empty, self._up_frame, not rows)
        self._refresh_history(pl, now)
        self._update_buttons()
        self._gen = pl.generation() if pl is not None else None

    def _refresh_history(self, pl=None, now=None):
        pl = pl if pl is not None else self.planner()
        now = time.time() if now is None else now
        recs = pl.history(pl.cfg()['history_max']) if pl is not None else []
        rows = m.history_rows(recs, now, self.tr, self._filter.get())
        fill_keyed(self.hist_tree, rows)
        self._show_empty(self.hist_empty, self._hist_frame, not recs)

    @staticmethod
    def _show_empty(label, table_frame, empty: bool):
        """ the hint for an empty table, above it """
        packed = bool(label.winfo_manager())
        if empty and not packed:
            label.pack(anchor=tk.W, pady=(0, 4), before=table_frame)
        elif not empty and packed:
            label.pack_forget()

    def selected(self):
        sel = self.up_tree.selection()
        return self._entries.get(sel[0]) if sel else None

    def _update_buttons(self):
        entry = self.selected()
        for btn, ok in ((self.btn_trigger, m.can_trigger(entry)), (self.btn_suspend, m.can_suspend(entry)),
                        (self.btn_resume, m.can_resume(entry))):
            btn.state(['!disabled'] if ok else ['disabled'])

    # ------------------------------------------------------------ commands (through the planner queue)
    def _command(self, fnc, *args):
        try:
            accepted, reason = fnc(*args)
        except Exception as ex:     # noqa: BLE001 - shown, the window stays
            accepted, reason = False, f'exception: {ex!r}'
        self._note.set(m.command_note(accepted, reason, self.tr))
        self.refresh()

    def _on_trigger(self):
        entry, pl = self.selected(), self.planner()
        if not m.can_trigger(entry) or pl is None:
            return
        if messagebox.askokcancel(self.tr('pl_conf_trigger_title'), m.trigger_question(entry, self.tr),
                                  parent=self, icon=messagebox.WARNING):
            self._command(pl.trigger_now, entry['eid'], 'gui')

    def _on_suspend(self):
        entry, pl = self.selected(), self.planner()
        if not m.can_suspend(entry) or pl is None:
            return
        choice = _SuspendDialog(self, self.tr, entry.get('title') or entry['eid']).ask()
        if choice:
            self._command(pl.suspend, entry['eid'], m.suspend_until(choice), 'gui')

    def _on_resume(self):
        entry, pl = self.selected(), self.planner()
        if m.can_resume(entry) and pl is not None:
            self._command(pl.resume, entry['eid'], 'gui')

    # ------------------------------------------------------------ tasker (1 s, ToplevelManager)
    def tasker(self) -> bool:
        try:
            if not self.winfo_viewable():
                return False
        except tk.TclError:
            return False
        pl = self.planner()
        if pl is None:
            return False
        now = time.time()
        gen = pl.generation()
        if gen == self._gen and now < self._next:
            return False
        self._next = now + pl.cfg()['gui_refresh_s']
        self.refresh()
        return True
