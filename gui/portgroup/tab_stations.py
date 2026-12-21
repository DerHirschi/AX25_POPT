"""Port group window, tab Stations (PG-3): where a station is heard, over which member it is sent and why;
right click: always over port N (station_tx) or remove that assignment."""
import tkinter as tk
from tkinter import ttk

from gui.portgroup import model as m
from gui.routing.common import SortableTree


class StationsTab(ttk.Frame):

    def __init__(self, master, win):
        super().__init__(master)
        self._win = win
        tr = win.tr
        heads = ('pg_c_call', 'pg_c_heard', 'pg_c_first_port', 'pg_c_tx_port', 'pg_c_reason', 'pg_c_fixed',
                 'pg_c_dist', 'pg_c_age')
        widths = (90, 150, 80, 85, 165, 45, 75, 75)
        columns = [(key, tr(head), width, tk.W if key in ('call', 'heard', 'reason') else tk.E)
                   for key, head, width in zip(m.STATION_COLUMNS, heads, widths)]
        self.table = SortableTree(self, columns, height=14, translate=False)
        self.table.pack(fill=tk.BOTH, expand=True, padx=8, pady=8)
        self.menu = tk.Menu(self, tearoff=0)
        self.table.tree.bind('<Button-3>', self._popup)

    def refresh(self, group, station_tx: dict):
        if group is None:
            self.table.set_rows([])
            return
        try:
            tx_mode = group.snapshot().get('tx_mode')
        except Exception:       # a group without snapshot (old core): reason without the fallback note
            tx_mode = None
        self.table.set_rows(m.station_rows(group.station_rows(), station_tx, self._win.tr, tx_mode))

    def menu_entries(self, call: str) -> list:
        """ [(label, port or None)] for the right-click menu of call (port None: remove the assignment) """
        gid = self._win.gid
        if gid is None or not call:
            return []
        tr = self._win.tr
        cfg = self._win.form.cfg(gid)
        out = [(tr('pg_always_over').format(p), p) for p in self._win.form.senders(gid)]
        if call.upper() in cfg['station_tx']:
            out.append((tr('pg_release'), None))
        return out

    def _popup(self, event):
        iid = self.table.tree.identify_row(event.y)
        entries = self.menu_entries(iid)
        if not entries:
            return
        self.menu.delete(0, tk.END)
        for label, port_id in entries:
            self.menu.add_command(label=label, command=lambda p=port_id, c=iid: self._win.set_station_tx(c, p))
        self.menu.tk_popup(event.x_root, event.y_root)
