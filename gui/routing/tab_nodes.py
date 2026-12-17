"""Tab 'Ziele (DEST)': known nodes with the best route and all alternative routes (TNN: N / D)."""
import tkinter as tk
from tkinter import ttk

from core.routing.constants import rtt2qual
from gui.routing.common import SortableTree, fmt_ms, fmt_age

NODE_COLUMNS = [
    ('node', 'Alias:Call', 150),
    ('qual', 'Laufzeit ms', 80, tk.CENTER),
    ('nrq', 'NR-Qual', 60, tk.CENTER),
    ('hops', 'Hops', 45, tk.CENTER),
    ('via', 'über Link', 90, tk.CENTER),
    ('port', 'Port', 45, tk.CENTER),
    ('routes', 'Wege', 45, tk.CENTER),
    ('ip', 'IP', 120),
    ('age', 'bekannt seit', 90, tk.CENTER),
]
ROUTE_COLUMNS = [
    ('peer', 'Link', 90),
    ('typ', 'Typ', 45, tk.CENTER),
    ('port', 'Port', 45, tk.CENTER),
    ('rq', 'gemeldet ms', 85, tk.CENTER),
    ('q', 'gesamt ms', 80, tk.CENTER),
    ('lt', 'Hops', 45, tk.CENTER),
    ('to', 'Timeout min', 80, tk.CENTER),
    ('rep', 'an Link gemeldet', 110, tk.CENTER),
    ('upd', 'Update', 80, tk.CENTER),
]


class NodesTab(ttk.Frame):
    def __init__(self, master, window):
        super().__init__(master)
        self._win = window
        top = ttk.Frame(self)
        top.pack(fill=tk.X, padx=4, pady=4)
        ttk.Label(top, text='Filter:').pack(side=tk.LEFT)
        self._filter = tk.StringVar()
        ttk.Entry(top, textvariable=self._filter, width=12).pack(side=tk.LEFT, padx=2)
        self._only_reachable = tk.BooleanVar(value=False)
        ttk.Checkbutton(top, text='nur erreichbare', variable=self._only_reachable).pack(side=tk.LEFT, padx=6)
        self._count = ttk.Label(top, text='')
        self._count.pack(side=tk.LEFT, padx=10)
        ttk.Button(top, text='Verbinden (NET/ROM L4)', command=self._connect).pack(side=tk.RIGHT, padx=2)
        self._own_call = ttk.Combobox(top, width=10, state='readonly', values=window.own_station_calls())
        self._own_call.pack(side=tk.RIGHT, padx=2)
        if self._own_call['values']:
            self._own_call.current(0)
        ttk.Label(top, text='als:').pack(side=tk.RIGHT)
        pane = ttk.PanedWindow(self, orient=tk.VERTICAL)
        pane.pack(fill=tk.BOTH, expand=True, padx=4, pady=2)
        self.nodes = SortableTree(pane, NODE_COLUMNS, height=14)
        frame = ttk.LabelFrame(pane, text='Alle Wege zum gewählten Ziel')
        self.routes = SortableTree(frame, ROUTE_COLUMNS, height=5)
        self.routes.pack(fill=tk.BOTH, expand=True)
        pane.add(self.nodes, weight=3)
        pane.add(frame, weight=1)
        self.nodes.tree.bind('<<TreeviewSelect>>', lambda _e: self._show_routes())
        self._snap = {}

    def update_snapshot(self, snap: dict):
        self._snap = snap
        flt = self._filter.get().strip().upper()
        rows = []
        for node in snap.get('nodes', []):
            name = f"{node['alias']}:{node['call']}" if node['alias'] else node['call']
            if flt and flt not in name.upper():
                continue
            if self._only_reachable.get() and not node['best_quality']:
                continue
            tag = 'hidden' if node['hidden'] else ('up' if node['best_quality'] else 'down')
            rows.append((node['call'], (
                name, fmt_ms(node['best_quality']), rtt2qual(node['best_quality']) if node['best_quality'] else 0,
                node['hops'], node['best_peer'] or '-', ('intern' if node['best_port'] < 0 else node['best_port']) if node['best_peer'] else '',
                sum(1 for r in node['routes'] if r['quality']), node['ip'], fmt_age(node['first_seen']),
            ), (tag,)))
        self.nodes.set_rows(rows)
        self._count.configure(text=f"{len(rows)} von {len(snap.get('nodes', []))} Zielen")
        self._show_routes()

    def _show_routes(self):
        call = self.nodes.selected()
        rows = []
        for node in self._snap.get('nodes', []):
            if node['call'] != call:
                continue
            for route in node['routes']:
                tag = 'up' if route['quality'] else 'down'
                if node['best_peer'] == route['peer']:
                    tag = 'up'
                rows.append((f"{route['peer']}|{route['port_id']}", (
                    route['peer'] + (' *' if node['best_peer'] == route['peer'] else ''),
                    route['typ'], 'intern' if route['port_id'] < 0 else route['port_id'], fmt_ms(route['route_quality']), fmt_ms(route['quality']),
                    route['lt'], route['timeout'] or 'fest', route['reported'], fmt_age(route['updated']),
                ), (tag,)))
        self.routes.set_rows(rows)

    def _connect(self):
        call = self.nodes.selected()
        own = self._own_call.get()
        if call and own:
            self._win.l4_connect(own, call)
