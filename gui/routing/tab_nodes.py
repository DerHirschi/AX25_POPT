"""Tab 'Destinations': known nodes with the best route and all alternative routes (TNN: N / D)."""
import tkinter as tk
from tkinter import ttk

from cfg.popt_config import POPT_CFG
from core.routing.constants import rtt2qual
from fnc.str_fnc import get_strTab
from gui.gui_classes.guiCL_bind import trace_owned
from gui.routing.common import SortableTree, fmt_ms, fmt_age
from gui.gui_classes.row_menu_model import call_from_shown
from gui.gui_classes.guiCL_tooltip import CellTip, Tooltip
from gui.routing import locks_model
from gui.routing.topology import ways_count
from gui.routing.node_menu import l4_stations, table_calls

NODE_COLUMNS = [
    ('node', 'rt_col_alias_call', 150),
    ('qual', 'rt_col_runtime_ms', 80, tk.CENTER),
    ('nrq', 'NR-Qual', 60, tk.CENTER),
    ('hops', 'Hops', 45, tk.CENTER),
    ('via', 'rt_col_via_link', 90, tk.CENTER),
    ('port', 'rt_col_port', 45, tk.CENTER),
    ('routes', 'rt_col_ways', 45, tk.CENTER),
    ('locks', 'rt_col_locks', 70, tk.CENTER),     # PRIO 10: Rn Pn of the core
    ('ip', 'IP', 120),
    ('age', 'rt_col_known_since', 90, tk.CENTER),
]
ROUTE_COLUMNS = [
    ('peer', 'Link', 90),
    ('typ', 'rt_col_type', 45, tk.CENTER),
    ('port', 'rt_col_port', 45, tk.CENTER),
    ('rq', 'rt_col_reported_ms', 85, tk.CENTER),
    ('q', 'rt_col_total_ms', 80, tk.CENTER),
    ('lt', 'Hops', 45, tk.CENTER),
    ('to', 'Timeout min', 80, tk.CENTER),
    ('rep', 'rt_col_reported_to_link', 110, tk.CENTER),
    ('upd', 'Update', 80, tk.CENTER),
]


class NodesTab(ttk.Frame):
    parts = ('nodes', 'peers', 'locks')

    def __init__(self, master, window):
        super().__init__(master)
        self._getTabStr = lambda str_k: get_strTab(str_k, POPT_CFG.get_guiCFG_language())
        self._win = window
        s = self._getTabStr
        top = ttk.Frame(self)
        top.pack(fill=tk.X, padx=4, pady=4)
        ttk.Label(top, text=s('rt_filter') + ':').pack(side=tk.LEFT)
        self._filter = tk.StringVar(self)
        ttk.Entry(top, textvariable=self._filter, width=12).pack(side=tk.LEFT, padx=2)
        self._only_reachable = tk.BooleanVar(self, value=False)
        ttk.Checkbutton(top, text=s('rt_only_reachable'), variable=self._only_reachable,
                        command=self._mark).pack(side=tk.LEFT, padx=6)
        trace_owned(self, self._filter, 'write', lambda *_a: self._mark())
        self._count = ttk.Label(top, text='')
        self._count.pack(side=tk.LEFT, padx=10)
        ttk.Button(top, text=s('rt_btn_trace'), command=self._trace).pack(side=tk.RIGHT, padx=2)
        ttk.Button(top, text=s('rt_btn_l4_connect'), command=self._connect).pack(side=tk.RIGHT, padx=2)
        self._own_call = ttk.Combobox(top, width=10, state='readonly', values=l4_stations(window),
                                      postcommand=self._own_call_default)
        self._own_call.pack(side=tk.RIGHT, padx=2)
        if self._own_call['values']:
            self._own_call.current(0)       # PRIO 165: the last chosen own call, else the sysop call
        Tooltip(self._own_call, s('rt_l4_own_tip'))
        ttk.Label(top, text=s('rt_as') + ':').pack(side=tk.RIGHT)
        pane = ttk.PanedWindow(self, orient=tk.VERTICAL)
        pane.pack(fill=tk.BOTH, expand=True, padx=4, pady=2)
        self.nodes = SortableTree(pane, NODE_COLUMNS, height=14)
        frame = ttk.LabelFrame(pane, text=s('rt_all_ways'))
        self.routes = SortableTree(frame, ROUTE_COLUMNS, height=5)
        self.routes.pack(fill=tk.BOTH, expand=True)
        pane.add(self.nodes, weight=3)
        pane.add(frame, weight=1)
        ttk.Label(self, text=s('rtl_legend')).pack(fill=tk.X, padx=6, pady=(0, 4))
        self.nodes.heading_tips({'locks': s('rtl_heading_tip')})
        self.lock_tip = CellTip(self.nodes.tree, self._lock_tip)
        self.nodes.tree.bind('<<TreeviewSelect>>', lambda _e: self._show_routes())
        self.nodes.row_menu([('action', 'rt_btn_check_route', self._check_route),
                             ('action', 'rt_btn_trace', lambda _c: self._trace()),
                             ('action', 'rt_btn_l4_connect', lambda _c: self._connect()), ('sep',)] +
                            table_calls(window, self.nodes, 'node', 'port') +
                            [('sep',), ('copy', 'rm_copy_call', 'node', call_from_shown),
                             ('copy_rows', 'rm_copy_rows')])
        self._snap = {}
        self.dirty = False

    def _mark(self):
        self.dirty = True

    def sort_by_column(self, column: str):
        """PRIO 10 (P10-4): sorted by locks from the system schema. Most first: the codes sort as text and an
        empty cell before 'R..', so reverse puts the destinations with locks on top."""
        self.nodes.set_sort(column, reverse=True)

    def select_item(self, iid: str):
        if self.nodes.tree.exists(iid):
            self.nodes.tree.selection_set(iid)
            self.nodes.tree.see(iid)

    def update_snapshot(self, snap: dict):
        s = self._getTabStr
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
            port = ''
            if node['best_peer']:
                port = s('rt_internal') if node['best_port'] < 0 else node['best_port']
            rows.append((node['call'], (
                name, fmt_ms(node['best_quality']), rtt2qual(node['best_quality']) if node['best_quality'] else 0,
                node['hops'], node['best_peer'] or '-', port,
                ways_count(node),
                locks_model.dest_codes(snap.get('locks'), node['call']), node['ip'], fmt_age(node['first_seen']),
            ), (tag,)))
        total = snap.get('nodes_total', len(snap.get('nodes', [])))     # P131: a remote GUI's list may be cut
        self._count.configure(text=s('rt_nodes_count').format(shown=len(rows), total=total))
        # PRIO 167 (R80): a big table by blocks, one per Tk round; the ways of the selection after the last one
        self.nodes.set_rows_blocks(rows, done=self._show_routes, busy=self._aside_busy)

    def _aside_busy(self) -> bool:
        """ the window's helper thread copies a snapshot (it holds the GIL: a block would wait for it) """
        fetch = getattr(self._win, '_snap_fetch', None)
        return getattr(fetch, 'busy', False) is True

    def _lock_tip(self, iid: str, column: str) -> str:
        """ PRIO 10: tooltip of the locks cell: blocked ways and ways on probation with source and time """
        if column != 'locks' or not iid or not locks_model.dest_codes(self._snap.get('locks'), iid):
            return ''
        return '\n'.join(locks_model.dest_lines(self._snap.get('locks'), iid, self._getTabStr))

    def _full_routes(self):
        """ P131: the full routes of a slim node row (remote GUI), asked on click (gui/routing/full_routes) """
        full = getattr(self, '_full', None)
        if full is None:
            from gui.routing.full_routes import FullRoutes
            full = self._full = FullRoutes(self._win, self._show_routes)
        return full

    def _show_routes(self):
        call = self.nodes.selected()
        rows = []
        for node in self._snap.get('nodes', []):
            if node['call'] != call:
                continue
            for route in self._full_routes().routes(node):     # P131: a remote GUI loads them on click
                best = node['best_peer'] == route['peer']
                tag = 'own' if best else ('up' if route['quality'] else 'off')
                rows.append((f"{route['peer']}|{route['port_id']}", (
                    route['peer'] + (' *' if best else ''), route['typ'],
                    self._getTabStr('rt_internal') if route['port_id'] < 0 else route['port_id'],
                    fmt_ms(route['route_quality']), fmt_ms(route['quality']), route['lt'],
                    route['timeout'] or self._getTabStr('rt_fixed'), route['reported'], fmt_age(route['updated']),
                ), (tag,)))
        self.routes.set_rows(rows)

    def _own_call_default(self):
        """the list again (a sysop or station call may have come); the shown call stays - none shown yet (the own
        calls came after the tab was built, PRP-101): the default"""
        values = l4_stations(self._win)
        self._own_call['values'] = values
        if values and not self._own_call.get():
            self._own_call.current(0)

    def _connect(self):
        call = self.nodes.selected()
        if not self._own_call.get():
            self._own_call_default()        # PRP-101: the own calls may have come since the tab was built
        own = self._own_call.get()
        if call and own:
            self._win.l4_connect(own, call)

    def _check_route(self, call: str):
        self._win.check_route(call)

    def _trace(self):
        call = self.nodes.selected()
        if call:
            self._win.show('network', 'trace', select=call)
