"""
PRIO 184 (rest c, idea.txt lines 67/203, sketch DEV-GUI/SKIZZE_P184_REST.md): the window 'Command log' - every CLI
command PoPT took (node, BBS, converse ...), with call, port, channel, result; filters 'only BBS', result and text.
Source: the commands since this start, live (event cmd_log), or a log file of an earlier day (cmd<yymmdd>.log),
read page by page from its end. Data only over the facade (cmdlog.page, core/cmdlog_ui_port.py): admin only,
also a remote admin (window_refused: a remote viewer/operator gets the message instead of the window).
The window shows, it changes nothing.
"""
import tkinter as tk
from tkinter import ttk

from cfg.logger_config import logger
from gui.cmdlog import model
from gui.guiMain.ui_access import core_query_then
from gui.guiToplevelBase import PoPTToplevel
from gui.gui_classes.guiCL_wrap import follow_wrap


class CmdLogWindow(PoPTToplevel):
    def __init__(self, root_win):
        super().__init__(root_win, size=(1000, 560), manager_attr='cmd_log_win')
        self.title(self._getTabStr('cl_win_title'))
        self._rows = []                 # the rows shown, newest first
        self._days = []                 # 'yymmdd' of the files, newest first
        self._more = False
        self._before, self._pos = 0.0, 0
        self._loading = False
        self._dropped = 0               # live rows the core left out (more than its rate)
        self._error = ''
        self._alive = True
        self._build()
        self._reload()

    # ================================================================ layout
    def _build(self):
        s = self._getTabStr
        root = ttk.Frame(self)
        root.pack(fill=tk.BOTH, expand=True, padx=4, pady=4)
        bar = ttk.Frame(root)
        bar.pack(fill=tk.X)
        ttk.Label(bar, text=s('cl_source')).pack(side=tk.LEFT)
        self._source_var = tk.StringVar(bar, value=s('cl_live'))
        self._source = ttk.Combobox(bar, textvariable=self._source_var, state='readonly', width=18,
                                    values=(s('cl_live'),))
        self._source.pack(side=tk.LEFT, padx=(2, 8))
        self._source.bind('<<ComboboxSelected>>', lambda _e: self._reload())
        self._bbs_var = tk.BooleanVar(bar, value=False)
        ttk.Checkbutton(bar, text=s('cl_only_bbs'), variable=self._bbs_var,
                        command=self._reload).pack(side=tk.LEFT, padx=(0, 8))
        ttk.Label(bar, text=s('cl_res')).pack(side=tk.LEFT)
        self._res_texts = (s('cl_res_all'),) + model.RESULTS[1:]
        self._res_var = tk.StringVar(bar, value=self._res_texts[0])
        res = ttk.Combobox(bar, textvariable=self._res_var, state='readonly', width=10, values=self._res_texts)
        res.pack(side=tk.LEFT, padx=(2, 8))
        res.bind('<<ComboboxSelected>>', lambda _e: self._reload())
        ttk.Label(bar, text=s('cl_text')).pack(side=tk.LEFT)
        self._text_var = tk.StringVar(bar)
        text = ttk.Entry(bar, textvariable=self._text_var, width=8)     # grows with the window (fit: es +10 %)
        text.pack(side=tk.LEFT, padx=(2, 8), fill=tk.X, expand=True)
        text.bind('<Return>', lambda _e: self._reload())
        ttk.Button(bar, text=s('stat_win_reload'), command=self._reload).pack(side=tk.LEFT)

        table = ttk.Frame(root)
        table.pack(fill=tk.BOTH, expand=True, pady=(4, 0))
        cols = [c for c, _k, _w, _st in model.COLUMNS]
        self._tree = ttk.Treeview(table, columns=cols, show='headings', selectmode='browse')
        for col, key, width, stretch in model.COLUMNS:
            self._tree.heading(col, text=s(key))
            self._tree.column(col, width=width, minwidth=30, stretch=stretch, anchor=tk.W)
        self._tree.tag_configure('denied', foreground='#c03030')
        self._tree.tag_configure('unknown', foreground='#a06000')
        ybar = ttk.Scrollbar(table, orient=tk.VERTICAL, command=self._tree.yview)
        xbar = ttk.Scrollbar(table, orient=tk.HORIZONTAL, command=self._tree.xview)
        self._tree.configure(yscrollcommand=ybar.set, xscrollcommand=xbar.set)
        self._tree.grid(row=0, column=0, sticky='nsew')
        ybar.grid(row=0, column=1, sticky='ns')
        xbar.grid(row=1, column=0, sticky='ew')
        table.rowconfigure(0, weight=1)
        table.columnconfigure(0, weight=1)
        # the status and 'Load older' below the table (in the top bar FR was 39 px too wide at 1000 px)
        foot = ttk.Frame(root)
        foot.pack(fill=tk.X, pady=(4, 0))
        self._older = ttk.Button(foot, text=s('cl_older'), command=self._load_older, state='disabled')
        self._older.pack(side=tk.RIGHT)
        self._status = ttk.Label(foot, text='', anchor=tk.W, justify=tk.LEFT)
        self._status.pack(side=tk.LEFT, fill=tk.X, expand=True)
        # rows, more, gap and error in one line are wider than the window in some languages: wrap at its width
        follow_wrap(self._status, (self._status,), lambda w: max(w - 4, 100), add=None)

    # ================================================================ filter
    def _filter(self) -> model.Filter:
        index = self._source.current()
        day = self._days[index - 1] if 0 < index <= len(self._days) else model.LIVE
        res_index = self._res_texts.index(self._res_var.get()) if self._res_var.get() in self._res_texts else 0
        return model.Filter(day, self._bbs_var.get(), model.RESULTS[res_index], self._text_var.get())

    def _set_days(self, days: list):
        if days == self._days:
            return
        chosen = self._filter().day
        self._days = list(days)
        values = (self._getTabStr('cl_live'),) + tuple(model.day_text(d) for d in self._days)
        self._source.configure(values=values)
        self._source.current(self._days.index(chosen) + 1 if chosen in self._days else 0)

    # ================================================================ data (core: cmdlog.page, event cmd_log)
    def _reload(self):
        self._rows, self._before, self._pos, self._more, self._dropped = [], 0.0, 0, False, 0
        self._ask()

    def _load_older(self):
        if self._more:
            self._ask()

    def _ask(self):
        if self._loading or not self._alive:
            return
        flt = self._filter()
        def done(ok, error, answer):
            self._answer(flt, ok, error, answer)
        job = core_query_then(self._root_win, 'cmdlog.page', done, **flt.args(model.PAGE, self._before, self._pos))
        if job == 0:
            self._error = self._getTabStr('cl_st_no_core')
        elif job != -1:
            self._loading = True
            self._error = ''
        self._render()

    def _answer(self, flt, ok, error, answer):
        self._loading = False
        if not self._alive:
            return
        if not ok:
            self._error = str(error or '?')[:200]
            logger.info(f'Command log window: query cmdlog.page refused ({self._error})')
        else:
            self._error = ''
            self._rows += model.answer_rows(answer)
            del self._rows[model.ROWS_MAX:]
            self._more = bool(answer.get('more')) and len(self._rows) < model.ROWS_MAX
            self._before = float(answer.get('before') or 0.0) if flt.day == model.LIVE else 0.0
            self._pos = int(answer.get('pos') or 0) if flt.day != model.LIVE else 0
            self._set_days(model.answer_days(answer))
        self._render()

    def cmd_log_row(self, row, dropped=0):
        """ the event cmd_log (gui/guiMain/ui_events_tk: every open window with this method hears it) """
        if not self._alive:
            return
        row = model.clean_row(row)
        flt = self._filter()
        if flt.day != model.LIVE:
            return
        self._dropped += int(dropped or 0) if isinstance(dropped, int) else 0
        if row is None or not flt.matches(row):
            if dropped:
                self._render_status()
            return
        self._rows.insert(0, row)
        if len(self._rows) > model.ROWS_MAX:
            self._rows.pop()
            last = self._tree.get_children()[-1:] if self._tree.get_children() else ()
            if last:
                self._tree.delete(*last)
        self._tree.insert('', 0, values=model.cells(row), tags=(model.tag_of(row),))
        self._render_status()

    # ================================================================ view
    def _render(self):
        try:
            self._tree.delete(*self._tree.get_children())
            for row in self._rows:
                self._tree.insert('', tk.END, values=model.cells(row), tags=(model.tag_of(row),))
            self._older.configure(state='normal' if self._more and not self._loading else 'disabled')
            self._render_status()
        except tk.TclError:
            self._alive = False

    def _render_status(self):
        s = self._getTabStr
        parts = [s('cl_st_rows').format(n=len(self._rows))]
        if self._loading:
            parts.append(s('cl_st_loading'))
        elif self._more:
            parts.append(s('cl_st_more'))
        if self._dropped:
            parts.append(s('cl_st_gap').format(n=self._dropped))
        if self._error:
            parts.append(s('cl_st_error').format(e=self._error))
        try:
            self._status.configure(text=' · '.join(parts))
        except tk.TclError:
            self._alive = False

    def destroy_win(self):
        self._alive = False
        super().destroy_win()
