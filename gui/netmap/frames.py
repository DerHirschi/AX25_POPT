"""
PRIO 101 Netz-Lagebild (SKIZZE_PRIO101.md, N177): the three frames of the building block - each fits into its own
window, the MH tab Netplan and the route audit (one navigation entry each).

    LagebildFrame(master, root_win, compact=False)   net.graph, views all/AX.25/NET/ROM/live (the live edge list
                                                     as layer live), Schema / Liste (Karte: own commit), route
                                                     search net.route; NET/ROM only for comparison, off by default
    NetromFrame(master, root_win)                    NET/ROM: nodes toward a target or area, the core's chain of
                                                     hand connects net.nr_route, NRR check on a click only
    FwdFrame(master, root_win)                       BBS forward network bbs.fwd_net

Data only over query_async (no wait in the Tk thread): a frame asks when shown and again when net.version has a
new version, at most every MIN_ASK_S (the FWD frame: when shown, on reload and on new days); an answer comes as
done() in a later collector round.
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
from gui.netmap.map_view import NetMap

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
    WATCH_VERSION = True            # net.version: asked again when the core's sources changed

    def __init__(self, master, root_win):
        super().__init__(master)
        self._root_win = root_win          # ui_access finds the main window (client, collector) over this
        self._ticket = 0
        self._asked_at = 0.0
        self._version = None               # the last net.version seen (a fingerprint, compared as a whole)
        self._version_ticket = 0
        self._stale = False                # a new version came: a new picture as soon as MIN_ASK_S allows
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
            if self._stale:
                self.ask()
            if self.WATCH_VERSION and not self._version_ticket and self.winfo_viewable():
                self._version_ticket = ui_access.core_query_async(self, 'net.version', self._version_done)
            self._after = self.after(TICK_MS, self._tick)
        except tk.TclError:
            pass                            # the window is going

    def ask(self, force: bool = False):
        if self._ticket:
            return
        now = time.monotonic()
        if not force and now - self._asked_at < MIN_ASK_S:
            return
        self._asked_at = now
        self._ticket = self.send(self._done, self.query_args())
        self._stale = False
        if not self._ticket:
            self.set_status(self.s('nm_no_core'))
            return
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

    def _version_done(self, ok, _error='', value=None):
        """ net.version, a fingerprint of the core's sources, asked without waiting in each tick (R70: no
            snapshot_version outside ui_access, test_gui_snap_versions_s34a): a new one asks for a new picture;
            the first only remembers it (the picture was asked when the frame was shown) """
        self._version_ticket = 0
        if not self._alive or not ok or value is None:
            return
        if self._version is None:
            self._version = value
        elif value != self._version:
            self._version = value
            self._stale = True
            self.ask()

    def send(self, done, args: dict) -> int:
        """ the frame's slow query over core_query_async (the name in the call: test_gui_slow_query_async) """
        raise NotImplementedError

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
        for ticket in (self._ticket, self._version_ticket):
            if ticket:
                ui_access.core_query_cancel(self, ticket)
        self._ticket = self._version_ticket = 0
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


GRAPH_ARGS = {'since_h': SINCE_H, 'port_id': -1, 'layers': ['ax25', 'onward', 'live', 'netrom']}
# the same arguments in both frames: the core keeps one built graph per argument set (spec 7, GRAPH_CACHE_MAX)


class LagebildFrame(_NetFrame):
    def send(self, done, args: dict) -> int:
        return ui_access.core_query_async(self, 'net.graph', done, **args)

    VIEWS = ('all', 'ax25', 'netrom', 'live')
    MODES = ('schema', 'map', 'list')
    COMPACT_MODES = ('schema', 'list')       # the MH window has its own map below the tabs
    POS_SRC = ('userdb', 'aprs', 'locator', 'inventory')    # spec 3: the order of the origins

    def __init__(self, master, root_win, compact: bool = False):
        super().__init__(master, root_win)
        s = self.s
        self._compact = compact
        self.graph = model.Graph()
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
        for name in (self.COMPACT_MODES if compact else self.MODES):
            ttk.Radiobutton(bar, text=s('nm_mode_' + name), value=name, variable=self.mode_var, style='Toolbutton',
                            command=self._mode).pack(side=tk.LEFT)
        self.uncertain_var = tk.BooleanVar(self, value=True)
        self.netrom_var = tk.BooleanVar(self, value=False)      # spec 1.4: NET/ROM off by default, for comparison
        if not compact:
            ttk.Checkbutton(bar, text=s('nm_uncertain'), variable=self.uncertain_var,
                            command=self.redraw).pack(side=tk.LEFT, padx=(8, 0))
            ttk.Checkbutton(bar, text=s('nm_layer_netrom'), variable=self.netrom_var,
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
        self.netmap = None                   # built on the first choice of "Karte" (no tile before)
        self._mode()

    def _legend_text(self) -> str:
        """ two lines - the layers, then the certainties (one line was too wide at 1280 px in RU/UA, +10 % fonts) """
        layers = '  '.join(self.s(key) for what, key in styles.LEGEND if what in styles.LAYERS and what != 'bbs')
        certs = '  '.join(self.s(key) for what, key in styles.LEGEND if what not in styles.LAYERS)
        return layers + '\n' + certs

    # ---------------------------------------------------------------- data
    def query_args(self) -> dict:
        return dict(GRAPH_ARGS)

    def answered(self, value):
        self.graph = model.parse_graph(value)
        self.redraw()

    def flt(self) -> model.ViewFilter:
        layers = set(styles.DEFAULT_LAYERS)
        if self.netrom_var.get():
            layers |= set(model.NETROM_KINDS)
        return model.ViewFilter(view=self.view_var.get(), layers=frozenset(layers),
                                show_uncertain=self.uncertain_var.get(),
                                max_nodes=60 if self._compact else model.MAX_NODES)

    def redraw(self):
        self.view = model.build_view(self.graph, self.flt())
        self.schema.show(self.view, marked=self._marked())
        if self.netmap is not None and self.mode_var.get() == 'map':
            self.netmap.show(self.view, marked=self._marked())
        _fill(self.list, [(call, st.alias, st.typ, '-' if self.view.rings.get(call) is None
                           else self.view.rings[call], _fmt_time(st.last),
                           ('≈' if st.approx else '✓') if st.has_pos else '-')
                          for call, st in self.view.stations.items()])
        text = self.s('nm_status').format(n=len(self.view.stations), e=len(self.view.edges),
                                          t=_fmt_time(self.graph.built))
        if self.view.cut:
            text += ' · ' + self.s('nm_cut').format(n=self.view.cut)
        if self.graph.truncated:
            text += ' · ' + self.s('nm_truncated').format(n=self.graph.truncated)
        if self.netmap is not None and self.mode_var.get() == 'map' and self.netmap.missing:
            text += ' · ' + self.s('nm_map_missing').format(n=self.netmap.missing)
        self.set_status(text)

    def _marked(self) -> set:
        if self._route is None or not self._route.paths:
            return set()
        return {(h.a, h.b) for h in self._route.paths[0].hops}

    # ---------------------------------------------------------------- route search (net.route, spec 5)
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
        self._route_ticket = ui_access.core_query_async(self, 'net.route', done, dest=dest, mode='all',
                                                        since_h=SINCE_H, max_hops=12)
        self.route_lbl.configure(text=self.s('nm_waiting') if self._route_ticket else self.s('nm_no_core'))

    def show_route(self, result: model.RouteResult):
        self._route = result
        if not result.paths:
            text = self.s('nm_no_route').format(dest=result.dest)
            if result.nearest_reason:
                text += ' · ' + self.s('nm_reason_' + result.nearest_reason) \
                    if 'nm_reason_' + result.nearest_reason in REASONS else ''
        else:
            path = result.paths[0]
            text = self.s('nm_path').format(n=len(path.hops), u=path.uncertain) + ':  ' + model.connect_hint(path)
            if len(result.paths) > 1:
                text += '  (+%d)' % (len(result.paths) - 1)
        self.route_lbl.configure(text=text)
        self.redraw()

    # ---------------------------------------------------------------- view
    def _mode(self):
        mode = self.mode_var.get()
        for widget in (self.schema, self.list, self.netmap):
            if widget is not None:
                widget.pack_forget()
        if mode == 'map' and not self._compact:
            if self.netmap is None:
                self.netmap = NetMap(self.body, self._root_win, on_select=self._selected)
            self.netmap.pack(fill=tk.BOTH, expand=True)
            if self.view is not None:
                self.redraw()
        else:
            (self.list if mode == 'list' else self.schema).pack(fill=tk.BOTH, expand=True)

    def origin_text(self, call) -> str:
        src = self.netmap.origin(call) if self.netmap is not None else ''
        if not src:
            return ''
        name = self.s('nm_src_' + src) if src in self.POS_SRC else src
        return self.s('nm_map_origin').format(call=call, src=name)

    def _selected(self, call):
        self.dest_var.set(call)
        if self.netmap is not None and self.mode_var.get() == 'map':
            self.route_lbl.configure(text=self.origin_text(call))

    def _list_selected(self, _event=None):
        sel = self.list.selection()
        if sel:
            self.dest_var.set(self.list.item(sel[0], 'values')[0])


# reasons of a search without result (spec 5.3, 6.4) and of a chain link (spec 6.2) that have a text
REASONS = frozenset('nm_reason_' + r for r in ('no_route', 'not_in_table', 'limit', 'no_start', 'no_dest',
                                                'nr_link_up', 'nodes_heard', 'nr_reported', 'nrr_way', 'live_seen',
                                                'live_text'))


def _args_text(args: dict) -> str:
    """ the arguments of a link reason as plain 'name value' pairs (times as clock time) """
    out = []
    for key in sorted(args):
        value = args[key]
        if key == 'last':
            value = _fmt_time(value)
        out.append(f'{key} {value}')
    return ', '.join(out)


class NetromFrame(_NetFrame):
    """ N177.2, spec 6: the NET/ROM network - which nodes lie toward a target or area (positions of net.graph),
    and the core's chain of hand connects to one of them (net.nr_route). Nothing is sent: 'copy' puts the chain
    on the clipboard; the NRR check (routing.trace, spec 6.6) only on its button """
    def send(self, done, args: dict) -> int:
        return ui_access.core_query_async(self, 'net.graph', done, **args)


    def __init__(self, master, root_win):
        super().__init__(master, root_win)
        s = self.s
        self.graph = model.Graph()
        self.result = None                  # NrResult of the last chain search
        self.chain = None                   # NrChain shown
        self._nr_ticket = 0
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
        top = ttk.Frame(right)
        top.pack(fill=tk.X)
        self.chain_var = tk.StringVar(self)
        self.chain_box = ttk.Combobox(top, textvariable=self.chain_var, state='readonly', width=22)
        self.chain_box.pack(side=tk.LEFT)
        self.chain_box.bind('<<ComboboxSelected>>', lambda _e: self.show_chain(self.chain_box.current()))
        self.nrr_btn = ttk.Button(top, text=s('nm_nr_nrr'), command=self.nrr_check, state='disabled')
        self.nrr_btn.pack(side=tk.RIGHT)
        self.links = _tree(right, [('cmd', s('nm_nr_cmd'), 100), ('alias', s('nm_c_alias'), 60),
                                   ('cert', s('nm_c_cert'), 80), ('reason', s('nm_c_reason'), 200)])
        self.links.pack(fill=tk.BOTH, expand=True)
        row = ttk.Frame(right)
        row.pack(fill=tk.X)
        ttk.Button(row, text=s('nm_nr_copy'), command=self.copy).pack(side=tk.LEFT)
        self.chain_lbl = ttk.Label(row, text='', anchor=tk.W)
        self.chain_lbl.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=4)
        pane.add(right, weight=2)

    def query_args(self) -> dict:
        return dict(GRAPH_ARGS)

    def answered(self, value):
        self.graph = model.parse_graph(value)
        nodes = model.netrom_nodes(self.graph)
        self.set_status(self.s('nm_nr_status').format(n=len(nodes), t=_fmt_time(self.graph.built)))

    def find(self):
        """ an area (locator) gives the nearest known nodes, the first is searched; a call or alias is searched
        as it is (the core resolves an alias, spec 6.3) """
        text = self.target_var.get().strip()
        if not text:
            return
        hops = model.hops_from(self.graph.own_calls(),
                               [e for e in self.graph.edges if e.layer in model.NETROM_KINDS])
        call = model.norm_call(text)
        point = None if call in self.graph.stations else model.area_point(text, self.graph)
        rows = model.nearest_nodes(self.graph, point) if point is not None else []
        if not rows:
            rows = [(call, '-')]
        _fill(self.nodes, [(c, getattr(self.graph.stations.get(c), 'alias', ''), km, hops.get(c, '-'))
                           for c, km in rows])
        self.nodes.selection_set('0')
        self.search(rows[0][0])

    def _node_selected(self, _event=None):
        sel = self.nodes.selection()
        if sel:
            dest = self.nodes.item(sel[0], 'values')[0]
            if not self.result or dest not in (self.result.dest, self.result.resolved):
                self.search(dest)

    def search(self, dest: str):
        if self._nr_ticket:
            return

        def done(ok, error, value):
            self._nr_ticket = 0
            if not self._alive:
                return
            if not ok:
                self.chain_lbl.configure(text=self.s('nm_refused').format(error=error or '-'))
                return
            self.show_result(model.parse_nr_route(value, dest))
        self._nr_ticket = ui_access.core_query_async(self, 'net.nr_route', done, dest=dest, mode='all',
                                                     since_h=SINCE_H, max_links=8)
        self.chain_lbl.configure(text=self.s('nm_waiting') if self._nr_ticket else self.s('nm_no_core'))

    def show_result(self, result: model.NrResult):
        self.result = result
        self.chain_box.configure(values=[self.s('nm_nr_chain_n').format(i=i + 1, mode=c.mode or '-',
                                                                           n=len(c.links))
                                         for i, c in enumerate(result.chains)])
        self.nrr_btn.configure(state='normal' if result.nrr_possible and result.nrr_node else 'disabled')
        if result.ambiguous:
            _fill(self.nodes, [(c, getattr(self.graph.stations.get(c), 'alias', ''), '-', '-')
                               for c in result.ambiguous])
            self.chain_var.set('')
            _fill(self.links, [])
            self.chain = None
            self.chain_lbl.configure(text=self.s('nm_nr_ambiguous').format(dest=result.dest,
                                                                          calls=', '.join(result.ambiguous)))
            return
        if not result.chains:
            self.chain_var.set('')
            _fill(self.links, [])
            self.chain = None
            text = self.s('nm_nr_no_chain').format(dest=result.resolved or result.dest)
            key = 'nm_reason_' + result.nearest_reason
            if key in REASONS:
                text += ' · ' + self.s(key)
            if result.nearest:
                text += ' · ' + self.s('nm_nearest').format(call=result.nearest)
            self.chain_lbl.configure(text=text)
            return
        self.chain_box.current(0)
        self.show_chain(0)

    def show_chain(self, index: int):
        if self.result is None or not 0 <= index < len(self.result.chains):
            return
        self.chain = self.result.chains[index]
        rows = []
        for link in self.chain.links:
            key = 'nm_reason_' + link.reason
            reason = self.s(key) if key in REASONS else link.reason
            if link.args:
                reason += ' (' + _args_text(link.args) + ')'
            rows.append((link.connect, link.alias, self.s('nm_cert_' + link.cert), reason))
        _fill(self.links, rows)
        text = ' → '.join(self.chain.steps)
        if self.chain.uncertain:
            text += '  ' + self.s('nm_nr_has_uncertain')
        self.chain_lbl.configure(text=text)

    def chain_text(self) -> str:
        return '\n'.join(self.chain.steps) if self.chain is not None else ''

    def copy(self):
        text = self.chain_text()
        if text:
            self.clipboard_clear()
            self.clipboard_append(text)

    def nrr_check(self):
        """ spec 6.6: on this click only - the existing command routing.trace sends the NRR frames """
        if self.result is None or not self.result.nrr_possible or not self.result.nrr_node:
            return
        node = self.result.nrr_node

        def done(ok, error, _value):
            if self._alive:
                self.set_status(self.s('nm_nr_nrr_sent').format(dest=node) if ok
                                else self.s('nm_refused').format(error=error or '-'))
        if not ui_access.core_call_result(self, 'routing.trace', done, dest=node):
            self.set_status(self.s('nm_no_core'))


class FwdFrame(_NetFrame):
    """ the BBS forward network (bbs.fwd_net, BBS sketch 4): schema of the boxes and edges, the partner list """
    WATCH_VERSION = False           # no version snapshot: asked when shown, on reload and on new days

    def send(self, done, args: dict) -> int:
        return ui_access.core_query_async(self, 'bbs.fwd_net', done, **args)

    def __init__(self, master, root_win):
        super().__init__(master, root_win)
        s = self.s
        self.net = model.FwdNet()
        self.marked = ''                # a partner to mark (mark(); kept for answers that come later)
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
        self._view = None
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
        view = self._view = model.build_view(g, flt)
        self.schema.show(view, selected=self.marked)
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
        self._mark_row()
        text = self.s('nm_fwd_status').format(n=len(view.stations), e=len(view.edges), d=self.net.days)
        if self.net.more:
            text += ' · ' + self.s('nm_fwd_more')
        self.set_status(text)

    def mark(self, call: str):
        """ mark one box (DEV-BBS 'Routen im Audit zeigen': the partner) - chosen in the list, selected in the schema;
            an answer still on the way marks it when it comes. '' takes the mark away """
        self.marked = str(call or '').strip().upper()
        if self._view is not None:
            self.schema.show(self._view, selected=self.marked)
        self._mark_row()

    def _mark_row(self):
        hit = next((iid for iid in self.list.get_children('')
                    if self.marked and str(self.list.item(iid, 'values')[0]) == self.marked), None)
        if hit is None:
            self.list.selection_remove(*self.list.selection())
            return
        self.list.selection_set(hit)
        self.list.see(hit)

    def _mode(self):
        self.schema.pack_forget()
        self.list.pack_forget()
        (self.list if self.mode_var.get() == 'list' else self.schema).pack(fill=tk.BOTH, expand=True)
