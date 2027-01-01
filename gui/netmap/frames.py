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
from collections.abc import Mapping
import tkinter as tk
from tkinter import ttk

from cfg.logger_config import logger
from cfg.popt_config import POPT_CFG
from fnc.str_fnc import get_strTab
from gui.gui_classes.guiCL_popup import popup_menu
from gui.gui_classes.guiCL_info import elide
from gui.gui_classes.guiCL_tooltip import Tooltip
from gui.guiMain import ui_access
from gui.guiMain.ask_again import AskAgain
from gui.netmap import model, styles
from gui.netmap.canvas import LegendBox, NetCanvas
from gui.netmap.chain_panel import Chain, ChainPanel, dial_of
from gui.netmap.map_view import NetMap
from gui.gui_classes.guiCL_wrap import follow_wrap
import fnc.date_fmt as date_fmt  # PRIO 184 (rest d): the date format of the GUI

TICK_MS = 2000              # look for a new version
MIN_ASK_S = 15.0            # net.graph is slow (JobRunner): not more often than this
SINCE_H = 24
SPANS = (('24h', 24), ('7d', 168), ('30d', 720))   # A1 (R71): the time span of net.graph (since_h, at most 720)
DEPTHS = ('1', '2', '3')                           # net.graph: depth of the surroundings of one call (at most 3)


def _fmt_time(ts) -> str:
    if not ts:
        return '-'
    try:
        return date_fmt.strftime('%d.%m. %H:%M', time.localtime(float(ts)))
    except (TypeError, ValueError, OverflowError, OSError):
        return '-'



def _text_chars(texts, font='TkTextFont') -> int:
    """ GUI-2-175: the width in characters (width=) a combobox needs for its longest text in its font - len()
        takes every letter as wide as '0'; one character of room for the field's padding """
    import math
    import tkinter.font as tkfont
    try:
        named = tkfont.nametofont(font)
        return max(1, math.ceil(max(named.measure(str(t)) for t in texts) / (named.measure('0') or 1)) + 1)
    except (tk.TclError, RuntimeError, ValueError):     # no Tk root (or no texts): the count of letters
        return max([len(str(t)) for t in texts] or [6])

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
        self._again = False                # a forced ask while one was on the way (a filter changed): after it
        self._after = None
        self._alive = True
        self.answer = None                 # the last answer (kept over a refusal)
        self._fail_again = AskAgain()      # NETMAP-LEER (R73): no answer - asked again after a growing wait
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
            elif self._fail_again.pending and self._fail_again.due():
                self.ask(force=True)        # the last ask had no answer: unknown, not empty for good
            if self.WATCH_VERSION and not self._version_ticket and self.winfo_viewable():
                self._version_ticket = ui_access.core_query_async(self, 'net.version', self._version_done)
            self._after = self.after(TICK_MS, self._tick)
        except tk.TclError:
            pass                            # the window is going

    def ask(self, force: bool = False):
        if self._ticket:
            self._again = self._again or force      # the filter changed meanwhile: asked again after the answer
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
        if self._again:
            self._again = False
            self.ask(force=True)            # an answer for the old filter: drawn, the new one is on the way
        if not ok:
            self._fail_again.failed()
            self.set_status(self.s('nm_refused').format(error=error or '-'))
            self.refused(error)
            return
        self._fail_again.answered()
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

    def refused(self, error):
        """ the query failed or was refused; the last picture stays (NETMAP-LEER: unknown, not empty) """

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
        self._asked_args = dict(args)
        return ui_access.core_query_async(self, 'net.graph', done, **args)

    VIEWS = ('all', 'ax25', 'netrom', 'live')
    KEEP_FILTERS = False                     # R72 #14: LagebildWinFrame (the Netz window) keeps them
    MODES = ('schema', 'map', 'list')
    COMPACT_MODES = ('schema', 'list')       # the MH window has its own map below the tabs
    POS_SRC = ('userdb', 'aprs', 'locator', 'inventory')    # spec 3: the order of the origins

    def __init__(self, master, root_win, compact: bool = False):
        super().__init__(master, root_win)
        s = self.s
        self._compact = compact
        self.graph = model.Graph()
        self._route = None                   # RouteResult of the last search, on the port of the filter
        self._route_all = None               # ... as net.route gave it (every port)
        self._route_ticket = 0
        self._asked_args = None              # the args of the net.graph on the way
        self._graph_args = None              # R83: the args the picture shown was asked with (not the typed filter)
        self._station_call = ''              # the station the details line is about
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
        # A4 (R71): the BBS partners (bbs.fwd_net) as a layer, dash-dot violet, off by default
        self.bbs_var = tk.BooleanVar(self, value=False)
        # NETX 3.5.1: what other boxes reported (net.graph layer 'rep', admin), off by default, never mixed in
        self.rep_var = tk.BooleanVar(self, value=False)
        self._bbs_ticket = 0
        self._bbs = None                    # model.FwdNet of the last bbs.fwd_net answer
        ttk.Button(bar, text=s('nm_reload'), command=self.reload).pack(side=tk.RIGHT)
        self.span_var = tk.IntVar(self, value=SINCE_H)
        self.port_var = tk.StringVar(self, value=s('nm_f_port_all'))
        self.near_var = tk.StringVar(self)
        self.depth_var = tk.StringVar(self, value=DEPTHS[0])
        self._ports = set()                  # the ports seen in the answers (net.graph knows no port list)
        if not compact:
            self._build_filters()
        find = ttk.Frame(self)
        find.pack(fill=tk.X, padx=2)
        ttk.Label(find, text=s('nm_route_to')).pack(side=tk.LEFT)
        self.dest_var = tk.StringVar(self)
        entry = ttk.Entry(find, textvariable=self.dest_var, width=12)
        entry.pack(side=tk.LEFT, padx=2)
        entry.bind('<Return>', lambda _e: self.find_route())
        ttk.Button(find, text=s('nm_route_go'), command=self.find_route).pack(side=tk.LEFT)
        # A2 (R71): the found way or the chosen station into the connect dialog / clipboard - nothing is sent
        self.connect_btn = ttk.Button(find, text=s('nm_connect'), command=self.connect, state='disabled')
        self.connect_btn.pack(side=tk.LEFT, padx=(4, 0))
        self.copy_btn = ttk.Button(find, text=s('nm_nr_copy'), command=self.copy, state='disabled')
        self.copy_btn.pack(side=tk.LEFT)
        self.route_lbl = ttk.Label(find, text='', anchor=tk.W)
        self.route_lbl.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=4)
        self._route_text = ''               # the whole way line; the label may show it cut with … (set_route_text)
        self.route_lbl.bind('<Configure>', self._fit_route_text, add='+')
        Tooltip(self.route_lbl, self._route_tip)
        self._station_ticket = 0
        self.station = None                  # the last net.station answer (dict) of the chosen station
        self.station_lbl = ttk.Label(self, text='', anchor=tk.W)
        if not compact:
            self.station_lbl.pack(fill=tk.X, padx=2)
        self.status.pack(side=tk.BOTTOM, fill=tk.X, padx=2)
        self.body = ttk.Frame(self)
        self.body.pack(fill=tk.BOTH, expand=True)
        self.legend = None                   # A5: the drawn legend over the picture, made when first asked for
        self.schema = NetCanvas(self.body, on_select=self._selected, compact=compact, tip_text=self.tip_text,
                                on_menu=self._station_menu)
        self.list = _tree(self.body, [('call', s('nm_c_call'), 110), ('alias', s('nm_c_alias'), 80),
                                      ('typ', s('nm_c_typ'), 70), ('ring', s('nm_c_hops'), 50, tk.E),
                                      ('last', s('nm_c_last'), 100), ('pos', s('nm_c_pos'), 70)])
        self.list.bind('<<TreeviewSelect>>', self._list_selected)
        self.netmap = None                   # built on the first choice of "Karte" (no tile before)
        self._keep = False                   # R72 #14: only the Netz window keeps its filters (LagebildWinFrame)
        if self.KEEP_FILTERS and not compact:
            self._load_filters()
        self._mode()
        self._keep = self.KEEP_FILTERS and not compact

    # ---------------------------------------------------------------- kept filters (R72 list check #14)
    def _load_filters(self):
        try:
            area = ui_access.mirror_of(self).get_CFG_by_key('gui_main_parm') or {}
            kept = model.normalize_filters(area.get(model.FILTER_CFG_KEY))
        except Exception as ex:     # noqa: BLE001 - no config: the factory values
            logger.warning(f'Lagebild: filters not read: {ex!r}')
            return
        self.view_var.set(kept['view'])
        self.mode_var.set(kept['mode'])
        self.uncertain_var.set(kept['uncertain'])
        self.netrom_var.set(kept['netrom'])
        self.bbs_var.set(kept['bbs'])
        self.rep_var.set(kept['rep'])
        self.span_var.set(kept['span'])
        self.depth_var.set(kept['depth'])
        if kept['port'] >= 0:
            self._ports.add(kept['port'])
            self.port_var.set(str(kept['port']))
            self.port_box.configure(values=(self.s('nm_f_port_all'),) + tuple(str(p) for p in sorted(self._ports)))
        if kept['legend']:
            self.legend_var.set(True)
            self.toggle_legend()

    def current_filters(self) -> dict:
        port = self.port_id()
        return model.normalize_filters({
            'view': self.view_var.get(), 'mode': self.mode_var.get(), 'uncertain': bool(self.uncertain_var.get()),
            'netrom': bool(self.netrom_var.get()), 'bbs': bool(self.bbs_var.get()), 'span': int(self.span_var.get()),
            'port': port if port >= 0 else -1, 'depth': self.depth_var.get(), 'rep': bool(self.rep_var.get()),
            'legend': bool(getattr(self, 'legend_var', None) and self.legend_var.get())})

    def keep_filters(self):
        """ the filters into the GUI config (mirror), only when they changed; the MH tab keeps nothing """
        if not self._keep:
            return
        now = self.current_filters()
        try:
            area = ui_access.mirror_of(self).get_CFG_by_key('gui_main_parm') or {}
            if model.normalize_filters(area.get(model.FILTER_CFG_KEY)) != now:
                ui_access.gui_cfg_merge(self, 'gui_main_parm', {model.FILTER_CFG_KEY: now})
        except Exception as ex:     # noqa: BLE001 - not kept: only this window has them
            logger.warning(f'Lagebild: filters not kept: {ex!r}')

    def _build_filters(self):
        """ A1 (R71, SKIZZE_PRIO101 1.1/1.4): time span, port, surroundings of a call with depth - net.graph's
            since_h, port_id, call and depth; each change asks again at once """
        s = self.s
        row = self.filter_row = ttk.Frame(self)
        row.pack(fill=tk.X, padx=2, pady=(0, 2))
        ttk.Label(row, text=s('nm_f_span')).pack(side=tk.LEFT)
        for key, hours in SPANS:
            ttk.Radiobutton(row, text=s('nm_span_' + key), value=hours, variable=self.span_var, style='Toolbutton',
                            command=self.filter_changed).pack(side=tk.LEFT)
        # GUI-2-175: 6 px before the labels (8 before), the port box as wide as its texts in its font - 'all' of
        # the language or a port up to 255 (width 6 was too wide in ES, too narrow for PL 'wszystkie')
        ttk.Label(row, text=s('nm_f_port')).pack(side=tk.LEFT, padx=(6, 2))
        self.port_box = ttk.Combobox(row, textvariable=self.port_var, state='readonly',
                                     width=_text_chars((s('nm_f_port_all'), '255')), values=(s('nm_f_port_all'),))
        self.port_box.pack(side=tk.LEFT)
        self.port_box.bind('<<ComboboxSelected>>', lambda _e: self.filter_changed())
        ttk.Label(row, text=s('nm_f_near')).pack(side=tk.LEFT, padx=(6, 2))
        near = ttk.Entry(row, textvariable=self.near_var, width=9)     # a call with SSID (NETX: room for 'rep')
        near.pack(side=tk.LEFT)
        near.bind('<Return>', lambda _e: self.filter_changed())
        ttk.Label(row, text=s('nm_f_depth')).pack(side=tk.LEFT, padx=(4, 2))
        depth = ttk.Combobox(row, textvariable=self.depth_var, state='readonly', width=2, values=DEPTHS)
        depth.pack(side=tk.LEFT)
        depth.bind('<<ComboboxSelected>>', lambda _e: self.filter_changed() if self.near_var.get().strip() else None)
        # KOORDINATION>GUI-2-175 (R82): a toolbutton - as a button 61 px wide in classic for one sign, the row was
        # up to 48 px too wide in the route audit pane (classic, +10 %, PT/RU/ES at 1280)
        clear = ttk.Button(row, text='×', width=2, style='Toolbutton', command=self.near_clear)
        clear.pack(side=tk.LEFT, padx=(2, 0))
        Tooltip(clear, lambda: s('nm_f_near_clear'))
        self.legend_var = tk.BooleanVar(self, value=False)
        ttk.Checkbutton(row, text=s('nm_legend'), variable=self.legend_var, style='Toolbutton',
                        command=self.toggle_legend).pack(side=tk.RIGHT)
        # A4: in this row, the bar above is full at 1280 px (fit test, clam, +10 % fonts); GUI-2-175: a toolbutton as
        # legend and 'rep' beside it (no check box: the row was too wide in the route audit pane)
        ttk.Checkbutton(row, text=s('nm_layer_bbs'), variable=self.bbs_var, style='Toolbutton',
                        command=self.toggle_bbs).pack(side=tk.RIGHT, padx=(0, 2))
        # NETX: a toolbutton like the legend - the row is full in the route audit pane (fit, classic, +10 %)
        rep = ttk.Checkbutton(row, text=s('nm_layer_rep'), variable=self.rep_var, style='Toolbutton',
                              command=self.toggle_rep)
        rep.pack(side=tk.RIGHT, padx=(0, 2))
        Tooltip(rep, lambda: s('nm_layer_rep_tip'))

    def toggle_rep(self):
        """ NETX: the reported layer is asked of the core only while it is on (its own argument set) """
        self.keep_filters()
        self.ask(force=True)

    def toggle_legend(self):
        """ A5 (R71): the legend over the picture instead of the two text lines """
        if self.legend is None:
            self.legend = LegendBox(self.body, self.s, on_hide=lambda: self.legend_var.set(False))
        if self.legend_var.get():
            self.legend.show()
        else:
            self.legend.hide()
        self.keep_filters()

    def reload(self):
        self.ask(force=True)
        if self.bbs_var.get():
            self.ask_bbs()

    def toggle_bbs(self):
        if self.bbs_var.get() and self._bbs is None:
            self.ask_bbs()
        self.redraw()

    def ask_bbs(self):
        if self._bbs_ticket:
            return                          # without a BBS the query is refused: the layer stays empty

        def done(ok, _error, value):
            self._bbs_ticket = 0
            if not self._alive:
                return
            if ok:
                self._bbs = model.parse_fwd_net(value)
                self.redraw()
        self._bbs_ticket = ui_access.core_query_async(self, 'bbs.fwd_net', done, days=30, partner='')

    def bbs_layer(self, graph) -> model.Graph:
        """ the graph with the own box's forward partners as 'bbs' edges (A4); the own box hangs at the own node
            when the picture does not know it """
        net = self._bbs
        if net is None or not net.partners:
            return graph
        own = next((c for c, st in net.graph.stations.items() if st.typ == model.OWN), '')
        if not own:
            return graph
        out = model.Graph(graph.version, graph.built, graph.truncated, dict(graph.stations), list(graph.edges))
        if own not in out.stations:
            out.stations[own] = model.Station(own, typ='bbs')
            for node in graph.own_calls()[:1]:
                out.edges.append(model.Edge(node, own, 'bbs', 'proven', None, 1, dir='both'))
        for call, p in sorted(net.partners.items()):
            if call == own:
                continue
            if call not in out.stations:
                out.stations[call] = model.Station(call, typ='bbs')
            runs = p.get('runs')
            out.edges.append(model.Edge(own, call, 'bbs', 'proven', p.get('last_good'),
                                        max(1, runs if isinstance(runs, int) else 1), dir='both'))
        return out

    def filter_changed(self):
        self.keep_filters()
        if self._route_all is not None and hasattr(self, 'route_lbl'):
            self.show_route(self._route_all)            # R83: the way under the same port filter as the picture
        self.ask(force=True)

    def near_clear(self):
        if self.near_var.get():
            self.near_var.set('')
            self.filter_changed()

    def mark(self, call: str):
        """ a jump to one station (route audit show_area, 'im Lagebild zeigen', FWD 'Lagebild'): its surroundings,
            chosen as route target. '' (the audit opened without a call) keeps the filter the user set """
        call = model.norm_call(call)
        if not call:
            return
        self.dest_var.set(call)
        self.schema.selected = call
        if hasattr(self, 'filter_row'):
            self.show_near(call)
        else:
            self.redraw()

    def show_near(self, call: str):
        """ the surroundings of one call (right-click menu, jumps from other windows) """
        self.near_var.set(model.norm_call(call))
        self.filter_changed()

    def port_id(self) -> int:
        try:
            return int(self.port_var.get())
        except ValueError:
            return -1                       # 'all'

    # ---------------------------------------------------------------- data
    def query_args(self) -> dict:
        args = dict(GRAPH_ARGS, since_h=int(self.span_var.get()), port_id=self.port_id())
        if self.rep_var.get():
            args['layers'] = list(GRAPH_ARGS['layers']) + ['rep']
        near = model.norm_call(self.near_var.get())
        if near:
            args.update(call=near, depth=int(self.depth_var.get()))
        return args

    def answered(self, value):
        if self._graph_args is not None and self._asked_args != self._graph_args:
            self._drop_station()        # R83 (user): a new filter - no details of a station chosen before
        self._graph_args = self._asked_args
        self.graph = model.parse_graph(value)
        self._ports |= {e.port for e in self.graph.edges if isinstance(e.port, int) and 0 <= e.port <= 255}
        if hasattr(self, 'port_box'):
            self.port_box.configure(values=(self.s('nm_f_port_all'),) + tuple(str(p) for p in sorted(self._ports)))
        self.redraw()

    def refused(self, error):
        """ R83 (user): a refused or failed picture for a filter other than the one shown (surroundings, port,
        span changed): the old picture goes - it would stand for the new filter. The same filter (a tick): kept """
        args = self.query_args()
        if self._graph_args is None or args == self._graph_args:
            return
        self._graph_args = args
        self.graph = model.Graph()
        self.redraw()
        self.set_status(self.s('nm_refused').format(error=error or '-'))

    def shown_center(self) -> str:
        """ the call of 'surroundings of' the picture shown was asked with ('' all) """
        return str((self._graph_args or {}).get('call') or '')

    def shown_port(self) -> int:
        """ the port filter of the picture shown (-1 all) """
        try:
            return int((self._graph_args or {}).get('port_id', -1))
        except (TypeError, ValueError):
            return -1

    def shown_depth(self) -> int:
        try:
            return int((self._graph_args or {}).get('depth') or 0)
        except (TypeError, ValueError):
            return 0

    # ---------------------------------------------------------------- tooltips and menu of the schema (A3)
    def tip_text(self, kind, obj) -> str:
        s = self.s
        if kind == 'station':
            st = self.graph.stations.get(obj)
            if st is None:
                return ''
            lines = [f'{st.alias}:{obj}' if st.alias else obj, f"{s('nm_c_typ')}: {st.typ}",
                     f"{s('nm_c_last')}: {_fmt_time(st.last)}"]
            if st.has_pos:
                src = s('nm_src_' + st.pos_src) if st.pos_src in self.POS_SRC else (st.pos_src or '-')
                lines.append(f"{s('nm_c_pos')}: {src}" + (' (≈)' if st.approx else ''))
            return '\n'.join(lines)
        e = obj
        key = dict(styles.LEGEND).get(e.layer, '')
        lines = [f'{e.a} – {e.b}', s(key) if key else e.layer,
                 s(styles.edge_style(e.layer, e.cert, e.n).tip_key)]
        if e.layer == 'onward' and e.kind == 'netrom':
            lines.append(s('nm_tip_maybe_netrom'))           # spec 3.3 rule 1: reported, probably NET/ROM
        reports = self.graph.reported.get((min(e.a, e.b), max(e.a, e.b)), ()) if self.rep_var.get() else ()
        if e.layer == 'rep':
            lines += [self.rep_text(r) for r in reports if r.shown and r.kind == e.kind][:3]
            return '\n'.join(lines)
        # NETX 3.5.1: an own edge wins the picture; what others reported of the pair only here
        lines += [s('nm_tip_rep_also').format(text=self.rep_text(r)) for r in reports if not r.shown][:3]
        facts = [s('nm_tip_seen').format(n=e.n)]
        if isinstance(e.port, int) and e.port >= 0:
            facts.append(f'Port {e.port}')
        if e.rtt_ms:
            facts.append(f'RTT {e.rtt_ms} ms')
        facts.append(_fmt_time(e.last))
        lines.append(' · '.join(facts))
        return '\n'.join(lines)

    def rep_text(self, r) -> str:
        """ one report: by, as of, signed, state, medium, ok %, hops - calls and numbers only """
        s = self.s
        parts = [s('nm_tip_rep_by').format(by=r.by or '?', t=_fmt_time(r.asof)),
                 s('nm_rep_signed' if r.signed else 'nm_rep_unsigned'), s('nm_rep_' + r.state)]
        if r.medium:
            parts.append(s('nm_rep_radio' if r.medium == 'R' else 'nm_rep_ip'))
        if r.ok_pct is not None:
            parts.append(f'{r.ok_pct} %')
        if r.hops is not None:
            parts.append(s('nm_rep_hops').format(n=r.hops))
        return ' · '.join(parts)

    def _station_menu(self, call, event):
        """ right click on a station: the way there, its surroundings; on the empty canvas: all again """
        menu = tk.Menu(self, tearoff=0)
        if call:
            menu.add_command(label=self.s('nm_menu_route').format(call=call), command=lambda: self.route_to(call))
            if not self._compact:
                menu.add_command(label=self.s('nm_menu_near').format(call=call), command=lambda: self.show_near(call))
        if not self._compact and self.near_var.get():
            menu.add_command(label=self.s('nm_f_near_clear'), command=self.near_clear)
        menu.add_command(label=self.s('nm_zoom_fit'), command=self.schema.zoom_fit)
        popup_menu(menu, event.x_root, event.y_root, once=True)       # keeps the grab on X11: a click beside closes it

    def route_to(self, call: str):
        self.dest_var.set(call)
        self.find_route()

    # ---------------------------------------------------------------- station and connect (A2)
    def connect_text(self) -> tuple:
        """ (call with its digis, port) for the connect dialog: the found way (own call left out), else the chosen
            station directly; ('', -1) without """
        if self._route is not None and self._route.paths:
            path = self._route.paths[0]
            calls = path.calls[1:]
            if calls:
                return ' '.join([calls[-1]] + calls[:-1]), path.port
        call = model.norm_call(self.dest_var.get())
        return (call, -1) if call and call in self.graph.stations else ('', -1)

    def connect(self):
        from gui.netmap.open import connect_dialog
        call, port = self.connect_text()
        if call:
            connect_dialog(self._root_win, call, port)

    def copy(self):
        if self._route is not None and self._route.paths:
            text = model.connect_hint(self._route.paths[0])
        else:
            text = self.connect_text()[0]
        if text:
            self.clipboard_clear()
            self.clipboard_append(text)

    def _buttons(self):
        state = 'normal' if self.connect_text()[0] else 'disabled'
        for btn in (self.connect_btn, self.copy_btn):
            btn.configure(state=state)

    def ask_station(self, call: str):
        """ net.station of the chosen station (short query, without waiting): one line of details """
        if self._compact or not call:
            return
        self._station_call = call
        if self._station_ticket:
            ui_access.core_query_cancel(self, self._station_ticket)

        def done(ok, error, value):
            self._station_ticket = 0
            if not self._alive:
                return
            self.station = value if ok and isinstance(value, Mapping) else None
            self.station_lbl.configure(text=self.station_text(call) if ok else
                                       self.s('nm_refused').format(error=error or '-'))
        self._station_ticket = ui_access.core_query_async(self, 'net.station', done, call=call)
        self.station_lbl.configure(text=self.s('nm_waiting') if self._station_ticket else self.s('nm_no_core'))

    def station_text(self, call) -> str:
        st = self.station
        if not st or not st.get('known'):
            return self.s('nm_st_unknown').format(call=call)
        s = self.s
        name = f"{st.get('alias')}:{st.get('call')}" if st.get('alias') else str(st.get('call') or call)
        parts = [name, str(st.get('typ') or '-'),
                 s('nm_st_sources').format(src=', '.join(str(x) for x in st.get('sources') or ()) or '-'),
                 f"{s('nm_c_last')} {_fmt_time(st.get('last'))}",
                 s('nm_st_edges').format(n=st.get('edges_total') or 0)]
        nrr = st.get('nrr')
        if isinstance(nrr, Mapping):
            parts.append(f"NRR {nrr.get('status') or '-'} {nrr.get('rtt_ms') or 0} ms")
        return ' · '.join(parts)

    def flt(self) -> model.ViewFilter:
        layers = set(styles.DEFAULT_LAYERS)
        if self.netrom_var.get():
            layers |= set(model.NETROM_KINDS)
        if self.bbs_var.get():
            layers.add('bbs')
        if self.rep_var.get():
            layers.add('rep')
        return model.ViewFilter(view=self.view_var.get(), layers=frozenset(layers),
                                show_uncertain=self.uncertain_var.get(), center=self.shown_center(),
                                port=self.shown_port(),
                                depth=self.shown_depth(), max_nodes=60 if self._compact else model.MAX_NODES)

    def redraw(self):
        self.keep_filters()                 # view, layers: kept when they changed
        graph = self.bbs_layer(self.graph) if self.bbs_var.get() else self.graph
        self.view = model.build_view(graph, self.flt())
        self.schema.show(self.view, marked=self._marked(), nearest=self._nearest())
        if self.netmap is not None and self.mode_var.get() == 'map':
            self.netmap.show(self.view, marked=self._marked())
        _fill(self.list, [(call, st.alias, st.typ, '-' if self.view.rings.get(call) is None
                           else self.view.rings[call], _fmt_time(st.last),
                           ('≈' if st.approx else '✓') if st.has_pos else '-')
                          for call, st in self.view.stations.items()])
        self._keep_station()
        if self.view.no_hit:
            # R83 (user): no hit - said in the details line and the status, the list and pictures are empty
            text = self.s('nm_no_hit').format(call=self.view.no_hit) if self.view.no_hit_port < 0 else \
                self.s('nm_no_hit_port').format(call=self.view.no_hit, port=self.view.no_hit_port)
            self.station_lbl.configure(text=text)
            self.set_status(text)
            return
        text = self.s('nm_status').format(n=len(self.view.stations), e=len(self.view.edges),
                                          t=_fmt_time(self.graph.built))
        if self.view.cut:
            text += ' · ' + self.s('nm_cut').format(n=self.view.cut)
        if self.graph.truncated:
            text += ' · ' + self.s('nm_truncated').format(n=self.graph.truncated)
        if self.netmap is not None and self.mode_var.get() == 'map' and self.netmap.missing:
            text += ' · ' + self.s('nm_map_missing').format(n=self.netmap.missing)
        self.set_status(text)

    def set_route_text(self, text: str):
        """ the way line: cut with … to the label's room (long calls / digis in a wide language, NL clam 1280:
        16 px too wide, fit R83), the whole line in the tooltip """
        self._route_text = text or ''
        self._fit_route_text()

    def _fit_route_text(self, _event=None):
        lbl = getattr(self, 'route_lbl', None)
        if lbl is None:
            return
        self._elide_route(lbl)
        if _event is None and str(lbl.cget('text')) != self._route_text:
            # the room was taken with the old text: once more after Tk laid the label out again
            lbl.after_idle(lambda: lbl.winfo_exists() and self._elide_route(lbl))

    def _elide_route(self, lbl):
        """ cut with …, the "  (+n)" at the end (more ways, R83 user) stays readable; the room is the label's width
        less its own padding (theme), measured on the text it shows now """
        import tkinter.font as tkfont
        try:
            font = tkfont.nametofont(str(lbl.cget('font') or 'TkDefaultFont'))
        except Exception:       # noqa: BLE001 - a font given as a tuple, not a named font (as guiCL_info.elide)
            font = tkfont.Font(root=lbl, font=lbl.cget('font') or 'TkDefaultFont')
        text, width = self._route_text, lbl.winfo_width()
        pad = max(0, lbl.winfo_reqwidth() - font.measure(str(lbl.cget('text'))))
        room = width - pad
        if width <= 1 or font.measure(text) <= room:
            lbl.configure(text=text)
            return
        head, sep, more = text.rpartition('  (+')
        if not sep or not more.endswith(')') or not more[:-1].isdigit():
            elide(lbl, text, room)
            return
        tail = sep + more
        shown = elide(lbl, head, room - font.measure(tail))
        lbl.configure(text=shown + tail)

    def _route_tip(self) -> str:
        """ R83 (user): what "(+n)" of the way line means, and the ways a port filter leaves out; '' (no tooltip)
        with one way or none; a line cut with … first gets its whole text """
        paths = getattr(self._route, 'paths', None) or ()
        tip = [self.s('nm_path_more').format(n=len(paths) - 1)] if len(paths) > 1 else []
        if self._route_text and str(self.route_lbl.cget('text')) != self._route_text:
            tip.insert(0, self._route_text)
        other = len(getattr(self._route_all, 'paths', None) or ()) - len(paths)
        if other > 0:
            tip.append(self.s('nm_route_other_ports').format(n=other, port=self.port_id()))
        return '\n'.join(tip)

    def _keep_station(self):
        """ R83 (user): the details line belongs to the chosen station - chosen again in the new list, or the
        line is emptied when the station is no longer shown """
        call = self._station_call
        if not call:
            return
        iid = next((i for i in self.list.get_children('') if self.list.item(i, 'values')[0] == call), None)
        if call in self.view.stations:
            if iid is not None and self.list.selection() != (iid,):
                self.list.selection_set(iid)
            return
        self._drop_station()

    def _drop_station(self):
        if self._station_ticket:
            ui_access.core_query_cancel(self, self._station_ticket)
            self._station_ticket = 0
        self._station_call = ''
        self.station = None
        self.station_lbl.configure(text='')
        if self.list.selection():
            self.list.selection_remove(*self.list.selection())

    def _nearest(self) -> str:
        """ A6 (R71): no way found - the node the search reached nearest to the target (not the target itself) """
        r = self._route
        if r is None or r.paths or not r.nearest or r.nearest == r.dest:
            return ''
        return r.nearest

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
                self.set_route_text(self.s('nm_refused').format(error=error or '-'))
                return
            self.show_route(model.parse_route(value, dest))
        self._route_ticket = ui_access.core_query_async(self, 'net.route', done, dest=dest, mode='all',
                                                        since_h=int(self.span_var.get()), max_hops=12)
        self.set_route_text(self.s('nm_waiting') if self._route_ticket else self.s('nm_no_core'))

    def show_route(self, result: model.RouteResult):
        self._route_all = result
        port = self.port_id()
        result = self._route = model.on_port(result, port)
        if not result.paths and self._route_all.paths:
            # R83 (user): ways only over other ports - said so (the tooltip says how many), never the other port's
            text = self.s('nm_no_route_port').format(dest=result.dest, port=port)
        elif not result.paths:
            text = self.s('nm_no_route').format(dest=result.dest)
            if result.nearest_reason:
                text += ' · ' + self.s('nm_reason_' + result.nearest_reason) \
                    if 'nm_reason_' + result.nearest_reason in REASONS else ''
            if self._nearest():
                text += ' · ' + self.s('nm_nearest').format(call=result.nearest)
        else:
            path = result.paths[0]
            text = self.s('nm_path').format(n=len(path.hops), u=path.uncertain) + ':  ' + model.connect_hint(path)
            if len(result.paths) > 1:
                # R83 (user): "(+1)" - more ways the search found; the tooltip of the line says so (the line has no
                # room for the words at 1280 px)
                text += '  (+%d)' % (len(result.paths) - 1)
        self.set_route_text(text)
        self._buttons()
        self.redraw()

    # ---------------------------------------------------------------- view
    def _mode(self):
        mode = self.mode_var.get()
        self.keep_filters()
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
            self.set_route_text(self.origin_text(call))
        self._buttons()
        self.ask_station(call)

    def _list_selected(self, _event=None):
        sel = self.list.selection()
        if sel:
            call = self.list.item(sel[0], 'values')[0]
            if call == self._station_call and self.station_lbl.cget('text'):
                return                      # the same station chosen again after a new list: no new query
            self.dest_var.set(call)
            self._buttons()
            self.ask_station(call)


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


class LagebildWinFrame(LagebildFrame):
    """ R72 list check #14: the Lagebild of the Netz window - its filters and layers are kept in the GUI config
        (gui_main_parm.gui_netmap_filters) and the next window starts with them; the MH tab and other hosts keep
        nothing """
    KEEP_FILTERS = True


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
        # PRIO 143 (user 28.12.): the list was empty until a search - it shows every node now, the target orders it
        hint = ttk.Label(self, text=s('nm_nr_hint'), anchor=tk.W, justify=tk.LEFT, wraplength=500)
        hint.pack(fill=tk.X, padx=2)        # wrapped from the start: never asks the window for more width
        follow_wrap(self, (hint,), lambda w: max(200, w - 8))
        self.status.pack(side=tk.BOTTOM, fill=tk.X, padx=2)
        pane = ttk.PanedWindow(self, orient=tk.HORIZONTAL)
        pane.pack(fill=tk.BOTH, expand=True)
        left = ttk.LabelFrame(pane, text=s('nm_nr_nodes'))
        self.nodes = _tree(left, [('call', s('nm_c_call'), 100), ('alias', s('nm_c_alias'), 70),
                                  ('km', s('nm_c_km'), 60, tk.E), ('hops', s('nm_c_hops'), 50, tk.E),
                                  ('tt', s('nm_c_tt'), 70, tk.E)])
        self.nodes.pack(fill=tk.BOTH, expand=True)
        self.nodes.bind('<<TreeviewSelect>>', self._node_selected)
        pane.add(left, weight=1)
        # PRIO 144 A16 (R83): the chain panel shared with the route audit's AX.25 area (gui/netmap/chain_panel.py);
        # the old names stay for the readers of this frame
        self.panel = right = ChainPanel(
            pane, s('nm_nr_chain'), [('cmd', s('nm_nr_cmd'), 100), ('alias', s('nm_c_alias'), 60),
                                     ('cert', s('nm_c_cert'), 80), ('reason', s('nm_c_reason'), 200)],
            s('nm_nr_copy'), s('nm_nr_connect_first'), root_win=self._root_win, check_text=s('nm_nr_nrr'),
            on_check=self.nrr_check, on_select=self._chain_shown, height=8, box_width=22)
        self.chain_var, self.chain_box, self.nrr_btn = right.chain_var, right.chain_box, right.check_btn
        self.links, self.first_btn, self.chain_lbl = right.tree, right.connect_btn, right.label
        pane.add(right, weight=2)

    def query_args(self) -> dict:
        return dict(GRAPH_ARGS)

    def answered(self, value):
        self.graph = model.parse_graph(value)
        nodes = model.netrom_nodes(self.graph)
        self.set_status(self.s('nm_nr_status').format(n=len(nodes), t=_fmt_time(self.graph.built)))
        if not self.target_var.get().strip():
            _fill(self.nodes, model.node_rows(self.graph))      # no target: every known node, nearest hops first

    def find(self):
        """ an area (locator) gives the nearest known nodes, the first is searched; a call or alias is searched
        as it is (the core resolves an alias, spec 6.3) """
        text = self.target_var.get().strip()
        if not text:
            _fill(self.nodes, model.node_rows(self.graph))      # PRIO 143: back to every node
            return
        call = model.norm_call(text)
        known = call in self.graph.stations
        point = model.area_point(text, self.graph)
        rows = model.node_rows(self.graph, point, first=call if known else '') if point is not None else []
        if not rows or (known and rows[0][0] != call):
            # a call or alias as typed (the core resolves it), the known nodes after it
            st = self.graph.stations.get(call)
            rows = [(call, getattr(st, 'alias', '') or '', '-', '-', '-')] + \
                [r for r in model.node_rows(self.graph) if r[0] != call]
        _fill(self.nodes, rows)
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
        self.chain = None
        self.panel.set_check(result.nrr_possible and bool(result.nrr_node))
        if result.ambiguous:
            _fill(self.nodes, [(c, getattr(self.graph.stations.get(c), 'alias', ''), '-', '-', '-')
                               for c in result.ambiguous])
            self.panel.set_chains([], self.s('nm_nr_ambiguous').format(dest=result.dest,
                                                                      calls=', '.join(result.ambiguous)))
            return
        if not result.chains:
            text = self.s('nm_nr_no_chain').format(dest=result.resolved or result.dest)
            key = 'nm_reason_' + result.nearest_reason
            if key in REASONS:
                text += ' · ' + self.s(key)
            if result.nearest:
                text += ' · ' + self.s('nm_nearest').format(call=result.nearest)
            self.panel.set_chains([], text)
            return
        self.panel.set_chains([self._panel_chain(i, c) for i, c in enumerate(result.chains)])

    def _panel_chain(self, i: int, chain) -> Chain:
        rows = []
        for link in chain.links:
            key = 'nm_reason_' + link.reason
            reason = self.s(key) if key in REASONS else link.reason
            if link.args:
                reason += ' (' + _args_text(link.args) + ')'
            rows.append((link.connect, link.alias, self.s('nm_cert_' + link.cert), reason))
        text = ' → '.join(chain.steps)
        if chain.uncertain:
            text += '  ' + self.s('nm_nr_has_uncertain')
        first = chain.links[0] if chain.links else None
        # A16: the whole first connect with its digis ('C MD2NBA via MD9DIG' -> 'MD2NBA MD9DIG'), not only the call
        dial = (dial_of(first.connect) or first.to) if first is not None else ''
        return Chain(title=self.s('nm_nr_chain_n').format(i=i + 1, mode=chain.mode or '-', n=len(chain.links)),
                     rows=rows, calls=[link.to for link in chain.links], dial=dial,
                     port=first.port if first is not None else -1, copy='\n'.join(chain.steps), text=text)

    def _chain_shown(self, index: int):
        if self.result is not None and 0 <= index < len(self.result.chains):
            self.chain = self.result.chains[index]

    def show_chain(self, index: int):
        self.panel.show(index)

    def first_link(self):
        return self.chain.links[0] if self.chain is not None and self.chain.links else None

    def connect_first(self):
        """ D1 (R71): the first connect of the chain into the connect dialog - by hand, nothing is sent; A16: with
        the digis of the first link """
        self.panel.connect()

    def chain_text(self) -> str:
        return '\n'.join(self.chain.steps) if self.chain is not None else ''

    def copy(self):
        self.panel.copy()

    def nrr_check(self):
        """ spec 6.6: on this click only - the existing command routing.trace sends the NRR frames """
        if self.result is None or not self.result.nrr_possible or not self.result.nrr_node:
            return
        node = self.result.nrr_node

        def done(ok, error, _value):
            if self._alive:
                self.set_status(self.s('nm_nr_nrr_sent').format(dest=node) if ok
                                else self.s('nm_refused').format(error=error or '-'))
        job, why = ui_access.core_call_result_try(self, 'routing.trace', done, dest=node)
        if not job:         # R71: a refusal of the core with its reason; no connection: as before
            self.set_status(self.s('nm_no_core') if ui_access.no_connection(why)
                            else self.s('nm_refused').format(error=why))


RUN_COLOURS = ('#2e8b57', '#d4ac0d', '#c0392b')     # C2 (R71): run time < 1 h, < 6 h, above


def _fmt_dur(sec) -> str:
    if sec is None:
        return '-'
    sec = float(sec)
    if sec < 90:
        return f'{sec:.0f} s'
    if sec < 5400:
        return f'{sec / 60:.0f} min'
    return f'{sec / 3600:.1f} h'


def _queue_text(queue) -> str:
    """ partners[call].queue {n, oldest} of DEV-BBS (02597d8e9): '3 (2 h)' - open entries, age of the oldest """
    if not isinstance(queue, Mapping):
        return '-'
    try:
        n = int(queue.get('n') or 0)
    except (TypeError, ValueError):
        return '-'
    oldest = queue.get('oldest')
    if n and isinstance(oldest, (int, float)):
        return f'{n} ({_fmt_dur(max(0.0, time.time() - oldest))})'
    return str(n)


class FwdFrame(_NetFrame):
    """ the BBS forward network (bbs.fwd_net, BBS sketch 4): schema of the boxes and edges, the partner list """
    # A18 (SKIZZE_PRIO101 3.2): the map (places of the boxes) and the partners (read only, double click: the forward
    # window on the partner) next to schema, boxes, edges and origins
    VIEWS = {'schema': 'nm_mode_schema', 'map': 'nm_mode_map', 'list': 'nm_fwd_v_boxes', 'edges': 'nm_fwd_v_edges',
             'origins': 'nm_fwd_v_origins', 'partners': 'nm_fwd_v_partners'}
    WATCH_VERSION = False           # no version snapshot: asked when shown, on reload and on new days

    def send(self, done, args: dict) -> int:
        return ui_access.core_query_async(self, 'bbs.fwd_net', done, **args)

    def __init__(self, master, root_win):
        super().__init__(master, root_win)
        s = self.s
        self.net = model.FwdNet()
        self.marked = ''                # a partner to mark (mark(); kept for answers that come later)
        self.chosen = ''                # the box clicked in the schema
        bar = ttk.Frame(self)
        bar.pack(fill=tk.X, padx=2, pady=2)
        ttk.Label(bar, text=s('nm_fwd_days')).pack(side=tk.LEFT)
        self.days_var = tk.StringVar(self, value='30')
        days = ttk.Combobox(bar, textvariable=self.days_var, values=('7', '30', '90'), width=4, state='readonly')
        days.pack(side=tk.LEFT, padx=2)
        days.bind('<<ComboboxSelected>>', lambda _e: self.ask(force=True))
        self.mode_var = tk.StringVar(self, value='schema')
        for name in self.VIEWS:            # C1 (R71): the sub-views
            ttk.Radiobutton(bar, text=s(self.VIEWS[name]), value=name, variable=self.mode_var, style='Toolbutton',
                            command=self._mode).pack(side=tk.LEFT)
        ttk.Button(bar, text=s('nm_reload'), command=lambda: self.ask(force=True)).pack(side=tk.RIGHT)
        ttk.Button(bar, text=s('nm_fwd_to_lagebild'), command=self.to_lagebild).pack(side=tk.RIGHT, padx=(0, 4))
        kpi = ttk.Frame(self)
        kpi.pack(fill=tk.X, padx=2)
        self.kpi_lbl = ttk.Label(kpi, text='', anchor=tk.W)          # C1: boxes, edges, partners, run time, down
        self.kpi_lbl.pack(side=tk.LEFT, fill=tk.X, expand=True)
        # C4 (R71, DEV-BBS 0c9e5cd03 / 7b55215bc): the findings B1-B10 of this network, the way to one box
        self.why_btn = ttk.Button(kpi, text=s('nm_fwd_why'), command=self.explain, state='disabled')
        self.why_btn.pack(side=tk.RIGHT)
        self.findings_btn = ttk.Button(kpi, text='', command=self.to_findings)
        self.findings = (0, {})              # (n, {box: n}) of the open audit suggestions of kind 'bbs'
        self.on_findings = None              # set by the route audit window: show its suggestions
        self._why_ticket = 0
        self.why = None                      # the last bbs.route_why_box answer
        self.why_lbl = ttk.Label(self, text='', anchor=tk.W, justify=tk.LEFT)
        follow_wrap(self.why_lbl, (self.why_lbl,), lambda w: max(200, w - 8), add=None)
        self.why_open = ttk.Button(self, text=s('nm_fwd_why_open'), command=self._why_partner)
        self.status.pack(side=tk.BOTTOM, fill=tk.X, padx=2)
        self.body = ttk.Frame(self)
        self.body.pack(fill=tk.BOTH, expand=True)
        self.schema = NetCanvas(self.body, edge_colour=self.edge_colour, badge=self.net_state,
                                on_double=self.open_partner, on_select=self._chosen, count=self.finding_count)
        self._view = None
        self.list = _tree(self.body, [('call', s('nm_c_call'), 110), ('addr', s('nm_fwd_addr'), 160),
                                      ('n', s('nm_c_n'), 60, tk.E), ('bps', s('nm_c_bps'), 70, tk.E),
                                      ('down', s('nm_c_down'), 100), ('last', s('nm_c_last'), 100),
                                      ('queue', s('nm_fwd_queue'), 90, tk.E)])
        self.list.bind('<Double-Button-1>', lambda _e: self._list_double(self.list))
        self.edges = _tree(self.body, [('src', s('nm_fwd_src'), 100), ('dst', s('nm_fwd_dst'), 100),
                                       ('n', s('nm_c_n'), 60, tk.E), ('n_bl', s('nm_fwd_bl'), 60, tk.E),
                                       ('med', s('nm_fwd_med'), 90, tk.E), ('last', s('nm_c_last'), 100)])
        self.origins = _tree(self.body, [('origin', s('nm_fwd_origin'), 110), ('via', s('nm_fwd_via'), 110),
                                         ('n', s('nm_c_n'), 60, tk.E), ('hops', s('nm_c_hops'), 70, tk.E)])
        self.partners = _tree(self.body, [('call', s('nm_c_call'), 100), ('bps', s('nm_c_bps'), 70, tk.E),
                                          ('runs', s('nm_c_runs'), 70, tk.E), ('aborts', s('nm_c_aborts'), 70, tk.E),
                                          ('down', s('nm_c_down'), 100), ('good', s('nm_c_last_good'), 100),
                                          ('pn', s('nm_fwd_balance_pn'), 90), ('bl', s('nm_fwd_bl_group'), 90)])
        self.partners.bind('<Double-Button-1>', lambda _e: self._list_double(self.partners))
        self.netmap = None                  # A18: built when the map is first shown (tiles only then)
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
                         _fmt_time(p.get('fail_since')) if p.get('down') else '', _fmt_time(st.last),
                         _queue_text(p.get('queue'))))
        _fill(self.list, rows)
        _fill(self.edges, [(a, b, n, n_bl, _fmt_dur(med), _fmt_time(last))
                           for a, b, n, n_bl, med, last in sorted(self.net.edge_rows, key=lambda r: -r[2])])
        _fill(self.origins, [(o, v, n, '-' if h is None else f'{h:.1f}') for o, v, n, h in self.net.origins])
        yes, no = self.s('yes'), self.s('no')
        _fill(self.partners, [(call, '-' if bps is None else int(bps), runs, aborts,
                               _fmt_time(since) if down else '', _fmt_time(good), yes if pn else no, bl or '-')
                              for call, bps, runs, aborts, down, since, good, pn, bl, _held, _q
                              in model.partner_rows(self.net)])
        if self.netmap is not None and self.mode_var.get() == 'map':
            self.netmap.show(view)
        k = self.net.kpi()
        self.kpi_lbl.configure(text=self.s('nm_fwd_kpi').format(b=k['boxes'], e=k['edges'], p=k['partners'],
                                                               m=_fmt_dur(k['med_s']), d=k['down']))
        self._mark_row()
        self._status()

    def _status(self):
        view = self._view
        if view is None:
            return
        text = self.s('nm_fwd_status').format(n=len(view.stations), e=len(view.edges), d=self.net.days)
        if self.net.more:
            text += ' · ' + self.s('nm_fwd_more')
        if self.netmap is not None and self.mode_var.get() == 'map' and self.netmap.missing:
            text += ' · ' + self.s('nm_map_missing').format(n=self.netmap.missing)    # BBS 4: no place sent yet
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

    # ---------------------------------------------------------------- C2: schema look, C3: jumps
    def edge_colour(self, edge):
        """ run time of the edge: green < 1 h, yellow < 6 h, red above; None (the layer's colour) without """
        med = self.net.med_s.get(edge.key)
        if med is None:
            return None
        return RUN_COLOURS[0] if med < 3600 else RUN_COLOURS[1] if med < 6 * 3600 else RUN_COLOURS[2]

    def net_state(self, call):
        return self.net.state(call)

    def _chosen(self, call):
        self.chosen = call
        self.why_btn.configure(state='normal' if call else 'disabled')

    # ---------------------------------------------------------------- C4: findings and 'explain the route'
    def set_findings(self, n: int, by_box: dict):
        """ the route audit's open suggestions of kind 'bbs' (DEV-BBS: counted there, not in bbs.fwd_net) """
        self.findings = (int(n or 0), dict(by_box or {}))
        if self.findings[0]:
            self.findings_btn.configure(text=self.s('nm_fwd_findings').format(n=self.findings[0]))
            if not self.findings_btn.winfo_manager():
                self.findings_btn.pack(side=tk.RIGHT, padx=(0, 4), before=self.why_btn)
        else:
            self.findings_btn.pack_forget()
        if self._view is not None:
            self.schema.show(self._view, selected=self.marked)

    def finding_count(self, call) -> int:
        return self.findings[1].get(call, 0)

    def to_findings(self):
        if self.on_findings is not None:
            self.on_findings()

    def why_address(self) -> str:
        """ the chosen box as an address for bbs.route_why_box: its H address when known, else the call """
        call = model.norm_call(self.chosen or self.marked)
        st = self.net.graph.stations.get(call)
        alias = str(getattr(st, 'alias', '') or '')
        return alias.upper() if '.' in alias and len(alias) <= 40 else call

    def explain(self):
        at = self.why_address()
        if not at or self._why_ticket:
            return

        def done(ok, error, value):
            self._why_ticket = 0
            if not self._alive:
                return
            self.why = value if ok and isinstance(value, Mapping) else None
            self._show_why(self.why_text(self.why) if ok else self.s('nm_refused').format(error=error or '-'))
        self._why_ticket = ui_access.core_query_async(self, 'bbs.route_why_box', done, address=at)
        self._show_why(self.s('nm_waiting') if self._why_ticket else self.s('nm_no_core'))

    def _rw(self, key: str) -> str:
        """ DEV-BBS's reason texts bbs_rw_<reason> (cfg/string_tab_bbs.py); an unknown reason as it is """
        text = get_strTab('bbs_rw_' + key, POPT_CFG.get_guiCFG_language(), warning=False)
        return key if text == 'bbs_rw_' + key else text

    def why_text(self, w) -> str:
        if not isinstance(w, Mapping):
            return ''
        s = self.s
        at, partner, reason = str(w.get('at') or ''), str(w.get('partner') or ''), str(w.get('reason') or '')
        head = s('nm_fwd_why_to').format(at=at, partner=partner) if partner else \
            s('nm_fwd_why_none').format(at=at)
        if reason:
            head += ' · ' + self._rw(reason)
        if w.get('refused'):
            head += ' · ' + get_strTab(str(w['refused']), POPT_CFG.get_guiCFG_language(), warning=False)
        lines = [head]

        def step(row, why_key):
            if not isinstance(row, Mapping):
                return ''
            arg = str(row.get('arg') or '')
            return f"{row.get('partner') or '-'}: {self._rw(str(row.get(why_key) or ''))}" + (f' ({arg})' if arg else '')
        steps = [t for t in (step(r, 'reason') for r in w.get('steps') or ()) if t]
        if steps:
            lines.append(s('nm_fwd_why_steps') + ' ' + ' → '.join(steps))
        alts = [t for t in (step(r, 'reason') for r in w.get('alternatives') or ()) if t]
        if alts:
            lines.append(s('nm_fwd_why_alt') + ' ' + ' · '.join(alts))
        blocked = [t for t in (step(r, 'why') for r in w.get('blocked') or ()) if t]
        if blocked:
            lines.append(s('nm_fwd_why_blocked') + ' ' + ' · '.join(blocked))
        return '\n'.join(lines)

    def _show_why(self, text: str):
        self.why_lbl.configure(text=text)
        partner = str((self.why or {}).get('partner') or '') if text else ''
        if text and not self.why_lbl.winfo_manager():
            self.why_lbl.pack(fill=tk.X, padx=2, before=self.body)
        elif not text:
            self.why_lbl.pack_forget()
        if partner and not self.why_open.winfo_manager():
            self.why_open.pack(anchor=tk.W, padx=2, before=self.body)
        elif not partner:
            self.why_open.pack_forget()

    def _why_partner(self):
        partner = str((self.why or {}).get('partner') or '')
        if partner:
            self.open_partner(partner)

    def open_partner(self, call: str):
        """ C3: a double click on a partner opens the BBS forward window on it (DEV-BBS bbs_fwd_jump) """
        call = model.norm_call(call)
        if call not in self.net.partners and 'partner' not in getattr(self.net.graph.stations.get(call), 'flags', ()):
            return False
        from gui.bbs_gui.bbs_fwd_jump import open_bbs_fwd
        main = ui_access.main_of(self._root_win) or self._root_win
        return open_bbs_fwd(main, 'routes', call) is not None

    def _list_double(self, tree):
        sel = tree.selection()
        if sel:
            self.open_partner(str(tree.item(sel[0], 'values')[0]))

    def to_lagebild(self):
        """ C3: the route audit on the Lagebild, around the chosen (or marked) box """
        from gui.netmap.open import NET_LAGEBILD, open_in_route_audit
        main = ui_access.main_of(self._root_win) or self._root_win
        return open_in_route_audit(main, NET_LAGEBILD, call=self.chosen or self.marked)

    def _mode(self):
        mode = self.mode_var.get()
        for widget in (self.schema, self.list, self.edges, self.origins, self.partners, self.netmap):
            if widget is not None:
                widget.pack_forget()
        if mode == 'map':
            if self.netmap is None:
                self.netmap = NetMap(self.body, self._root_win, on_select=self._chosen)
            self.netmap.pack(fill=tk.BOTH, expand=True)
            if self._view is not None:
                self.netmap.show(self._view)
        else:
            {'list': self.list, 'edges': self.edges, 'origins': self.origins, 'partners': self.partners}.get(
                mode, self.schema).pack(fill=tk.BOTH, expand=True)
        self._status()
