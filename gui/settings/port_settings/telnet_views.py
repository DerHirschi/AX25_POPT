"""
Port settings, telnet port: tabs "Sessions" and "Access log" (T5.3).

Sessions: port.get_telnet_sessions() (snapshot, no lock), refreshed every 2 s.
Access log: the core's telnet.access_log (core/telnet_ui_port.py, CONFIG-95 F3): the live list of the running
port, asked again every 5 s while the tab is visible, or "Load from file" (the files of FILE_DAYS days); the
answers come in the Tk thread (core_link.query_then). Hosts come masked, a filter on an IP works in the core.
Both tables are bounded (LIVE_ROWS / FILE_ROWS, and the size of one answer).
"""
import tkinter as tk
from tkinter import ttk

from gui.settings import core_link
from gui.settings.port_settings import model
from gui.settings.port_settings.common import show_state, state_color

SESSION_MS = 2000
LOG_MS = 5000
LIVE_ROWS = 1000
FILE_ROWS = 5000
FILE_DAYS = 30


class _View:
    def __init__(self, parent):
        self.frame = ttk.Frame(parent, padding=(8, 8))
        self._after = None
        self._alive = True
        self._visible = False

    def _schedule(self, ms, func):
        if self._alive:
            try:
                self._after = self.frame.after(ms, func)
            except tk.TclError:
                self._alive = False

    def set_visible(self, visible: bool):
        self._visible = bool(visible)

    def stop(self):
        self._alive = False
        if self._after is not None:
            try:
                self.frame.after_cancel(self._after)
            except tk.TclError:
                pass
            self._after = None


def _tree(parent, columns, widths):
    frame = ttk.Frame(parent)
    frame.columnconfigure(0, weight=1)
    frame.rowconfigure(0, weight=1)
    tree = ttk.Treeview(frame, columns=[c for c, _t in columns], show='headings', height=10)
    for (col, text), width in zip(columns, widths):
        tree.heading(col, text=text, anchor='w')
        tree.column(col, width=width, minwidth=40, anchor='w', stretch=col == columns[-1][0])
    scroll = ttk.Scrollbar(frame, orient='vertical', command=tree.yview)
    tree.configure(yscrollcommand=scroll.set)
    tree.grid(row=0, column=0, sticky='nsew')
    scroll.grid(row=0, column=1, sticky='ns')
    return frame, tree


class TelnetSessionsView(_View):
    def __init__(self, parent, get, port_getter, on_count):
        super().__init__(parent)
        self._get = get
        self._port_getter = port_getter
        self._on_count = on_count
        self.count = 0
        self.frame.columnconfigure(0, weight=1)
        self.frame.rowconfigure(1, weight=1)
        self._info = ttk.Label(self.frame, anchor='w', wraplength=900, justify='left')
        self._info.grid(row=0, column=0, sticky='we', pady=(0, 6))
        columns = [('call', get('tn_col_call')), ('ip', get('tn_col_ip')), ('since', get('tn_col_since')),
                   ('dur', get('tn_col_dur')), ('rx', get('tn_col_rx')), ('tx', get('tn_col_tx'))]
        box, self._tree = _tree(self.frame, columns, (120, 170, 100, 100, 150, 150))
        box.grid(row=1, column=0, sticky='nsew')
        self._refresh()

    def _refresh(self):
        if not self._alive:
            return
        port = self._port_getter()
        running = bool(port is not None and getattr(port, 'device_is_running', False)
                       and hasattr(port, 'get_telnet_sessions'))
        sessions = port.get_telnet_sessions() if running else []
        rows = model.session_rows(sessions)
        self._tree.delete(*self._tree.get_children())
        for row in rows:
            self._tree.insert('', 'end', values=row)
        if not running:
            show_state(self._info, 'down', self._get('tn_sess_not_running'))
        elif not rows:
            show_state(self._info, 'off', self._get('tn_sess_empty'))
        else:
            show_state(self._info, 'up', self._get('tn_sess_count').format(len(rows)))
        self.count = len(rows)
        self._on_count(self.count)
        self._schedule(SESSION_MS, self._refresh)


class TelnetLogView(_View):
    def __init__(self, parent, get, port_getter, port_id: int, win=None):
        super().__init__(parent)
        self._get = get
        self._port_getter = port_getter
        self._port_id = port_id
        self._win = win                 # the port tab: its main window's client asks the core
        self._from_file = False         # the shown entries come from the files (else the live list)
        self._loading = False           # a telnet.access_log is on its way
        self._entries = []
        self._running = False
        self._no_core = False
        self.frame.columnconfigure(0, weight=1)
        self.frame.rowconfigure(2, weight=1)

        bar = ttk.Frame(self.frame)
        bar.grid(row=0, column=0, sticky='we', pady=(0, 6))
        bar.columnconfigure(6, weight=1)
        ttk.Label(bar, text=get('tn_log_filter')).grid(row=0, column=0, sticky='w')
        self._filter = tk.StringVar(self.frame)
        entry = ttk.Entry(bar, textvariable=self._filter, width=16)
        entry.grid(row=0, column=1, sticky='w', padx=(6, 12))
        entry.bind('<Return>', lambda _e=None: self._show())
        self._fail_only = tk.BooleanVar(self.frame, value=False)
        ttk.Checkbutton(bar, text=get('tn_log_fail_only'), variable=self._fail_only, command=self._show
                        ).grid(row=0, column=2, sticky='w', padx=(0, 12))
        # buttons in a line of their own: in one line with the filter the bar was up to 36 px too wide at
        # 1280x720 with the themes and +10 % font (RU/NL/DE, GUI-2>TELNET-1)
        buttons = ttk.Frame(bar)
        buttons.grid(row=1, column=0, columnspan=7, sticky='w', pady=(4, 0))
        ttk.Button(buttons, text=get('tn_log_refresh'), command=self._show_live).pack(side=tk.LEFT, padx=(0, 6))
        self._load_btn = ttk.Button(buttons, text=get('tn_log_load').format(FILE_DAYS), command=self._load_file)
        self._load_btn.pack(side=tk.LEFT)
        self._info = ttk.Label(self.frame, anchor='w')
        self._info.grid(row=1, column=0, sticky='we', pady=(0, 4))

        columns = [('time', get('tn_col_time')), ('event', get('tn_col_event')), ('call', get('tn_col_call')),
                   ('ip', get('tn_col_ip')), ('detail', get('tn_col_detail'))]
        box, self._tree = _tree(self.frame, columns, (140, 160, 100, 140, 300))
        box.grid(row=2, column=0, sticky='nsew')
        for tag in ('up', 'down', 'off'):
            self._tree.tag_configure(tag, foreground=state_color(self._tree, tag))
        self._show()
        self._tick()

    # ------------------------------------------------------------------ data (core: telnet.access_log)
    def _kinds(self):
        return model.FAIL_KINDS if self._fail_only.get() else None

    def _show_live(self):
        self._from_file = False
        self._show()

    def _show(self):
        """ ask the core for the entries as filter and source stand; the answer redraws the table """
        if not self._alive or self._loading:
            return
        days = FILE_DAYS if self._from_file else 0
        job = core_link.query_then(self._win, 'telnet.access_log', self._answer, port_id=int(self._port_id),
                                   match=self._filter.get().strip()[:64], fail_only=bool(self._fail_only.get()),
                                   days=days)
        self._no_core = not job
        if job and job != -1:
            self._loading = True
            if self._from_file:
                self._load_btn.configure(state='disabled')
        self._render()

    def _answer(self, ok, error, answer):
        self._loading = False
        if not self._alive:
            return
        if ok and isinstance(answer, dict):
            self._entries = [e for e in answer.get('entries') or [] if isinstance(e, dict)]
            self._running = bool(answer.get('running'))
        else:
            self._entries, self._running = [], False
        try:
            self._load_btn.configure(state='normal')
        except tk.TclError:
            self._alive = False
            return
        self._render()

    def _render(self):
        if not self._alive:
            return
        try:
            self._render_once()
        except tk.TclError:
            self._alive = False

    def _render_once(self):
        rows = model.log_rows(self._get, self._entries, FILE_ROWS if self._from_file else LIVE_ROWS)
        self._tree.delete(*self._tree.get_children())
        for row in rows:
            self._tree.insert('', 'end', values=row[:5], tags=(row[5],))
        if self._loading and self._from_file:
            show_state(self._info, 'wait', self._get('tn_log_loading'))
        elif self._no_core or (not rows and not self._from_file and not self._running):
            show_state(self._info, 'off', self._get('tn_log_not_running'))
        elif not rows:
            show_state(self._info, 'off', self._get('tn_log_empty'))
        else:
            key = 'tn_log_count_file' if self._from_file else 'tn_log_count'
            show_state(self._info, 'off', self._get(key).format(len(rows)))

    def _tick(self):
        if not self._alive:
            return
        if self._visible and not self._from_file and not self._loading:
            self._show()
        self._schedule(LOG_MS, self._tick)

    def _load_file(self):
        """ "Load from file": the files of FILE_DAYS days, read by the core """
        if self._loading:
            return
        self._from_file = True
        self._show()
