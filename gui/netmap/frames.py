"""
PRIO 101 Netz-Lagebild (SKIZZE_PRIO101.md, N177): the three frames of the building block - each fits into its own
window, the MH tab Netplan and the route audit (one navigation entry each).

    LagebildFrame(master, root_win, compact=False)   net.graph + livepath.edges, views all/AX.25/NET/ROM/live,
                                                     Schema / Liste (Karte: own commit), route search net.route
    NetromFrame(master, root_win)                    NET/ROM only: nodes toward a target or area, connect chain
                                                     by hand (text, nothing is sent)
    FwdFrame(master, root_win)                       BBS forward network bbs.fwd_net

Data only over query_async (no wait in the Tk thread): a frame asks when shown and again when net.version (or
livepath.edges) has a new version, at most every MIN_ASK_S; an answer comes as done() in a later collector round.
A refusal or no core: the status line says so, the last picture stays. Each frame is the owner of its queries
(ui_access.core_queries_forget on destroy). Tk thread only.
"""
import time
import tkinter as tk
from tkinter import ttk

from cfg.popt_config import POPT_CFG
from fnc.str_fnc import get_strTab
from gui.guiMain import ui_access
from gui.netmap import model, styles
from gui.netmap.canvas import NetCanvas

TICK_MS = 2000              # look for a new version
MIN_ASK_S = 15.0            # net.graph is slow (JobRunner): not more often than this
SINCE_H = 24


def _fmt_time(ts) -> str:
    if not ts:
        return '-'
    try:
        return time.strftime('%d.%m. %H:%M', time.localtime(float(ts)))
    except (TypeError, ValueError, OverflowError, OSError):
        return '-'


class _NetFrame(ttk.Frame):
    """ asking, ticking and the status line of the three frames """
    QUERY = ''
    VERSION = 'net.version'

    def __init__(self, master, root_win):
        super().__init__(master)
        self._root_win = root_win          # ui_access finds the main window (client, collector) over this
        self._ticket = 0
        self._asked_at = 0.0
        self._version = None
        self._after = None
        self._alive = True
        self.answer = None                 # the last answer (kept over a refusal)
        self.status = ttk.Label(self, text='', anchor=tk.W)

    def s(self, key: str) -> str:
        return get_strTab(key, POPT_CFG.get_guiCFG_language())

    def query_args(self) -> dict:
        return {}

    # ---------------------------------------------------------------- asking
    def start(self):
        """ begin to tick (the frame is shown); asks at once """
        if self._after is None:
            self.ask(force=True)
            self._after = self.after(TICK_MS, self._tick)

    def _tick(self):
        self._after = None
        if not self._alive:
            return
        try:
            if self.winfo_viewable():
                version = ui_access.snapshot_version(self, self.VERSION)
                if version and version != self._version:
                    self.ask()
            self._after = self.after(TICK_MS, self._tick)
        except tk.TclError:
            pass                            # the window is going

    def ask(self, force: bool = False):
        if self._ticket or not self.QUERY:
            return
        now = time.monotonic()
        if not force and now - self._asked_at < MIN_ASK_S:
            return
        self._asked_at = now
        version = ui_access.snapshot_version(self, self.VERSION)
        self._ticket = ui_access.core_query_async(self, self.QUERY, self._done, **self.query_args())
        if not self._ticket:
            self.set_status(self.s('nm_no_core'))
            return
        self._version = version
        if self.answer is None:
            self.set_status(self.s('nm_waiting'))

    def _done(self, ok, error, value):
        self._ticket = 0
        if not self._alive:
            return
        if not ok:
            self.set_status(self.s('nm_refused').format(error=error or '-'))
            return
        self.answer = value
        try:
            self.answered(value)
        except tk.TclError:
            pass                            # the window is going

    def answered(self, value):
        raise NotImplementedError

    def set_status(self, text: str):
        try:
            self.status.configure(text=text)
        except tk.TclError:
            pass

    def destroy(self):
        self._alive = False
        if self._after is not None:
            try:
                self.after_cancel(self._after)
            except tk.TclError:
                pass
            self._after = None
        if self._ticket:
            ui_access.core_query_cancel(self, self._ticket)
            self._ticket = 0
        ui_access.core_queries_forget(self)
        super().destroy()


def _tree(master, cols, height=8):
    """ a Treeview with headings, packed by the caller; cols: [(id, text, width, anchor)] """
    tree = ttk.Treeview(master, columns=[c[0] for c in cols], show='headings', height=height,
                        selectmode='browse')
    for cid, text, width, *anchor in cols:
        tree.heading(cid, text=text)
        tree.column(cid, width=width, anchor=anchor[0] if anchor else tk.W, stretch=cid == cols[0][0])
    return tree


def _fill(tree, rows):
    tree.delete(*tree.get_children(''))
    for i, row in enumerate(rows):
        tree.insert('', tk.END, iid=str(i), values=row)


class LagebildFrame(_NetFrame):
    QUERY = 'net.graph'
    VIEWS = ('all', 'ax25', 'netrom', 'live')
    MODES = ('schema', 'list')

    def __init__(self, master, root_win, compact: bool = False):
        super().__init__(master, root_win)
        s = self.s
        self._compact = compact
        self.graph = model.Graph()
        self.live = []                       # Edge of livepath.edges
        self._live_version = None
        self._route = None                   # RouteResult of the last search
        self._route_ticket = 0
        self.view = None
        bar = ttk.Frame(self)
        bar.pack(fill=tk.X, padx=2, pady=2)
        self.view_var = tk.StringVar(self, value='all')
        for name in self.VIEWS:
            ttk.Radiobutton(bar, text=s('nm_view_' + name), value=name, variable=self.view_var, style='Toolbutton',
                            command=self.redraw).pack(side=tk.LEFT)
        ttk.Separator(bar, orient=tk.VERTICAL).pack(side=tk.LEFT, fill=tk.Y, padx=4)
        self.mode_var = tk.StringVar(self, value='schema')
        for name in self.MODES:
            ttk.Radiobutton(bar, text=s('nm_mode_' + name), value=name, variable=self.mode_var, style='Toolbutton',
                            command=self._mode).pack(side=tk.LEFT)
        self.uncertain_var = tk.BooleanVar(self, value=True)
        self.bbs_var = tk.BooleanVar(self, value=False)
        if not compact:
            ttk.Checkbutton(bar, text=s('nm_uncertain'), variable=self.uncertain_var,
                            command=self.redraw).pack(side=tk.LEFT, padx=(8, 0))
            ttk.Checkbutton(bar, text=s('nm_layer_bbs'), variable=self.bbs_var,
                            command=self.redraw).pack(side=tk.LEFT, padx=(4, 0))
        ttk.Button(bar, text=s('nm_reload'), command=lambda: self.ask(force=True)).pack(side=tk.RIGHT)
        find = ttk.Frame(self)
        find.pack(fill=tk.X, padx=2)
        ttk.Label(find, text=s('nm_route_to')).pack(side=tk.LEFT)
        self.dest_var = tk.StringVar(self)
        entry = ttk.Entry(find, textvariable=self.dest_var, width=12)
        entry.pack(side=tk.LEFT, padx=2)
        entry.bind('<Return>', lambda _e: self.find_route())
        ttk.Button(find, text=s('nm_route_go'), command=self.find_route).pack(side=tk.LEFT)
        self.route_lbl = ttk.Label(find, text='', anchor=tk.W)
        self.route_lbl.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=4)
        self.status.pack(side=tk.BOTTOM, fill=tk.X, padx=2)
        self.legend = ttk.Label(self, text=self._legend_text(), anchor=tk.W, justify=tk.LEFT)
        if not compact:
            self.legend.pack(side=tk.BOTTOM, fill=tk.X, padx=2)
        self.body = ttk.Frame(self)
        self.body.pack(fill=tk.BOTH, expand=True)
        self.schema = NetCanvas(self.body, on_select=self._selected, compact=compact)
        self.list = _tree(self.body, [('call', s('nm_c_call'), 110), ('alias', s('nm_c_alias'), 80),
                                      ('typ', s('nm_c_typ'), 70), ('ring', s('nm_c_hops'), 50, tk.E),
                                      ('last', s('nm_c_last'), 100), ('pos', s('nm_c_pos'), 70)])
        self.list.bind('<<TreeviewSelect>>', self._list_selected)
        self._mode()

    def _legend_text(self) -> str:
        return '  '.join(self.s(key) for _what, key in styles.LEGEND)

    # ---------------------------------------------------------------- data
    def query_args(self) -> dict:
        return {'since_h': SINCE_H, 'port_id': -1}

    def answered(self, value):
        self.graph = model.parse_graph(value)
        self.redraw()

    def _tick(self):
        if self._alive and self.view_var.get() == 'live':
            self._ask_live()
        super()._tick()

    def _ask_live(self):
        version = ui_access.snapshot_version(self, 'livepath.edges')
        if version and version == self._live_version:
            return

        def done(ok, _error, value):
            if ok and self._alive:
                self.live = model.parse_live_edges(value)
                self._live_version = version
                if self.view_var.get() == 'live':
                    self.redraw()
        ui_access.core_query_async(self, 'livepath.edges', done)

    def flt(self) -> model.ViewFilter:
        layers = set(styles.DEFAULT_LAYERS) | {'netrom_route'} if self.view_var.get() == 'netrom' \
            else set(styles.DEFAULT_LAYERS)
        if self.bbs_var.get():
            layers.add('bbs')
        return model.ViewFilter(view=self.view_var.get(), layers=frozenset(layers),
                                show_uncertain=self.uncertain_var.get(),
                                max_nodes=60 if self._compact else model.MAX_NODES)

    def current_graph(self) -> model.Graph:
        if self.view_var.get() != 'live':
            return self.graph
        g = model.Graph(stations=dict(self.graph.stations), edges=list(self.live))
        for e in self.live:
            for call in (e.a, e.b):
                g.stations.setdefault(call, model.Station(call))
        return g

    def redraw(self):
        if self.view_var.get() == 'live':
            self._ask_live()
        graph = self.current_graph()
        self.view = model.build_view(graph, self.flt())
        self.schema.show(self.view, marked=self._marked())
        _fill(self.list, [(call, st.alias, st.typ, '-' if self.view.rings.get(call) is None
                           else self.view.rings[call], _fmt_time(st.last),
                           ('≈' if st.approx else '✓') if st.has_pos else '-')
                          for call, st in self.view.stations.items()])
        text = self.s('nm_status').format(n=len(self.view.stations), e=len(self.view.edges),
                                          t=_fmt_time(graph.built or self.graph.built))
        if self.view.cut:
            text += ' · ' + self.s('nm_cut').format(n=self.view.cut)
        if self.graph.truncated:
            text += ' · ' + self.s('nm_truncated').format(n=self.graph.truncated)
        self.set_status(text)

    def _marked(self) -> set:
        if self._route is None or not self._route.paths:
            return set()
        return {(h.a, h.b) for h in self._route.paths[0].hops}

    # ---------------------------------------------------------------- route search
    def find_route(self):
        dest = model.norm_call(self.dest_var.get())
        if not dest or self._route_ticket:
            return

        def done(ok, error, value):
            self._route_ticket = 0
            if not self._alive:
                return
            if not ok:
                self.route_lbl.configure(text=self.s('nm_refused').format(error=error or '-'))
                return
            self.show_route(model.parse_route(value, dest))
        self._route_ticket = ui_access.core_query_async(self, 'net.route', done, dest=dest, mode='best',
                                                        since_h=SINCE_H, max_hops=12)
        self.route_lbl.configure(text=self.s('nm_waiting') if self._route_ticket else self.s('nm_no_core'))

    def show_route(self, result: model.RouteResult):
        self._route = result
        if not result.paths:
            text = self.s('nm_no_route').format(dest=result.dest)
            if result.nearest:
                text += ' · ' + self.s('nm_nearest').format(call=result.nearest)
        else:
            path = result.paths[0]
            text = self.s('nm_path').format(n=len(path.hops), u=path.uncertain) + ':  ' + model.connect_hint(path)
            if len(result.paths) > 1:
                text += '  (+%d)' % (len(result.paths) - 1)
        self.route_lbl.configure(text=text)
        self.redraw()

    # ---------------------------------------------------------------- view
    def _mode(self):
        self.schema.pack_forget()
        self.list.pack_forget()
        (self.list if self.mode_var.get() == 'list' else self.schema).pack(fill=tk.BOTH, expand=True)

    def _selected(self, call):
        self.dest_var.set(call)

    def _list_selected(self, _event=None):
        sel = self.list.selection()
        if sel:
            self.dest_var.set(self.list.item(sel[0], 'values')[0])


class NetromFrame(_NetFrame):
    """ N177.2: the NET/ROM network only - which nodes lie toward a target or area, and the chain of node connects
    to get there by hand. Nothing is sent: 'copy' puts the chain on the clipboard """
    QUERY = 'net.graph'

    def __init__(self, master, root_win):
        super().__init__(master, root_win)
        s = self.s
        self.graph = model.Graph()
        self.chain = []
        bar = ttk.Frame(self)
        bar.pack(fill=tk.X, padx=2, pady=2)
        ttk.Label(bar, text=s('nm_nr_target')).pack(side=tk.LEFT)
        self.target_var = tk.StringVar(self)
        entry = ttk.Entry(bar, textvariable=self.target_var, width=12)
        entry.pack(side=tk.LEFT, padx=2)
        entry.bind('<Return>', lambda _e: self.find())
        ttk.Button(bar, text=s('nm_route_go'), command=self.find).pack(side=tk.LEFT)
        ttk.Button(bar, text=s('nm_reload'), command=lambda: self.ask(force=True)).pack(side=tk.RIGHT)
        ttk.Label(self, text=s('nm_nr_by_hand'), anchor=tk.W).pack(fill=tk.X, padx=2)
        self.status.pack(side=tk.BOTTOM, fill=tk.X, padx=2)
        pane = ttk.PanedWindow(self, orient=tk.HORIZONTAL)
        pane.pack(fill=tk.BOTH, expand=True)
        left = ttk.LabelFrame(pane, text=s('nm_nr_nodes'))
        self.nodes = _tree(left, [('call', s('nm_c_call'), 100), ('alias', s('nm_c_alias'), 70),
                                  ('km', s('nm_c_km'), 60, tk.E), ('hops', s('nm_c_hops'), 50, tk.E)])
        self.nodes.pack(fill=tk.BOTH, expand=True)
        self.nodes.bind('<<TreeviewSelect>>', self._node_selected)
        pane.add(left, weight=1)
        right = ttk.LabelFrame(pane, text=s('nm_nr_chain'))
        self.links = _tree(right, [('cmd', s('nm_nr_cmd'), 110), ('quality', s('nm_c_quality'), 60, tk.E),
                                   ('cert', s('nm_c_cert'), 90), ('last', s('nm_c_last'), 100)])
        self.links.pack(fill=tk.BOTH, expand=True)
        row = ttk.Frame(right)
        row.pack(fill=tk.X)
        ttk.Button(row, text=s('nm_nr_copy'), command=self.copy).pack(side=tk.LEFT)
        self.chain_lbl = ttk.Label(row, text='', anchor=tk.W)
        self.chain_lbl.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=4)
        pane.add(right, weight=1)

    def query_args(self) -> dict:
        return {'since_h': SINCE_H, 'port_id': -1, 'layers': ['netrom_link', 'netrom_route']}

    def answered(self, value):
        self.graph = model.parse_graph(value)
        nodes = model.netrom_nodes(self.graph)
        self.set_status(self.s('nm_nr_status').format(n=len(nodes), t=_fmt_time(self.graph.built)))
        if self.target_var.get().strip():
            self.find()

    def own(self) -> str:
        calls = self.graph.own_calls()
        return calls[0] if calls else ''

    def find(self):
        text = self.target_var.get().strip()
        if not text:
            return
        hops = model.hops_from(self.graph.own_calls(), [e for e in self.graph.edges if e.layer == 'netrom_link'])
        call = model.norm_call(text)
        if call in model.netrom_nodes(self.graph):
            rows = [(call, 0.0)]
        else:
            rows = model.nearest_nodes(self.graph, model.area_point(text, self.graph))
        _fill(self.nodes, [(c, self.graph.stations[c].alias, km, hops.get(c, '-')) for c, km in rows])
        if rows:
            self.nodes.selection_set('0')
            self.show_chain(rows[0][0])
        else:
            self.show_chain('')

    def _node_selected(self, _event=None):
        sel = self.nodes.selection()
        if sel:
            self.show_chain(self.nodes.item(sel[0], 'values')[0])

    def show_chain(self, dest: str):
        self.chain = model.netrom_chain(self.graph, self.own(), dest) if dest else []
        cmds = model.chain_commands(self.chain)
        _fill(self.links, [(cmd, '-' if e.quality is None else e.quality, self.s('nm_cert_' + e.cert),
                            _fmt_time(e.last)) for cmd, e in zip(cmds, self.chain)])
        if dest and not self.chain:
            self.chain_lbl.configure(text=self.s('nm_nr_no_chain').format(dest=dest))
        else:
            self.chain_lbl.configure(text=' → '.join(cmds))

    def chain_text(self) -> str:
        return '\n'.join(model.chain_commands(self.chain))

    def copy(self):
        text = self.chain_text()
        if text:
            self.clipboard_clear()
            self.clipboard_append(text)


class FwdFrame(_NetFrame):
    """ the BBS forward network (bbs.fwd_net, BBS sketch 4): schema of the boxes and edges, the partner list """
    QUERY = 'bbs.fwd_net'
    VERSION = 'bbs.fwd_version'

    def __init__(self, master, root_win):
        super().__init__(master, root_win)
        s = self.s
        self.net = model.FwdNet()
        bar = ttk.Frame(self)
        bar.pack(fill=tk.X, padx=2, pady=2)
        ttk.Label(bar, text=s('nm_fwd_days')).pack(side=tk.LEFT)
        self.days_var = tk.StringVar(self, value='30')
        days = ttk.Combobox(bar, textvariable=self.days_var, values=('7', '30', '90'), width=4, state='readonly')
        days.pack(side=tk.LEFT, padx=2)
        days.bind('<<ComboboxSelected>>', lambda _e: self.ask(force=True))
        self.mode_var = tk.StringVar(self, value='schema')
        for name in ('schema', 'list'):
            ttk.Radiobutton(bar, text=s('nm_mode_' + name), value=name, variable=self.mode_var, style='Toolbutton',
                            command=self._mode).pack(side=tk.LEFT)
        ttk.Button(bar, text=s('nm_reload'), command=lambda: self.ask(force=True)).pack(side=tk.RIGHT)
        self.status.pack(side=tk.BOTTOM, fill=tk.X, padx=2)
        self.body = ttk.Frame(self)
        self.body.pack(fill=tk.BOTH, expand=True)
        self.schema = NetCanvas(self.body)
        self.list = _tree(self.body, [('call', s('nm_c_call'), 110), ('addr', s('nm_fwd_addr'), 160),
                                      ('n', s('nm_c_n'), 60, tk.E), ('bps', s('nm_c_bps'), 70, tk.E),
                                      ('down', s('nm_c_down'), 100), ('last', s('nm_c_last'), 100)])
        self._mode()

    def query_args(self) -> dict:
        try:
            days = max(1, min(90, int(self.days_var.get())))
        except ValueError:
            days = 30
        return {'days': days, 'partner': ''}

    def answered(self, value):
        self.net = model.parse_fwd_net(value)
        g = self.net.graph
        flt = model.ViewFilter(layers=frozenset(('bbs',)))
        view = model.build_view(g, flt)
        self.schema.show(view)
        per_call = {}
        for e in g.edges:
            for call in (e.a, e.b):
                per_call[call] = per_call.get(call, 0) + e.n
        rows = []
        for call, st in sorted(g.stations.items(), key=lambda x: (-per_call.get(x[0], 0), x[0])):
            p = self.net.partners.get(call, {})
            rows.append((call, st.alias, per_call.get(call, 0), p.get('bps') or '-',
                         _fmt_time(p.get('fail_since')) if p.get('down') else '', _fmt_time(st.last)))
        _fill(self.list, rows)
        text = self.s('nm_fwd_status').format(n=len(view.stations), e=len(view.edges), d=self.net.days)
        if self.net.more:
            text += ' · ' + self.s('nm_fwd_more')
        self.set_status(text)

    def _mode(self):
        self.schema.pack_forget()
        self.list.pack_forget()
        (self.list if self.mode_var.get() == 'list' else self.schema).pack(fill=tk.BOTH, expand=True)
