"""Port group window, tab Status (PG-2): members of the running group with their counters."""
import tkinter as tk
from tkinter import ttk, messagebox

from gui.portgroup import model as m
from gui.routing.common import SortableTree


class StatusTab(ttk.Frame):

    def __init__(self, master, win):
        super().__init__(master)
        self._win = win
        tr = win.tr
        self.head_var = tk.StringVar(self)
        ttk.Label(self, textvariable=self.head_var).pack(fill=tk.X, padx=8, pady=(8, 4))
        heads = ('pg_col_port', 'pg_col_name', 'pg_c_role', 'pg_c_rx', 'pg_c_first', 'pg_c_dup', 'pg_c_only_here',
                 'pg_c_echo', 'pg_c_tx', 'pg_c_tx_wait', 'pg_c_state')
        widths = (40, 90, 95, 45, 45, 45, 60, 45, 45, 85, 165)
        columns = [(key, tr(head), width, tk.W if key in ('name', 'role', 'state') else tk.E)
                   for key, head, width in zip(m.STATUS_COLUMNS, heads, widths)]
        self.table = SortableTree(self, columns, height=8, translate=False)
        self.table.pack(fill=tk.BOTH, expand=True, padx=8, pady=4)
        self.first_tip = self.table.heading_tips({'first': tr('pg_tip_first')})        # AX25>GUI-9
        btn = ttk.Frame(self)
        btn.pack(fill=tk.X, padx=8, pady=(0, 8))
        self.reset_btn = ttk.Button(btn, text=tr('pg_reset'), command=self._reset)
        self.reset_btn.pack(side=tk.LEFT)

    def refresh(self, group, names: dict):
        tr = self._win.tr
        if group is None:
            self.head_var.set(tr('pg_inactive'))
            self.table.set_rows([])
            self.reset_btn.configure(state=tk.DISABLED)
            return
        snap = group.snapshot()
        self.head_var.set(m.status_head(snap, tr))
        self.table.set_rows(m.status_rows(snap, names, tr))
        self.reset_btn.configure(state=tk.NORMAL)

    def _reset(self):
        group = self._win.live_group()
        if group is None:
            return
        if not messagebox.askyesno(self._win.tr('pg_reset'), self._win.tr('pg_reset_ask'), parent=self._win):
            return
        group.reset_counters()
        self._win.refresh_live()
