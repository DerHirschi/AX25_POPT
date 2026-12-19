"""
Security window: statistics (events per hour/day stacked by group, top IPs/kinds) and
traffic (per service, 60 minute graph, top talkers with ban action).
"""
import time
import tkinter as tk
from tkinter import ttk

from core.security.cli_view import fmt_bytes
from gui.routing.common import SortableTree
from gui.security import model
from gui.security.model import tr
from gui.security.widgets import StackedBars, LineGraph, legend, update_legend, apply_tags

STATS_RELOAD = 60           # s: reload the archive part of the statistics
LABEL_EVERY = {'24h': 3, '7d': 4, '30d': 5, '180d': 30}


class StatsTab(ttk.Frame):
    def __init__(self, master, win):
        super().__init__(master, padding=10)
        self._win = win
        self.pending_select = ''
        self._range = '24h'
        self._loaded_at = 0.0
        self._loading = False
        bar = ttk.Frame(self)
        bar.pack(fill=tk.X)
        ttk.Label(bar, text=tr('sec_lbl_period')).pack(side=tk.LEFT, padx=(0, 6))
        self._range_var = tk.StringVar(self, value='24h')
        for key in ('24h', '7d', '30d', '180d'):
            ttk.Radiobutton(bar, text=tr(f'sec_period_{key}'), value=key, variable=self._range_var,
                            command=self._range_changed).pack(side=tk.LEFT, padx=(0, 8))
        self._sum = ttk.Label(self, text='', wraplength=1000, justify=tk.LEFT)
        self._sum.pack(anchor='w', pady=(10, 4))
        self._graph = StackedBars(self, height=200, bucket=3600, label_every=3,
                                  tooltip=lambda b: model.bucket_tooltip(b, self._graph_size))
        self._graph_size = 3600
        self._graph.pack(fill=tk.X)
        frame, self._legend = legend(self)
        frame.pack(anchor='w', pady=(2, 10))
        tops = ttk.Frame(self)
        tops.pack(fill=tk.BOTH, expand=True)
        left = ttk.Frame(tops)
        left.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=(0, 8))
        ttk.Label(left, text=tr('sec_top_ips')).pack(anchor='w')
        self._top_ips = SortableTree(left, [('ip', tr('sec_col_ip'), 180), ('n', tr('sec_col_n'), 70, tk.E),
                                            ('state', tr('sec_col_state'), 120)], height=8, translate=False)
        apply_tags(self._top_ips.tree, self)
        self._top_ips.pack(fill=tk.BOTH, expand=True)
        self._top_ips.context_menu([(tr('sec_menu_ban_ip'), lambda iid: win.show('bans', target=iid)),
                                    (tr('sec_menu_filter_ip'), lambda iid: win.show('events', search=iid))])
        right = ttk.Frame(tops)
        right.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        ttk.Label(right, text=tr('sec_top_kinds')).pack(anchor='w')
        self._top_kinds = SortableTree(right, [('kind', tr('sec_col_kind'), 260), ('n', tr('sec_col_n'), 70, tk.E)],
                                       height=8, translate=False)
        apply_tags(self._top_kinds.tree, self)
        self._top_kinds.pack(fill=tk.BOTH, expand=True)
        self._data = None
        self._banned = set()

    def _range_changed(self):
        self._range = self._range_var.get()
        self._loaded_at = 0.0
        self._win.refresh()

    def update_snapshot(self, snap: dict):
        self._banned = {b.get('key') for b in snap.get('bans', [])}
        if self._loading or time.monotonic() - self._loaded_at < STATS_RELOAD:
            return
        self._loading = True
        self._sum.configure(text=tr('sec_loading'))
        range_key = self._range

        def done(result, error):
            self._loading = False
            self._loaded_at = time.monotonic()
            if error is None and result and result['range'] == self._range:
                self._show(result)
            elif result and result['range'] != self._range:
                self._loaded_at = 0.0

        self._win.submit(model.load_stats, self._win.sec, range_key, snap.get('hours', []), on_done=done)

    def _show(self, data: dict):
        self._data = data
        self._graph_size = data['size']
        self._graph.set_data(data['buckets'], bucket=data['size'], label_every=LABEL_EVERY[data['range']])
        update_legend(self._legend, model.group_totals(data['buckets']))
        self._sum.configure(text=tr('sec_stats_sum').format(data['events'], data['bans'], data['alerts'],
                                                            data['connects']))
        self._top_ips.set_rows([(ip, (ip, str(n), tr('sec_banned') if ip in self._banned else ''),
                                 ('login' if ip in self._banned else '',)) for ip, n in data['top_ips']])
        self._top_kinds.set_rows([(kind, (f"{model.GROUP_SYMBOL.get(model.group_of(kind), '·')} "
                                          f"{model.kind_label(kind)}", str(n)), (model.group_of(kind),))
                                  for kind, n in data['top_kinds']])


class TrafficTab(ttk.Frame):
    def __init__(self, master, win):
        super().__init__(master, padding=10)
        self._win = win
        self.pending_select = ''
        self._snap = {}
        ttk.Label(self, text=tr('sec_traffic_intro'), wraplength=1000, justify=tk.LEFT).pack(anchor='w')
        self._services = SortableTree(self, [
            ('service', tr('sec_col_service'), 80), ('port', tr('sec_col_port'), 45, tk.CENTER),
            ('proto', tr('sec_col_proto'), 50, tk.CENTER), ('local', tr('sec_col_local'), 140),
            ('rx_s', tr('sec_col_rx_s'), 80, tk.E), ('tx_s', tr('sec_col_tx_s'), 80, tk.E),
            ('rx', tr('sec_col_rx'), 80, tk.E), ('tx', tr('sec_col_tx'), 80, tk.E),
            ('pkts', tr('sec_col_pkts'), 80, tk.E), ('cur', tr('sec_col_cur'), 90, tk.E),
        ], height=6, translate=False)
        apply_tags(self._services.tree, self)
        self._services.pack(fill=tk.X, pady=(6, 0))
        self._services.tree.bind('<<TreeviewSelect>>', lambda _e: self._draw_graph())
        self._graph_title = ttk.Label(self, text='')
        self._graph_title.pack(anchor='w', pady=(10, 0))
        self._graph = LineGraph(self, height=140, fmt=fmt_bytes)
        self._graph.pack(fill=tk.X)
        ttk.Label(self, text=tr('sec_graph_rxtx')).pack(anchor='w')
        ttk.Label(self, text=tr('sec_top_talkers')).pack(anchor='w', pady=(10, 0))
        self._ips = SortableTree(self, [
            ('ip', tr('sec_col_ip'), 150), ('services', tr('sec_col_service'), 110),
            ('rx', tr('sec_col_rx'), 80, tk.E), ('tx', tr('sec_col_tx'), 80, tk.E),
            ('pkts', tr('sec_col_pkts'), 70, tk.E), ('pps', tr('sec_col_pps'), 60, tk.E),
            ('last', tr('sec_col_last'), 100), ('state', tr('sec_col_state'), 100),
        ], height=8, translate=False)
        apply_tags(self._ips.tree, self)
        self._ips.pack(fill=tk.BOTH, expand=True)
        self._ips.context_menu([(tr('sec_menu_ban_ip'), lambda iid: win.show('bans', target=iid)),
                                (tr('sec_menu_filter_ip'), lambda iid: win.show('events', search=iid))])

    def update_snapshot(self, snap: dict):
        self._snap = snap
        self._services.set_rows(model.traffic_rows(snap))
        banned = {b.get('key') for b in snap.get('bans', [])}
        self._ips.set_rows(model.top_ip_rows(snap, banned=banned))
        self._draw_graph()

    def _draw_graph(self):
        iid = self._services.selected()
        key = None
        if iid:
            svc, port = iid.split('|', 1)
            key = (svc, int(port) if port.lstrip('-').isdigit() else port)
            self._graph_title.configure(text=tr('sec_graph_one').format(svc))
        else:
            self._graph_title.configure(text=tr('sec_graph_all'))
        self._graph.set_data(model.minute_series(self._snap, key))
