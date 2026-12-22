""" Converse window (CONVERSE>KOORDINATION-56): host links, destinations, users and channels,
statistics, protocol trace. Menu 'Network' (DEV-GUI), ToplevelManager.open_converse_win().

Everything from the core is read by model.Poller in a thread of its own; actions (reconnect,
disconnect, restart, trace on/off) run in short daemon threads too: the Tk thread takes no core lock.
The trace holds user texts: only while the window is open and the sysop switched it on (off by
default, independent of the 'trace' setting), memory only, emptied on close.
"""
import threading
import tkinter as tk
from tkinter import ttk, messagebox

from gui.converse_win import model
from gui.gui_classes.guiCL_row_menu import RowMenu, open_userdb, station_monitor_entry
from gui.guiToplevelBase import PoPTToplevel

REFRESH_MS = 2000
TRACE_MS   = 500

LINK_COLS  = (('cv_name', 90), ('cv_call', 90), ('cv_mode', 120), ('cw_col_state', 150), ('cw_col_since', 60),
              ('cw_col_tries', 80), ('cw_col_ping', 95), ('cw_col_lines', 90), ('cw_col_bytes', 120),
              ('cw_col_dropped', 70), ('cw_col_users', 60), ('cw_col_reason', 200))
HIST_COLS  = (('cw_col_time', 80), ('cw_col_event', 160), ('cw_col_reason', 220))
COND_COLS  = (('cw_col_since', 80), ('cw_col_problem', 380))
DEST_COLS  = (('cw_col_dest', 120), ('cw_col_via', 120), ('cw_col_rtt', 120), ('cw_col_rev', 120))
REM_COLS   = (('cv_name', 120), ('cw_col_host', 120), ('cw_col_channels', 160), ('cw_col_via', 120),
              ('cw_col_away', 70))
USER_COLS  = (('cv_call', 100), ('cw_col_nick', 120), ('cw_col_channels', 160), ('cw_col_idle', 70),
              ('cw_col_away', 70), ('cw_col_lines', 90), ('cw_col_dropped', 70))
CHAN_COLS  = (('cw_col_number', 70), ('cw_col_flags', 80), ('cw_col_members', 90), ('cw_col_topic', 200))
STAT_COLS  = (('cw_col_value_of', 260), ('cw_col_value', 200))


class ConverseWin(PoPTToplevel):

    def __init__(self, root_win, source=None, start=None):
        """ source: callable -> model.collect() picture (tests); start(target): how the poller runs
        a read (tests: at once; default: a daemon thread) """
        tr = root_win_tr()
        super().__init__(root_win, title=tr('cw_title'), size=(1180, 680), manager_attr='converse_win')
        self.minsize(760, 440)
        self._tr = tr
        self._ph = root_win.get_PH_mainGUI() if hasattr(root_win, 'get_PH_mainGUI') else None
        self._root_win = root_win
        self._poller = model.Poller(source or (lambda: model.collect(self._conv())), start=start)
        self._data = None
        self._selected = ''
        self._result = None             # (name, ok, text) of the last action, from its thread
        self._trace = model.TraceBuffer()
        self._trace_shown = 0
        self._trace_sub = None          # engine the trace is subscribed at
        self._trace_lock = threading.Lock()     # subscribe/unsubscribe threads one after the other
        self._after_id = None
        self._trace_after = None
        self._closed = False
        self._build()
        self._row_menus = self._call_menus()
        self._after_id = self.after(50, self._refresh)

    ##########################################################
    def _conv(self):
        get = getattr(self._ph, 'get_loConverse', None)
        return get() if callable(get) else None

    def _build(self):
        tr = self._tr
        self._nb = ttk.Notebook(self)
        self._nb.pack(fill='both', expand=True, padx=4, pady=4)
        self._nb.add(self._build_links(), text=tr('cw_tab_links'))
        self._nb.add(self._build_dests(), text=tr('cw_tab_dests'))
        self._nb.add(self._build_users(), text=tr('cw_tab_users'))
        self._nb.add(self._build_stats(), text=tr('cw_tab_stats'))
        self._nb.add(self._build_trace(), text=tr('cw_tab_trace'))
        self._state = ttk.Label(self, anchor='w')
        self._state.pack(fill='x', padx=6, pady=(0, 4))

    def _call_menus(self) -> list:
        """ PRIO 67 stage 2: host links and local users get 'open in user DB' and 'station monitor' on the
        call; copy cell / row(s) come from the base menu. Nothing that sends or disconnects (N5). """
        root = self._root_win
        entries = [('action', 'rm_open_userdb', lambda call: open_userdb(root, call), 'cv_call'),
                   station_monitor_entry(root, 'cv_call')]
        return [RowMenu(frame.tree, entries, self._tr) for frame in (self._links, self._users)]

    def _table(self, parent, cols, height=6, title_key=''):
        frame = ttk.Frame(parent)
        if title_key:
            label = ttk.Label(frame, text=self._tr(title_key))
            label.pack(anchor='w')
            frame.title_label = label
        tree = ttk.Treeview(frame, columns=[k for k, _w in cols], show='headings', height=height,
                            selectmode='browse')
        for key, width in cols:
            tree.heading(key, text=self._tr(key), anchor='w')
            tree.column(key, width=width, minwidth=40, anchor='w', stretch=True)
        bar = ttk.Scrollbar(frame, orient='vertical', command=tree.yview)
        tree.configure(yscrollcommand=bar.set)
        bar.pack(side='right', fill='y')
        tree.pack(side='left', fill='both', expand=True)
        frame.tree = tree
        return frame

    def _build_links(self):
        tr = self._tr
        tab = ttk.Frame(self._nb)
        pane = ttk.Panedwindow(tab, orient='vertical')
        pane.pack(fill='both', expand=True)
        top = ttk.Frame(pane)
        self._links = self._table(top, LINK_COLS, height=7)
        self._links.pack(fill='both', expand=True)
        self._links.tree.bind('<<TreeviewSelect>>', self._on_select)
        buttons = ttk.Frame(top)
        buttons.pack(fill='x', pady=(4, 2))
        ttk.Button(buttons, text=tr('cw_reconnect'), command=self._reconnect).pack(side='left')
        ttk.Button(buttons, text=tr('cw_disconnect'), command=self._disconnect).pack(side='left', padx=4)
        ttk.Button(buttons, text=tr('cw_restart'), command=self._restart).pack(side='left', padx=(12, 0))
        self._action = ttk.Label(buttons, anchor='w')
        self._action.pack(side='left', padx=12, fill='x', expand=True)
        pane.add(top, weight=3)
        bottom = ttk.Frame(pane)
        self._history = self._table(bottom, HIST_COLS, height=6, title_key='cw_history')
        self._history.pack(side='left', fill='both', expand=True, padx=(0, 4))
        self._conds = self._table(bottom, COND_COLS, height=6, title_key='cw_problems')
        self._conds.pack(side='left', fill='both', expand=True)
        pane.add(bottom, weight=2)
        return tab

    def _build_dests(self):
        tab = ttk.Frame(self._nb)
        self._dests = self._table(tab, DEST_COLS, height=8, title_key='cw_dests')
        self._dests.pack(fill='both', expand=True)
        self._remote = self._table(tab, REM_COLS, height=8, title_key='cw_remote')
        self._remote.pack(fill='both', expand=True, pady=(6, 0))
        return tab

    def _build_users(self):
        tab = ttk.Frame(self._nb)
        self._users = self._table(tab, USER_COLS, height=8, title_key='cw_local_users')
        self._users.pack(fill='both', expand=True)
        self._chans = self._table(tab, CHAN_COLS, height=8, title_key='cw_channels')
        self._chans.pack(fill='both', expand=True, pady=(6, 0))
        return tab

    def _build_stats(self):
        tab = ttk.Frame(self._nb)
        self._stats = self._table(tab, STAT_COLS, height=14)
        self._stats.pack(fill='both', expand=True)
        return tab

    def _build_trace(self):
        tr = self._tr
        tab = ttk.Frame(self._nb)
        row = ttk.Frame(tab)
        row.pack(fill='x')
        self._trace_on = tk.BooleanVar(value=False)
        ttk.Checkbutton(row, text=tr('cw_trace_on'), variable=self._trace_on,
                        command=self._trace_switch).pack(side='left')
        ttk.Label(row, text=tr('cw_trace_link')).pack(side='left', padx=(16, 4))
        self._trace_link = ttk.Combobox(row, state='readonly', width=14, values=[tr('cw_trace_all')])
        self._trace_link.current(0)
        self._trace_link.bind('<<ComboboxSelected>>', lambda _e: self._trace_redraw())
        self._trace_link.pack(side='left')
        self._trace_pause = tk.BooleanVar(value=False)
        ttk.Checkbutton(row, text=tr('cw_trace_pause'), variable=self._trace_pause,
                        command=self._trace_redraw).pack(side='left', padx=(16, 0))
        ttk.Button(row, text=tr('cw_trace_clear'), command=self._trace_clear).pack(side='left', padx=(16, 0))
        ttk.Label(tab, text=tr('cw_trace_hint'), anchor='w', wraplength=1000,
                  justify='left').pack(fill='x', pady=(4, 4))
        box = ttk.Frame(tab)
        box.pack(fill='both', expand=True)
        self._trace_text = tk.Text(box, height=20, wrap='none', state='disabled')
        bar = ttk.Scrollbar(box, orient='vertical', command=self._trace_text.yview)
        self._trace_text.configure(yscrollcommand=bar.set)
        bar.pack(side='right', fill='y')
        self._trace_text.pack(side='left', fill='both', expand=True)
        return tab

    ##########################################################
    # Refresh
    @staticmethod
    def _fill(tree, rows):
        """ Rows keyed by their first cell; the selection stays """
        keep = tree.selection()
        tree.delete(*tree.get_children())
        for i, row in enumerate(rows):
            iid = f'{i}:{row[0]}'
            tree.insert('', 'end', iid=iid, values=row)
        for iid in keep:
            if tree.exists(iid):
                tree.selection_set(iid)

    def _refresh(self):
        self._after_id = None
        if self._closed:
            return
        try:
            self._data = self._poller.get()
            self._show()
        except tk.TclError:
            return
        self._after_id = self.after(REFRESH_MS, self._refresh)

    def _show(self):
        tr, data = self._tr, self._data
        self._state.configure(text='' if data else tr('cw_no_converse'))
        rows = model.link_rows(data, tr)
        names = [r[0] for r in rows]
        if self._selected not in names:
            self._selected = names[0] if names else ''
        tree = self._links.tree
        tree.delete(*tree.get_children())
        for row in rows:
            tree.insert('', 'end', iid=row[0], values=row)
        if self._selected:
            tree.selection_set(self._selected)
        self._show_history()
        self._fill(self._conds.tree, model.condition_rows(data, tr) or [('', tr('cw_no_problems'))])
        self._fill(self._dests.tree, model.dest_rows(data, tr))
        self._fill(self._remote.tree, model.remote_rows(data))
        self._fill(self._users.tree, model.user_rows(data))
        self._fill(self._chans.tree, model.channel_rows(data))
        self._fill(self._stats.tree, model.stat_rows(data, tr))
        if self._result is not None:
            name, ok, text = self._result
            self._result = None
            self._action.configure(text=model.result_text(name, ok, text, tr))

    def _show_history(self):
        self._history.title_label.configure(text=self._tr('cw_history').format(self._selected or '-'))
        self._fill(self._history.tree, model.history_rows(self._data, self._selected, self._tr))

    def _on_select(self, _event=None):
        sel = self._links.tree.selection()
        if sel and sel[0] != self._selected:
            self._selected = sel[0]
            self._show_history()

    ##########################################################
    # Actions (short threads: they take core locks)
    def _run(self, name, fnc, *args):
        conv = self._conv()
        if conv is None:
            self._action.configure(text=self._tr('cw_no_converse'))
            return

        def work():
            try:
                ok, text = getattr(conv, fnc)(*args)
            except Exception as ex:
                ok, text = False, str(ex)
            self._result = (name, ok, text)
        threading.Thread(target=work, name='PoPT-ConverseWin-Action', daemon=True).start()
        self._poll_result()

    def _poll_result(self, tries=20):
        """ Show the answer soon, not only at the next refresh """
        if self._closed:
            return
        if self._result is None and tries:
            self.after(100, self._poll_result, tries - 1)
            return
        try:
            self._data = self._poller.get()
            self._show()
        except tk.TclError:
            pass            # window closed in between

    def _partner(self) -> str:
        if not self._selected:
            self._action.configure(text=self._tr('cw_select_partner'))
        return self._selected

    def _reconnect(self):
        name = self._partner()
        if name:
            self._run(name, 'reconnect_link', name)

    def _disconnect(self):
        name = self._partner()
        if name and messagebox.askyesno(self._tr('cw_disconnect'), self._tr('cw_disconnect_ask').format(name),
                                        parent=self):
            self._run(name, 'disconnect_link', name)

    def _restart(self):
        self._run('', 'restart_links')

    ##########################################################
    # Trace
    def _trace_switch(self):
        on = self._trace_on.get()
        conv = self._conv()
        engine = getattr(conv, 'engine', None)
        old, cb = self._trace_sub, self._trace.add

        def work():
            with self._trace_lock:
                if old is not None:
                    old.trace_unsubscribe(cb)
                if on and engine is not None:
                    engine.trace_subscribe(cb)
        self._trace_sub = engine if on and engine is not None else None
        threading.Thread(target=work, name='PoPT-ConverseWin-Trace', daemon=True).start()
        if on and self._trace_after is None:
            self._trace_after = self.after(TRACE_MS, self._trace_tick)

    def _trace_filter(self) -> str:
        i = self._trace_link.current()
        return '' if i <= 0 else self._trace_link.get()

    def _trace_tick(self):
        self._trace_after = None
        if self._closed:
            return
        try:
            links = [self._tr('cw_trace_all')] + self._trace.links()
            if list(self._trace_link.cget('values')) != links:
                self._trace_link.configure(values=links)
            if not self._trace_pause.get():
                self._trace_append(self._trace.lines(self._trace_shown, self._trace_filter()))
        except tk.TclError:
            return
        if self._trace_on.get():
            self._trace_after = self.after(TRACE_MS, self._trace_tick)

    def _trace_append(self, entries):
        if not entries:
            return
        self._trace_shown = entries[-1][0]
        text = self._trace_text
        at_end = text.yview()[1] >= 0.999
        text.configure(state='normal')
        text.insert('end', ''.join(model.TraceBuffer.text(e) + '\n' for e in entries))
        over = int(text.index('end-1c').split('.')[0]) - model.TRACE_MAX
        if over > 0:
            text.delete('1.0', f'{over + 1}.0')
        text.configure(state='disabled')
        if at_end:
            text.see('end')

    def _trace_redraw(self):
        """ Filter changed or pause off: draw the kept lines anew """
        text = self._trace_text
        text.configure(state='normal')
        text.delete('1.0', 'end')
        text.configure(state='disabled')
        self._trace_shown = 0
        if not self._trace_pause.get():
            self._trace_append(self._trace.lines(0, self._trace_filter()))

    def _trace_clear(self):
        self._trace.clear()
        self._trace_redraw()

    ##########################################################
    def destroy_win(self):
        self._closed = True
        for aid in (self._after_id, self._trace_after):
            if aid is not None:
                try:
                    self.after_cancel(aid)
                except tk.TclError:
                    pass    # already run or window gone
        self._after_id = self._trace_after = None
        sub, cb = self._trace_sub, self._trace.add
        self._trace_sub = None
        if sub is not None:
            def work():
                with self._trace_lock:
                    sub.trace_unsubscribe(cb)
            threading.Thread(target=work, name='PoPT-ConverseWin-Trace', daemon=True).start()
        self._trace.clear()             # user texts: never kept after the window
        super().destroy_win()


def root_win_tr():
    from cfg.popt_config import POPT_CFG
    from fnc.str_fnc import get_strTab
    return lambda k: get_strTab(k, POPT_CFG.get_guiCFG_language())
