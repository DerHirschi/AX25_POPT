"""
KOORDINATION>GUI-281 (R80, BBS T6, doc/protokolle/bbs_forward.md 3.8.2): the dialog "Possible answers of foreign
boxes (no route)", opened by 'Possible answers ...' in the forward queue window. One row per hint of
bbs.noroute_hints: time, box, "possible answer to <subject> from <box>", why it is only a hint. The facade gives no
subject; the subject of the answered PN comes from the queue table of the window (our PNs), else its BID. The hints
start nothing (a reroute of 3.8.1 happens only on pattern 1): read only, no button that changes anything.
"""
import tkinter as tk
from tkinter import ttk

from cfg.popt_config import POPT_CFG
from fnc.str_fnc import get_strTab
from gui.bbs_gui import bbs_t346_model as t346
from gui.bbs_gui.bbs_async_snap import ask_soon
from gui.guiMain import ui_access

HINTS_QUERY = 'bbs.noroute_hints'
LIST_ROWS = 12              # the list scrolls in itself; the window never does
WRAP = 640
COLUMNS = (('time', 'bbs_nr_col_time', 90), ('box', 'bbs_nr_col_box', 80), ('text', 'bbs_nr_col_text', 300),
           ('why', 'bbs_nr_col_why', 170))


class NorouteHintsDialog(tk.Toplevel):
    def __init__(self, parent, root_win, subjects=None, lang=None):
        tk.Toplevel.__init__(self, parent)
        self._lang = POPT_CFG.get_guiCFG_language() if lang is None else lang
        self._root_win = root_win
        self._subjects = subjects if callable(subjects) else (lambda: {})
        self.title(self._t('bbs_nr_title'))
        self.rows = []
        self._ticket = 0
        self._closed = False
        self._build()
        self.protocol('WM_DELETE_WINDOW', self.close)
        self.bind('<Escape>', lambda _e: self.close())
        try:
            self.transient(parent.winfo_toplevel())
        except tk.TclError:
            pass    # no parent window to follow (a test, a closed one)
        self.read()

    def _t(self, key: str) -> str:
        return get_strTab(key, self._lang)

    def _build(self):
        page = ttk.Frame(self, padding=(10, 8))
        page.pack(fill=tk.BOTH, expand=True)
        page.columnconfigure(0, weight=1)
        page.rowconfigure(1, weight=1)
        ttk.Label(page, text=self._t('bbs_nr_note'), wraplength=WRAP, justify='left').grid(
            row=0, column=0, columnspan=2, sticky='w', pady=(0, 8))
        self.tree = ttk.Treeview(page, columns=[c[0] for c in COLUMNS], show='headings', height=LIST_ROWS)
        for name, key, width in COLUMNS:
            self.tree.heading(name, text=self._t(key))
            self.tree.column(name, width=width, stretch=name == 'text', anchor='w')
        bar_y = ttk.Scrollbar(page, orient='vertical', command=self.tree.yview)
        self.tree.configure(yscrollcommand=bar_y.set)
        self.tree.grid(row=1, column=0, sticky='nsew')
        bar_y.grid(row=1, column=1, sticky='ns')
        self.empty_label = ttk.Label(page, text='')
        self.empty_label.grid(row=2, column=0, sticky='w', pady=(4, 0))
        bar = ttk.Frame(page)
        bar.grid(row=3, column=0, columnspan=2, sticky='we', pady=(8, 0))
        ttk.Button(bar, text=self._t('bbs_nr_refresh'), command=self.read).pack(side=tk.LEFT)
        ttk.Button(bar, text=self._t('bbs_wpa_close'), command=self.close).pack(side=tk.RIGHT)

    def read(self):
        if self._closed or self._ticket > 0:
            return

        def came(ok, _error, value=None):
            self._ticket = 0
            if self._closed:
                return
            if ok and isinstance(value, list):
                self.show(value)
        ticket = ask_soon(self._root_win, HINTS_QUERY, came)
        if ticket > 0:
            self._ticket = ticket

    def show(self, hints):
        self.rows = t346.hint_rows(hints, self._subjects() or {}, self._t)
        try:
            for iid in self.tree.get_children():
                self.tree.delete(iid)
            for row in self.rows:
                self.tree.insert('', 'end', values=row)
            self.empty_label.configure(text='' if self.rows else self._t('bbs_nr_empty'))
        except tk.TclError:
            pass    # closed meanwhile: nothing to show

    def close(self):
        self._closed = True
        if self._ticket > 0:
            ui_access.core_query_cancel(self._root_win, self._ticket)
        try:
            self.destroy()
        except tk.TclError:
            pass    # closed meanwhile: nothing to show
