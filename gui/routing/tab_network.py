"""
Tab 'Network' (ROADMAP 6.2 / 6.5.1): several views of the known network with one set of
filters – list, schematic (no geography) and map (positions from the User-DB; stations
without a known position appear in list and schematic only).

The map is created when its tab is opened for the first time (tile threads, tile
download) and follows the existing MapView mechanism (see map_layer.py).
"""
import math
import threading
import time
import tkinter as tk
from tkinter import ttk

from cfg.logger_config import logger
from cfg.popt_config import POPT_CFG
from gui.guiMain.ui_access import core_query_async, gui_cfg_merge, mirror_of
from fnc.str_fnc import get_strTab
from gui.gui_classes.guiCL_bind import trace_owned
from gui.routing import node_menu
from gui.routing.common import SortableTree, LogText, fmt_ms, fmt_age, palette, map_palette, theme_background, \
    STATE_SYMBOL
from gui.routing.map_layer import NetworkMapLayer
from gui.gui_classes.guiCL_object_menu import ObjectMenu
from gui.gui_classes.guiCL_tooltip import Tooltip
# schema zoom and move: the shared behaviour of the network pictures (R71, KOORDINATION GUI-224)
from gui.gui_classes.zoom_pan import ZOOM_MAX, ZOOM_MIN, ZOOM_STEP, ZoomPan  # noqa: F401  (names kept here)
from gui.routing.topology import build_network, layout_ring, NetFilter, node_label, view_prune, \
    normalize_view_cfg, VIEW_CFG_KEY, mark_link_locks, LabelPlacer, ring_path, mark_spots, \
    measured_note
from gui.routing import locks_model
from gui.routing import stab_model
from gui.gui_classes.guiCL_wrap import follow_wrap

LIST_COLUMNS = [('call', 'rt_col_alias_call', 150), ('kind', 'rt_col_kind', 70, tk.CENTER),
                ('state', 'rt_col_state', 80, tk.CENTER), ('via', 'rt_col_via_link', 90, tk.CENTER),
                ('hops', 'Hops', 45, tk.CENTER), ('q', 'rt_col_runtime_ms', 80, tk.CENTER),
                ('ways', 'rt_col_ways', 45, tk.CENTER), ('ip', 'IP', 120), ('loc', 'rt_col_location', 90)]
POSITION_TTL = 60.0         # s: User-DB positions are looked up again after this time
LOCATIONS_BATCH = 200       # calls per userdb.locations query (its limit)
COUNT_FAILED_MAX = 60       # characters of a failure in the count line (P131: the filter row must not grow)
BIG_NET = 2000              # PRIO 167: more destinations - the network is built in a helper thread (x50: 0.25 s)
LIST_BLOCK = 1000           # PRIO 167: list rows per Tk round (x50: 9100 rows were 0.2 s at a stretch)
BUILT_POLL_MS = 20          # PRIO 167: how often the Tk thread looks for the helper thread's network
BLOCK_WAIT_MAX = 2.0        # s: a list block waits at most this long for the window's helper thread
TYPES = ('', 'I', 'N+', 'N', 'N-', 'F', 'L', 'L+', 'L-')


class NetworkTab(ttk.Frame):
    parts = ('peers', 'nodes', 'nrr', 'check', 'locks', 'stability')

    def __init__(self, master, window):
        super().__init__(master)
        self._getTabStr = lambda str_k: get_strTab(str_k, POPT_CFG.get_guiCFG_language())
        self._win = window
        s = self._getTabStr
        self._colors = palette(self)
        # ---- filters ----
        bar = ttk.Frame(self)
        bar.pack(fill=tk.X, padx=4, pady=4)
        ttk.Label(bar, text='Link:').pack(side=tk.LEFT)
        self._f_link = ttk.Combobox(bar, state='readonly', width=9, values=[''])
        self._f_link.pack(side=tk.LEFT, padx=(2, 8))
        ttk.Label(bar, text=s('rt_f_reachable')).pack(side=tk.LEFT)
        self._reach_values = ('all', 'yes', 'no')
        self._f_reach = ttk.Combobox(bar, state='readonly', width=11,
                                     values=[s(f'rt_f_reach_{v}') for v in self._reach_values])
        self._f_reach.current(0)
        self._f_reach.pack(side=tk.LEFT, padx=(2, 8))
        ttk.Label(bar, text=s('rt_f_max_hops')).pack(side=tk.LEFT)
        self._f_hops = tk.StringVar(self, value='0')
        ttk.Spinbox(bar, from_=0, to=30, width=4, textvariable=self._f_hops).pack(side=tk.LEFT, padx=(2, 8))
        ttk.Label(bar, text=s('rt_col_protocol') + ':').pack(side=tk.LEFT)
        self._f_proto = ttk.Combobox(bar, state='readonly', width=4, values=TYPES)
        self._f_proto.current(0)
        self._f_proto.pack(side=tk.LEFT, padx=(2, 8))
        Tooltip(self._f_proto, lambda: self._getTabStr('lp_tip_types'))     # PRIO 112: what L- (and the others) is
        # the four switches in a row of their own: in one row with the lists the filter bar needed up to 1420 px
        # (RU/FR/PT/UK, DejaVu +10 %, all-language fit test)
        bar = ttk.Frame(self)
        bar.pack(fill=tk.X, padx=4, pady=(0, 4))
        self._f_ip = tk.BooleanVar(self, value=False)
        ttk.Checkbutton(bar, text=s('rt_f_ip_only'), variable=self._f_ip, command=self._mark).pack(side=tk.LEFT)
        self._f_located = tk.BooleanVar(self, value=False)
        ttk.Checkbutton(bar, text=s('rt_f_located'), variable=self._f_located, command=self._mark).pack(
            side=tk.LEFT, padx=(6, 0))
        self._f_alt = tk.BooleanVar(self, value=True)
        ttk.Checkbutton(bar, text=s('rt_f_alternatives'), variable=self._f_alt, command=self._mark).pack(
            side=tk.LEFT, padx=6)
        self._f_nrr = tk.BooleanVar(self, value=True)
        ttk.Checkbutton(bar, text=s('rt_f_nrr_paths'), variable=self._f_nrr, command=self._mark).pack(side=tk.LEFT)
        # PRIO 96 9.2: ways over suspect / demoted neighbours only (short text, the meaning in the tooltip)
        self._f_suspect = tk.BooleanVar(self, value=False)
        self.suspect_box = ttk.Checkbutton(bar, text=s('rt_f_suspect'), variable=self._f_suspect,
                                           command=self._mark)
        self.suspect_box.pack(side=tk.LEFT, padx=(6, 0))
        Tooltip(self.suspect_box, lambda: self._getTabStr('rt_tip_suspect'))
        for widget in (self._f_link, self._f_reach, self._f_proto):
            widget.bind('<<ComboboxSelected>>', lambda _e: self._mark())
        trace_owned(self, self._f_hops, 'write', lambda *_a: self._mark())
        # ---- options of schema and map (kept in the GUI settings; default: as before) ----
        vbar = self._vbar = ttk.Frame(self)
        vbar.pack(fill=tk.X, padx=4, pady=(0, 4))
        self._measured_lbl = ttk.Label(self, text='', anchor='w')     # user find R83, see _show_measured_note
        follow_wrap(self._measured_lbl, (self._measured_lbl,), lambda w: max(100, w - 4), add=None)
        # text filter and counter sit in this second row: the filter row is full at 1280x720 (B-0400)
        self._count = ttk.Label(vbar, text='')
        self._count.pack(side=tk.RIGHT)
        self._f_text = tk.StringVar(self)
        ttk.Entry(vbar, textvariable=self._f_text, width=12).pack(side=tk.RIGHT, padx=(2, 12))
        ttk.Label(vbar, text=s('rt_filter') + ':').pack(side=tk.RIGHT)
        trace_owned(self, self._f_text, 'write', lambda *_a: self._mark())
        ttk.Label(vbar, text=s('rt_view_schema') + ' / ' + s('rt_view_map') + ':').pack(side=tk.LEFT)
        view_cfg = normalize_view_cfg(POPT_CFG.get_guiPARM_main_param_by_key(VIEW_CFG_KEY))
        self._v_measured = tk.BooleanVar(self, value=view_cfg['measured_only'])
        chk = ttk.Checkbutton(vbar, text=s('rt_f_measured_only'), variable=self._v_measured,
                              command=self._view_option)
        chk.pack(side=tk.LEFT, padx=(6, 0))
        Tooltip(chk, lambda: self._getTabStr('rt_tip_measured_only'))
        self._v_no_route = tk.BooleanVar(self, value=view_cfg['hide_no_route'])
        chk = ttk.Checkbutton(vbar, text=s('rt_f_hide_no_route'), variable=self._v_no_route,
                              command=self._view_option)
        chk.pack(side=tk.LEFT, padx=(6, 0))
        Tooltip(chk, lambda: self._getTabStr('rt_tip_hide_no_route'))
        # ---- views + detail ----
        pane = ttk.PanedWindow(self, orient=tk.HORIZONTAL)
        pane.pack(fill=tk.BOTH, expand=True, padx=4)
        self._views = ttk.Notebook(pane)
        list_f = ttk.Frame(self._views)
        self._list = SortableTree(list_f, LIST_COLUMNS, height=18)
        self._list.pack(fill=tk.BOTH, expand=True)
        self._list.tree.bind('<<TreeviewSelect>>', lambda _e: self._select(self._list.selected()))
        self._list.row_menu(node_menu.row_entries(window, s, routable=lambda v: self._routable(v.get('#iid'))))
        schema_f = ttk.Frame(self._views)
        zbar = ttk.Frame(schema_f)
        zbar.pack(side=tk.TOP, fill=tk.X, pady=(2, 0))
        ttk.Button(zbar, text='−', width=3, command=lambda: self._zoom_by(1 / ZOOM_STEP)).pack(side=tk.LEFT)
        self._zoom_label = ttk.Label(zbar, text='100 %', width=7, anchor=tk.CENTER)
        self._zoom_label.pack(side=tk.LEFT)
        ttk.Button(zbar, text='+', width=3, command=lambda: self._zoom_by(ZOOM_STEP)).pack(side=tk.LEFT)
        ttk.Button(zbar, text=s('rt_zoom_fit'), command=self._zoom_fit).pack(side=tk.LEFT, padx=(6, 0))
        hint = ttk.Label(zbar, text='ⓘ')
        hint.pack(side=tk.LEFT, padx=6)
        Tooltip(hint, lambda: self._getTabStr('rt_tip_zoom'))
        # PRIO 10 (P10-3): the lock marks on the link edges are those of the tab Links
        ttk.Label(schema_f, text=s('rtl_legend'), wraplength=760, justify=tk.LEFT).pack(   # 760: wider fonts
            side=tk.BOTTOM, fill=tk.X, padx=4, pady=(0, 2))
        self._canvas = tk.Canvas(schema_f, highlightthickness=0)
        if theme_background(self):
            self._canvas.configure(background=theme_background(self))
        self._canvas.pack(fill=tk.BOTH, expand=True)
        self._canvas.bind('<Configure>', lambda _e: self._draw_schema(force=True))
        # R71 (GUI-224): wheel, dragging the free canvas (also at 100 %), double click on it = 100 % centred, keys
        # + - 0 and the arrows after a click into the picture - as the other network pictures (gui/netmap)
        self._view = ZoomPan(self._canvas, self._draw_schema, on_item=lambda x, y: bool(self._call_at(x, y)),
                             on_zoom=lambda z: self._zoom_label.configure(text=f'{round(z * 100)} %'))
        self._view.bind()
        self._canvas.tag_bind('node', '<Button-1>', self._canvas_click)
        self._node_menu = ObjectMenu(self._canvas, lambda _item: self._canvas_entries(),
                                     lambda k: s(k) if k.startswith(('rt_', 'rm_', 'sm_', 'cm_')) else k, tag='node')
        self._map_f = ttk.Frame(self._views)
        self._map_hint = ttk.Label(self._map_f, text='', wraplength=600, justify=tk.LEFT)
        self._map_hint.pack(side=tk.BOTTOM, fill=tk.X, padx=4, pady=2)
        self._views.add(list_f, text=s('rt_view_list'))
        self._views.add(schema_f, text=s('rt_view_schema'))
        self._views.add(self._map_f, text=s('rt_view_map'))
        self._views.bind('<<NotebookTabChanged>>', lambda _e: self._mark())
        detail = ttk.Frame(pane)
        self._detail = LogText(detail, height=20, width=38, wrap=tk.WORD)
        self._detail.pack(fill=tk.BOTH, expand=True)
        pane.add(self._views, weight=4)
        pane.add(detail, weight=1)
        # ---- state ----
        self._net = None
        self._snap = {}
        self._selected = ''
        self._schema_sig = None
        self._places = {}           # call -> ((lat, lon, locator) | None, looked-up time) of the User-DB
        self._places_pending = set()    # PRIO 167: calls asked over userdb.locations, no answer yet
        self._gen = 0               # PRIO 167: the snapshot shown last; a helper result or list block of an
        self.building = False       # older one is dropped. building: a network or the list is still being made
        self._last_peer = {}        # destination -> link of its last best route (keeps it in its ring group)
        self._map = None
        self._layer = None
        self._fitted = False
        self.dirty = False

    # ---- filters -------------------------------------------------------------------------
    def _mark(self):
        self.dirty = True

    def _view_option(self):
        gui_cfg_merge(self._win, 'gui_main_parm',                    # GUI config (mirror)
                      {VIEW_CFG_KEY: {'measured_only': bool(self._v_measured.get()),
                                      'hide_no_route': bool(self._v_no_route.get())}})
        self._mark()

    def _filter(self) -> NetFilter:
        try:
            hops = int(self._f_hops.get() or 0)
        except ValueError:
            hops = 0
        return NetFilter(link=self._f_link.get(), reachable=self._reach_values[max(0, self._f_reach.current())],
                         max_hops=hops, protocol=self._f_proto.get(), ip_only=self._f_ip.get(),
                         text=self._f_text.get().strip(), alternatives=self._f_alt.get(),
                         suspects=stab_model.suspects((getattr(self, '_snap', None) or {}).get('stability'))
                         if self._f_suspect.get() else None)

    def _visible_view(self) -> int:
        try:
            return self._views.index(self._views.select())
        except tk.TclError:
            return 0

    # ---- update ------------------------------------------------------------------------------
    def _full_routes(self):
        """ P131: the full routes of a slim node row (remote GUI), asked on click (gui/routing/full_routes) """
        full = getattr(self, '_full', None)
        if full is None:
            from gui.routing.full_routes import FullRoutes
            full = self._full = FullRoutes(self._win, self._show_detail)
        return full

    def query_failed(self, text: str):
        """ P131: routing.snapshot failed - the count line says so, short (the whole text: the window's status
        line); the next snapshot writes it again """
        self._count.configure(text=text if len(text) <= COUNT_FAILED_MAX else text[:COUNT_FAILED_MAX - 1] + '…')

    def update_snapshot(self, snap):
        self._snap = snap
        self._last_peer = {n['call']: n.get('best_peer') or self._last_peer.get(n['call'], '')
                           for n in snap.get('nodes', [])}
        links = [''] + sorted(p['call'] for p in snap.get('peers', []))
        if tuple(self._f_link['values']) != tuple(links):
            self._f_link.configure(values=links)
        nrr = snap.get('nrr', [])[-10:] if self._f_nrr.get() else []
        self._gen += 1
        gen, flt = self._gen, self._filter()

        def build():
            return mark_link_locks(build_network(snap, nrr=nrr, flt=flt), snap.get('locks'))
        if len(snap.get('nodes', [])) <= BIG_NET:
            self._show_net(gen, build())
            return
        self.building = True                    # PRIO 167: a big table - built aside, the Tk thread stays free
        box = []

        def run():
            try:
                box.append((True, build()))
            except Exception as ex:     # noqa: BLE001 - said in the log, the tab keeps what it shows
                box.append((False, ex))
        threading.Thread(target=run, name='routing-network', daemon=True).start()
        self.after(BUILT_POLL_MS, lambda: self._built(gen, box))

    def _built(self, gen, box):
        """ Tk thread: the helper thread's network, once it is there (an older snapshot's is dropped) """
        if gen != self._gen:
            return
        if not box:
            self.after(BUILT_POLL_MS, lambda: self._built(gen, box))
            return
        ok, net = box[0]
        if not ok:
            self.building = False
            logger.warning(f'Routing window: network of {len(self._snap.get("nodes", []))} nodes not built: {net!r}')
            return
        self._show_net(gen, net)

    def _show_net(self, gen, net):
        snap = self._snap
        self._net = net
        if self._f_located.get():
            self._drop_unlocated()
        view = self._visible_view()
        if view in (1, 2):          # options of schema and map; the list shows every destination of the filter
            view_prune(self._net, snap, measured_only=self._v_measured.get(), hide_no_route=self._v_no_route.get())
        dests = sum(1 for n in self._net.nodes.values() if n.kind == 'dest')
        self._count.configure(text=self._getTabStr('rt_net_count').format(
            dests=dests, total=snap.get('nodes_total', len(snap.get('nodes', []))), links=len(snap.get('peers', []))))
        self._show_measured_note(measured_note(self._net.hidden, self._getTabStr)
                                 if view in (1, 2) and self._v_measured.get() else '')
        if view == 0:
            self._fill_list(gen)
            return                              # the list ends with _show_detail (in blocks)
        self.building = False
        if view == 1:
            self._draw_schema()
        else:
            self._update_map()
        self._show_detail()

    def _show_measured_note(self, text: str):
        """ user find R83: what 'only routes over measured links' hid, or that every route is measured - a line
        of its own under the options (the options row is full), only while the switch is on in schema / map """
        lbl = self._measured_lbl
        lbl.configure(text=text.lstrip(' ·'))
        if text and not lbl.winfo_manager():
            lbl.pack(fill=tk.X, padx=8, pady=(0, 4), after=self._vbar)
        elif not text and lbl.winfo_manager():
            lbl.pack_forget()

    def _drop_unlocated(self):
        """Filter 'with location only': destinations without a User-DB position are hidden
        (own node and links stay, they carry the structure)."""
        net = self._net
        self._fetch_places([call for call, node in net.nodes.items() if node.kind == 'dest'])
        gone = {call for call, node in net.nodes.items() if node.kind == 'dest' and not self._location(call)}
        for call in gone:
            del net.nodes[call]
        net.edges = [e for e in net.edges if e.a not in gone and e.b not in gone]

    def _fetch_places(self, calls):
        """ PRIO 167: ask the User-DB places of the calls not cached (or older than POSITION_TTL), each with its base
        call, over the query userdb.locations in batches of LOCATIONS_BATCH - WITHOUT waiting (core_query_async):
        the Tk thread never waits for the core (a remote GUI: one network round per query; userdb.locations is
        local_only, so the remote core refuses it). Every asked call is marked at once (place unknown = None) and
        stays so for POSITION_TTL when the query fails or is refused - no new query per row and draw. An answer
        fills the cache and shows the snapshot again (_places_done). """
        now = time.monotonic()
        want = []
        for call in calls:
            cached = self._places.get(call)
            if cached is None or now - cached[1] >= POSITION_TTL:
                want.append(call)
        if not want:
            return
        for call in want:                   # asked: no second query before the answer or POSITION_TTL
            cached = self._places.get(call)
            self._places[call] = (cached[0] if cached else None, now)
        keys = sorted({key for call in want for key in (call, call.split('-')[0])})
        batches = [keys[i:i + LOCATIONS_BATCH] for i in range(0, len(keys), LOCATIONS_BATCH)]
        fetch = {'left': len(batches), 'found': {}, 'want': want, 'asking': True}   # call + base call: 2 batches
        self._places_pending.update(want)
        for batch in batches:
            ticket = core_query_async(self._win, 'userdb.locations',
                                      lambda ok, _err, value, f=fetch: self._places_done(f, ok, value), calls=batch)
            if not ticket:                  # no client (stand-ins) or refused at once: no answer will come
                self._places_done(fetch, False, None)
        fetch['asking'] = False

    def _places_done(self, fetch, ok, value):
        """ Tk thread: the answer of one userdb.locations query of a fetch; after its last one the places of the
        fetch are set (refused / failed: they stay unknown until POSITION_TTL) and the snapshot is shown again
        (places and the '…' of the list; not while still asking - the caller draws then) """
        if ok and isinstance(value, dict):
            fetch['found'].update(value)
        fetch['left'] -= 1
        if fetch['left'] > 0:
            return
        now, found = time.monotonic(), fetch['found']
        for call in fetch['want']:
            self._places_pending.discard(call)
            place = found.get(call) or found.get(call.split('-')[0])
            self._places[call] = (tuple(place) if place else None, now)
        if not fetch['asking']:
            try:
                if self._snap and self.winfo_exists():
                    self.update_snapshot(self._snap)        # the places in list, schema, map and detail
            except tk.TclError:
                pass                # window gone meanwhile: nothing to show

    def _place(self, call: str):
        """ (lat, lon, locator) of call from the User-DB (base call as fallback) or None; not known yet: asked
        without waiting (the answer shows it) """
        if call not in self._places:
            self._fetch_places([call])
        cached = self._places.get(call)
        return cached[0] if cached else None

    def _location(self, call: str):
        """(lat, lon) from the User-DB (base call as fallback), cached POSITION_TTL seconds."""
        place = self._place(call)
        pos = (float(place[0]), float(place[1])) if place and (place[0] or place[1]) else None
        if pos is None and self._net is not None and call == self._net.own:
            lat, lon = self._own_lat_lon()
            if lat or lon:
                pos = (lat, lon)
        return pos

    def _own_lat_lon(self) -> tuple:
        """ own position from the aprs_ais mirror: only lat and lon are read (the area also holds the APRS-IS
        login - nothing else of it is kept, shown or logged) """
        ais = mirror_of(self._win).get_CFG_aprs_ais() or {}
        try:
            return float(ais.get('ais_lat') or 0.0), float(ais.get('ais_lon') or 0.0)
        except (TypeError, ValueError):
            return 0.0, 0.0

    def _locator(self, call: str) -> str:
        place = self._place(call)
        return str(place[2] or '') if place else ''

    # ---- list ----------------------------------------------------------------------------------
    def _fill_list(self, gen=None):
        """ the rows of the list; PRIO 167: a big one in blocks of LIST_BLOCK rows, one block per Tk round, each
        made when it is put in (x50: making all rows was 0.2 s, putting them in 0.1 s at a stretch) """
        texts = {}

        def s(key):                             # the same few texts for every row: looked up once
            if key not in texts:
                texts[key] = self._getTabStr(key)
            return texts[key]
        self._fetch_places(list(self._net.nodes))       # PRIO 167: one query per LOCATIONS_BATCH, not per row
        nodes = list(self._net.nodes.items())

        def rows(part):
            out = []
            for call, node in part:
                pos = self._location(call)
                out.append((call, (
                    node_label(node), s(f'rt_kind_{node.kind}'), f"{STATE_SYMBOL.get(node.state, '')} "
                    f"{s('rt_reachable') if node.state in ('up', 'hidden', 'own', 'static') else s('rt_unreachable')}",
                    node.best_peer or '-', node.hops or '', fmt_ms(node.quality), node.routes or '', node.ip or '',
                    self._locator(call) if pos else '…' if call in self._places_pending else s('rt_no_location')),
                    (node.state,)))
            return out
        if len(nodes) <= LIST_BLOCK:
            self._list.set_rows(rows(nodes))
            self._list_done()
            return
        self.building = True
        self._list.keep_only(call for call, _node in nodes)
        self._list_block(self._gen if gen is None else gen, nodes, rows, 0, time.monotonic())

    def _aside_busy(self) -> bool:
        """ the window's helper thread copies a snapshot (it holds the GIL: every Tk call of a block would wait for
        it, 1000 rows took 1 s instead of 0.05 s) """
        fetch = getattr(self._win, '_snap_fetch', None)
        return getattr(fetch, 'busy', False) is True

    def _list_block(self, gen, nodes, rows, start, since):
        if gen != self._gen:
            return                              # a newer snapshot fills the list
        if self._aside_busy() and time.monotonic() - since < BLOCK_WAIT_MAX:
            self.after(BUILT_POLL_MS, lambda: self._list_block(gen, nodes, rows, start, since))
            return
        end = start + LIST_BLOCK
        last = end >= len(nodes)
        changed = self._list.add_rows(rows(nodes[start:end]), sort=False)
        self._list_changed = changed or (start > 0 and getattr(self, '_list_changed', False))
        if last:
            if self._list_changed and self._list._sort[0]:
                self._list._apply_sort()        # also when only an earlier block changed something
            self._list_done()
        else:
            self.after(1, lambda: self._list_block(gen, nodes, rows, end, time.monotonic()))

    def _list_done(self):
        self.building = False
        self._show_detail()

    # ---- schematic ----------------------------------------------------------------------------
    def _blend(self, color: str, share: float) -> str:
        """color mixed with the canvas background (share 0 = background, 1 = color): pale lines in every theme."""
        try:
            fg = self._canvas.winfo_rgb(color)
            bg = self._canvas.winfo_rgb(self._canvas.cget('background'))
        except tk.TclError:
            return color
        return '#' + ''.join(f'{int((f * share + b * (1 - share)) / 257):02x}' for f, b in zip(fg, bg))

    def _draw_schema(self, force=False):
        if self._net is None:
            return
        canvas = self._canvas
        width, height = canvas.winfo_width(), canvas.winfo_height()
        ring = layout_ring(self._net, self._last_peer)
        sig = (width, height, self._selected, self._zoom, self._pan,
               tuple(sorted((c, n.state, n.kind) for c, n in self._net.nodes.items())),
               tuple(sorted((e.a, e.b, e.kind, e.state, e.lock) for e in self._net.edges)),
               tuple(sorted(ring.group.items())))
        if sig == self._schema_sig and not force:
            return
        self._schema_sig = sig
        canvas.delete('all')
        if width < 50 or height < 50:
            return
        radius = (min(width, height) / 2 - 60) * self._zoom
        cx, cy = width / 2 + self._pan[0], height / 2 + self._pan[1]
        xy = {call: (cx + x * radius, cy + y * radius) for call, (x, y) in ring.pos.items()}
        anchor = {call: (cx + x * radius, cy + y * radius) for call, (x, y) in ring.anchors.items()}
        c = self._colors
        bg = canvas.cget('background')
        pale, spoke, lit = self._blend(c['off'], 0.45), self._blend(c['off'], 0.6), self._blend(c['up'], 0.55)
        selected = self._selected
        group = {dest: link for dest, link in ring.group.items() if link in anchor and dest in xy}
        dest_anchor = {dest: (cx + x * radius, cy + y * radius) for dest, (x, y) in ring.anchor_of.items()}

        def via_anchor(a, b):
            """way a -> b along the anchor circle (radially in, along, radially out), never as a chord across
            the ring (NETROM-86)"""
            return tuple(v for x, y in ring_path(ring, a, b) for v in (cx + x * radius, cy + y * radius))

        # 1 (back) per link a pale spoke to the anchor of its group and, for a wide group, a bus along the anchor
        # circle with one visible anchor per piece; short pale lines from its anchor to every destination.
        # A link whose group shows no destination (none known, or all hidden by the filter or the options
        # 'measured paths' / 'only routes over measured links') gets no spoke: it would end in the void
        # (user 23.12., NETROM-96)
        sizes = {}
        for link in group.values():
            sizes[link] = sizes.get(link, 0) + 1
        for link, (ax, ay) in anchor.items():
            if link not in xy or not sizes.get(link):
                continue
            thick = 2 + int(math.log2(1 + sizes.get(link, 0)))
            canvas.create_line(*xy[link], ax, ay, fill=spoke, width=thick)
            bus = ring.buses.get(link) or []
            if len(bus) > 1:
                points = [v for x, y in bus for v in (cx + x * radius, cy + y * radius)]
                canvas.create_line(*points, fill=spoke, width=2)
        for ax, ay in set(dest_anchor.values()):
            canvas.create_oval(ax - 3, ay - 3, ax + 3, ay + 3, fill=spoke, outline=spoke, tags=('anchor',))
        for dest, link in group.items():
            touch = selected in (dest, link)
            start = dest_anchor.get(dest, anchor[link])
            if selected == dest:
                canvas.create_line(*via_anchor(link, dest), fill=c['up'], width=2)
            else:
                canvas.create_line(*start, *xy[dest], fill=lit if touch else pale, width=1)
        # 2 checked and measured ways; alternatives only for the selected destination (a selected link gets a
        # counter instead of a fan over all its destinations)
        alt_count = {}
        for edge in self._net.edges:
            if edge.a not in xy or edge.b not in xy:
                continue
            if edge.kind == 'alt':
                alt_count[edge.a] = alt_count.get(edge.a, 0) + 1
                if edge.b == selected:
                    canvas.create_line(*via_anchor(edge.a, edge.b), fill=c['wait'], width=2, dash=(4, 3))
            elif edge.kind == 'nrr':
                canvas.create_line(*via_anchor(edge.a, edge.b), fill=c['own'], width=2, dash=(6, 2))
            elif edge.kind == 'check':
                canvas.create_line(*via_anchor(edge.a, edge.b), fill=c.get(edge.state, c['off']), width=2,
                                   dash=(3, 3))
        # 3 destinations
        for call, (x, y) in xy.items():
            node = self._net.nodes[call]
            if node.kind == 'dest':
                color = c.get(node.state, c['off'])
                size = 6 if call == selected else 4
                canvas.create_oval(x - size, y - size, x + size, y + size, fill=color,
                                   outline=c['own'] if call == selected else color,
                                   width=3 if call == selected else 1, tags=('node', f'n:{call}'))
        # 4 (front) the core: links with their lock marks, own node and links, labels on a background
        lock_marks = []
        for edge in self._net.edges:
            if edge.kind != 'link' or edge.a not in xy or edge.b not in xy:
                continue
            (x1, y1), (x2, y2) = xy[edge.a], xy[edge.b]
            # PRIO 10 (P10-3): transit locked -> dashed; the marks (E< E> T) near the link end, readable
            # without colour (colour only as addition: warning)
            canvas.create_line(x1, y1, x2, y2, fill=c.get(edge.state, c['off']), width=3,
                               dash=(8, 4) if 'T' in edge.lock.split() else None)
            if edge.lock:
                lock_marks.append((x1, y1, x2, y2, edge.lock))
        labels = LabelPlacer()

        def boxed(x, y, text, color, anchor_='center', tags=()):
            item = canvas.create_text(x, y, text=text, fill=color, font='TkSmallCaptionFont', anchor=anchor_,
                                      tags=tags)
            box = canvas.bbox(item)
            if box:
                canvas.tag_lower(canvas.create_rectangle(box[0] - 2, box[1] - 1, box[2] + 2, box[3] + 1, fill=bg,
                                                         outline=color, tags=tags), item)
                labels.take(box, force=True)

        def boxed_free(spots, text, color, tags=()):
            """label on the first free spot (x, y, anchor); the last spot is taken in any case (NETROM-86)"""
            item = canvas.create_text(0, 0, text=text, fill=color, font='TkSmallCaptionFont', tags=tags)
            for index, (sx, sy, anchor_) in enumerate(spots):
                canvas.coords(item, sx, sy)
                canvas.itemconfigure(item, anchor=anchor_)
                box = canvas.bbox(item)
                if box and labels.take(box, force=index == len(spots) - 1):
                    break
            box = canvas.bbox(item)
            if box:
                canvas.tag_lower(canvas.create_rectangle(box[0] - 2, box[1] - 1, box[2] + 2, box[3] + 1, fill=bg,
                                                         outline=color, tags=tags), item)

        own_label = None
        for call, (x, y) in xy.items():
            node = self._net.nodes[call]
            if node.kind == 'dest':
                continue
            size = {'own': 9, 'link': 7}.get(node.kind, 4)
            color = c.get(node.state, c['off'])
            canvas.create_oval(x - size, y - size, x + size, y + size, fill=color,
                               outline=c['own'] if call == selected else color,
                               width=3 if call == selected else 1, tags=('node', f'n:{call}'))
            if node.kind == 'own':
                own_label = (x, y, size, node_label(node), color, ('node', f'n:{call}'))
            else:
                right = x >= cx
                boxed(x + (size + 4 if right else -size - 4), y, node_label(node), color, 'w' if right else 'e',
                      ('node', f'n:{call}'))
                if call == selected and alt_count.get(call):
                    boxed(x, y + size + 12, self._getTabStr('rt_net_alt_count').format(n=alt_count[call]),
                          c['wait'], 'n')
        # the own name after the link names, on a free spot around the centre (NETROM-86: it covered link names)
        if own_label:
            x, y, size, text, color, tags = own_label
            boxed_free(((x, y - size - 4, 's'), (x, y + size + 4, 'n'), (x + size + 4, y - size, 'sw'),
                        (x - size - 4, y - size, 'se'), (x + size + 4, y + size, 'nw'), (x - size - 4, y + size, 'ne'),
                        (x, y - size - 4, 's')), text, color, tags)
        # lock marks (E< E> T) beside their edge on a free spot, never on a name (NETROM-86); readable on a
        # background, colour only as addition
        for x1, y1, x2, y2, text in lock_marks:
            boxed_free([(mx, my, 'center') for mx, my in mark_spots(x1, y1, x2, y2)], text, c['wait'], ('lock',))
        # 5 labels of the destinations: as many as fit (NETROM-86: none at all on a full ring was wrong), the
        # selected one always; in ring order, so that the shown ones spread evenly; never over another label
        order = sorted(xy, key=lambda k: (k != selected, ring.angle.get(k, 0.0), k))
        for call in order:
            node = self._net.nodes[call]
            if node.kind != 'dest':
                continue
            x, y = xy[call]
            if call != selected and not (0 <= x <= width and 0 <= y <= height):
                continue
            angle = math.atan2(y - cy, x - cx)          # outwards, away from the ring
            right = x >= cx
            item = canvas.create_text(x + 8 * math.cos(angle) + (2 if right else -2), y + 8 * math.sin(angle),
                                      text=node_label(node), anchor='w' if right else 'e',
                                      fill=c['own'] if call == selected else c.get(node.state, c['off']),
                                      font='TkSmallCaptionFont', tags=('node', f'n:{call}'))
            box = canvas.bbox(item)
            if box and not labels.take(box, force=call == selected):
                canvas.delete(item)

    # ---- zoom / move (schema) ------------------------------------------------------------------
    @property
    def _zoom(self) -> float:
        return self._view.zoom

    @_zoom.setter
    def _zoom(self, value: float):
        self._view.zoom = value

    @property
    def _pan(self) -> tuple:
        """ px: shift of the centre of the schema """
        return self._view.pan

    @_pan.setter
    def _pan(self, value: tuple):
        self._view.pan = value

    def _zoom_by(self, factor: float, at=None):
        """Zoom by factor around the point at (canvas px; None = centre of the canvas): it stays in place."""
        self._view.zoom_by(factor, at)

    def _zoom_fit(self):
        self._view.fit()

    def _call_at(self, x, y) -> str:
        """ the node drawn at canvas point (x, y), '' on the free canvas """
        for item in reversed(self._canvas.find_overlapping(x, y, x, y)):
            for tag in self._canvas.gettags(item):
                if tag.startswith('n:'):
                    return tag[2:]
        return ''

    def _canvas_call(self) -> str:
        item = self._canvas.find_withtag('current')
        for tag in self._canvas.gettags(item[0]) if item else ():
            if tag.startswith('n:'):
                return tag[2:]
        return ''

    def _canvas_click(self, _event):
        call = self._canvas_call()
        if call:
            self._select(call)

    # ---- right-click menu (PRIO 67 stage 2, gui/routing/node_menu.py) ----------------------------
    def _routable(self, call) -> bool:
        """a node of the network that is not the own one (no route check / connect to itself)"""
        node = self._net.nodes.get(call) if call and self._net is not None else None
        return node is not None and node.kind != 'own'

    def _canvas_entries(self) -> list:
        """the node under the mouse; none for the own node"""
        call = self._canvas_call()
        return node_menu.object_entries(self._win, call) if self._routable(call) else []

    # ---- map --------------------------------------------------------------------------------------
    def _ensure_map(self):
        if self._map is not None:
            return
        from gui.MapView.tkMapView_override import SafeTkinterMapView
        self._map = SafeTkinterMapView(root_win=self, master=self._map_f, corner_radius=0)
        self._map.pack(fill=tk.BOTH, expand=True)
        self._map.set_position(*self._own_lat_lon())
        self._map.set_zoom(6)
        self._layer = NetworkMapLayer(self._map, map_palette(), on_click=self._select)

    def _update_map(self):
        self._ensure_map()
        positions = {}
        self._fetch_places(list(self._net.nodes))       # PRIO 167: batched, without waiting
        for call in self._net.nodes:
            pos = self._location(call)
            if pos:
                positions[call] = pos
        self._layer.update(self._net.nodes, positions, self._net.edges)
        if positions and not self._fitted:
            self._fitted = True
            self._layer.fit(positions)
        missing = len(self._net.nodes) - len(positions)
        self._map_hint.configure(text=self._getTabStr('rt_map_hint').format(shown=len(positions), missing=missing))

    def tasker(self) -> bool:
        if self._map is not None and self._visible_view() == 2:
            return bool(self._map.tasker())
        return False

    def destroy_win(self):
        """Window close: stop the MapView threads like guiAPRSmon.destroy_win()."""
        if self._map is None:
            return
        if self._layer is not None:
            self._layer.clear()
        self._map.running = False
        self._map.image_load_queue_tasks = []
        self._map.image_load_queue_results = []
        for thread in self._map.get_threads():
            try:
                self._win.gui_root.add_thread_gc(thread)
            except Exception:
                pass

    def all_dead(self) -> bool:
        if self._map is None:
            return True
        return all(not thread.is_alive() for thread in self._map.get_threads())

    # ---- selection / detail -------------------------------------------------------------------
    def select_item(self, call: str):
        self._select(call)

    def _select(self, call: str):
        if not call:
            if self._list.selected() or not self._selected:
                return
            call = ''                   # list deselected (GUI-50): detail hint, no highlighted node
        self._selected = call
        self._show_detail()
        if self._visible_view() == 1:
            self._draw_schema()

    def _show_detail(self):
        s = self._getTabStr
        call = self._selected
        node = next((n for n in self._snap.get('nodes', []) if n['call'] == call), None)
        peer = next((p for p in self._snap.get('peers', []) if p['call'] == call), None)
        if node is None and peer is None:
            self._detail.set_text(s('rt_net_select'))
            return
        lines = [call]
        if peer is not None:
            lines.append(s('rt_net_detail_link').format(typ=peer['typ'], port=peer['port_id'],
                                                        state=peer['link_state'], q=fmt_ms(peer['quality'])))
        if node is not None:
            lines.append(s('rt_net_detail_node').format(
                alias=node['alias'] or '-', best=node['best_peer'] or '-', q=fmt_ms(node['best_quality']),
                hops=node['hops'], ip=node['ip'] or '-', since=fmt_age(node['first_seen']),
                changed=fmt_age(node['changed'])))
            lines.append(s('rt_all_ways') + ':')
            for route in self._full_routes().routes(node):     # P131: a remote GUI loads them on click
                lines.append(f"  {route['peer']:<9} {fmt_ms(route['quality']):>6} ms  hops {route['lt']:<2} "
                             f"timeout {route['timeout']}  rep {route['reported']}")
        pos = self._location(call)
        loc = self._locator(call)
        lines.append(s('rt_net_detail_pos').format(loc=loc or '-', pos=f'{pos[0]:.3f}, {pos[1]:.3f}' if pos else '-'))
        locks = self._snap.get('locks')
        lock_lines = locks_model.link_lines(locks, call, s) if peer is not None else []
        lock_lines += [ln for ln in (locks_model.dest_lines(locks, call, s) if node is not None else [])
                       if ln not in lock_lines]
        if lock_lines:              # PRIO 10: every lock of this link / destination with source and time
            lines.append(s('rt_col_locks') + ':')
            lines.extend('  ' + ln for ln in lock_lines)
        last = [r for r in self._snap.get('nrr', []) if r['dest'] == call]
        if last:
            lines.append(s('rt_net_detail_nrr').format(text=last[-1]['text'], age=fmt_age(last[-1]['finished'])))
        self._detail.set_text('\n'.join(lines))
