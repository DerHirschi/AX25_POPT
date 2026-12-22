"""
Tab 'Network' (ROADMAP 6.2 / 6.5.1): several views of the known network with one set of
filters – list, schematic (no geography) and map (positions from the User-DB; stations
without a known position appear in list and schematic only).

The map is created when its tab is opened for the first time (tile threads, tile
download) and follows the existing MapView mechanism (see map_layer.py).
"""
import time
import tkinter as tk
from tkinter import ttk

from cfg.logger_config import logger
from cfg.popt_config import POPT_CFG
from fnc.str_fnc import get_strTab
from gui.gui_classes.guiCL_bind import trace_owned
from gui.routing.node_menu import NodeMenu
from gui.routing.common import SortableTree, LogText, fmt_ms, fmt_age, palette, map_palette, theme_background, \
    STATE_SYMBOL
from gui.routing.map_layer import NetworkMapLayer
from gui.gui_classes.guiCL_tooltip import Tooltip
from gui.routing.topology import build_network, layout_schematic, NetFilter, node_label, view_prune, \
    normalize_view_cfg, VIEW_CFG_KEY, mark_link_locks
from gui.routing import locks_model

LIST_COLUMNS = [('call', 'rt_col_alias_call', 150), ('kind', 'rt_col_kind', 70, tk.CENTER),
                ('state', 'rt_col_state', 80, tk.CENTER), ('via', 'rt_col_via_link', 90, tk.CENTER),
                ('hops', 'Hops', 45, tk.CENTER), ('q', 'rt_col_runtime_ms', 80, tk.CENTER),
                ('ways', 'rt_col_ways', 45, tk.CENTER), ('ip', 'IP', 120), ('loc', 'rt_col_location', 90)]
POSITION_TTL = 60.0         # s: User-DB positions are looked up again after this time
ZOOM_MIN, ZOOM_MAX, ZOOM_STEP = 1.0, 8.0, 1.25      # schema zoom: factor of the fitted picture
TYPES = ('', 'I', 'N+', 'N', 'N-', 'F', 'L', 'L+')


class NetworkTab(ttk.Frame):
    parts = ('peers', 'nodes', 'nrr', 'check', 'locks')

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
        ttk.Label(bar, text=s('rt_filter') + ':').pack(side=tk.LEFT, padx=(8, 0))
        self._f_text = tk.StringVar(self)
        ttk.Entry(bar, textvariable=self._f_text, width=10).pack(side=tk.LEFT, padx=2)
        # the switches in a row of their own: one row was 33-54 px too wide at 1280x720 with wider fonts (user 22.12.)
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
        for widget in (self._f_link, self._f_reach, self._f_proto):
            widget.bind('<<ComboboxSelected>>', lambda _e: self._mark())
        for var in (self._f_hops, self._f_text):
            trace_owned(self, var, 'write', lambda *_a: self._mark())
        self._count = ttk.Label(bar, text='')
        self._count.pack(side=tk.RIGHT)
        # ---- options of schema and map (kept in the GUI settings; default: as before) ----
        vbar = ttk.Frame(self)
        vbar.pack(fill=tk.X, padx=4, pady=(0, 4))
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
        self._menu = NodeMenu(self, window, s)
        self._list.tree.bind('<Button-3>', self._list_menu)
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
        self._canvas.bind('<MouseWheel>', self._wheel)
        self._canvas.bind('<Button-4>', self._wheel)
        self._canvas.bind('<Button-5>', self._wheel)
        self._canvas.bind('<ButtonPress-1>', self._drag_start, add='+')
        self._canvas.bind('<B1-Motion>', self._drag_move)
        self._canvas.tag_bind('node', '<Button-1>', self._canvas_click)
        self._canvas.tag_bind('node', '<Button-3>', self._canvas_menu)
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
        self._positions = {}        # call -> ((lat, lon) | None, looked-up time)
        self._map = None
        self._layer = None
        self._fitted = False
        self._zoom = ZOOM_MIN
        self._pan = (0.0, 0.0)      # px: shift of the centre of the schema
        self._drag = None           # (x, y, pan) while the background is dragged
        self.dirty = False

    # ---- filters -------------------------------------------------------------------------
    def _mark(self):
        self.dirty = True

    def _view_option(self):
        POPT_CFG.set_guiPARM_main({VIEW_CFG_KEY: {'measured_only': bool(self._v_measured.get()),
                                                  'hide_no_route': bool(self._v_no_route.get())}})
        self._mark()

    def _filter(self) -> NetFilter:
        try:
            hops = int(self._f_hops.get() or 0)
        except ValueError:
            hops = 0
        return NetFilter(link=self._f_link.get(), reachable=self._reach_values[max(0, self._f_reach.current())],
                         max_hops=hops, protocol=self._f_proto.get(), ip_only=self._f_ip.get(),
                         text=self._f_text.get().strip(), alternatives=self._f_alt.get())

    def _visible_view(self) -> int:
        try:
            return self._views.index(self._views.select())
        except tk.TclError:
            return 0

    # ---- update ------------------------------------------------------------------------------
    def update_snapshot(self, snap):
        self._snap = snap
        links = [''] + sorted(p['call'] for p in snap.get('peers', []))
        if tuple(self._f_link['values']) != tuple(links):
            self._f_link.configure(values=links)
        nrr = snap.get('nrr', [])[-10:] if self._f_nrr.get() else []
        self._net = mark_link_locks(build_network(snap, nrr=nrr, flt=self._filter()), snap.get('locks'))
        if self._f_located.get():
            self._drop_unlocated()
        view = self._visible_view()
        if view in (1, 2):          # options of schema and map; the list shows every destination of the filter
            view_prune(self._net, snap, measured_only=self._v_measured.get(), hide_no_route=self._v_no_route.get())
        dests = sum(1 for n in self._net.nodes.values() if n.kind == 'dest')
        self._count.configure(text=self._getTabStr('rt_net_count').format(
            dests=dests, total=len(snap.get('nodes', [])), links=len(snap.get('peers', []))))
        if view == 0:
            self._fill_list()
        elif view == 1:
            self._draw_schema()
        else:
            self._update_map()
        self._show_detail()

    def _drop_unlocated(self):
        """Filter 'with location only': destinations without a User-DB position are hidden
        (own node and links stay, they carry the structure)."""
        net = self._net
        gone = {call for call, node in net.nodes.items() if node.kind == 'dest' and not self._location(call)}
        for call in gone:
            del net.nodes[call]
        net.edges = [e for e in net.edges if e.a not in gone and e.b not in gone]

    def _location(self, call: str):
        """(lat, lon) from the User-DB (base call as fallback), cached POSITION_TTL seconds."""
        now = time.monotonic()
        cached = self._positions.get(call)
        if cached is not None and now - cached[1] < POSITION_TTL:
            return cached[0]
        pos = None
        try:
            user_db = self._win.popt.get_userDB()
            for key in (call, call.split('-')[0]):
                lat, lon, _loc = user_db.get_location(key)
                if lat or lon:
                    pos = (float(lat), float(lon))
                    break
        except Exception as ex:
            logger.debug(f'Routing map: no position for {call}: {ex}')
        if pos is None and self._net is not None and call == self._net.own:
            ais = POPT_CFG.get_CFG_aprs_ais()
            if ais.get('ais_lat') or ais.get('ais_lon'):
                pos = (float(ais.get('ais_lat', 0.0)), float(ais.get('ais_lon', 0.0)))
        self._positions[call] = (pos, now)
        return pos

    def _locator(self, call: str) -> str:
        try:
            user_db = self._win.popt.get_userDB()
            return user_db.get_location(call)[2] or user_db.get_location(call.split('-')[0])[2] or ''
        except Exception:
            return ''

    # ---- list ----------------------------------------------------------------------------------
    def _fill_list(self):
        s = self._getTabStr
        rows = []
        for call, node in self._net.nodes.items():
            pos = self._location(call)
            rows.append((call, (
                node_label(node), s(f'rt_kind_{node.kind}'), f"{STATE_SYMBOL.get(node.state, '')} "
                f"{s('rt_reachable') if node.state in ('up', 'hidden', 'own', 'static') else s('rt_unreachable')}",
                node.best_peer or '-', node.hops or '', fmt_ms(node.quality), node.routes or '', node.ip or '',
                self._locator(call) if pos else s('rt_no_location')), (node.state,)))
        self._list.set_rows(rows)

    # ---- schematic ----------------------------------------------------------------------------
    def _draw_schema(self, force=False):
        if self._net is None:
            return
        canvas = self._canvas
        width, height = canvas.winfo_width(), canvas.winfo_height()
        sig = (width, height, self._selected, self._zoom, self._pan,
               tuple(sorted((c, n.state, n.kind) for c, n in self._net.nodes.items())),
               tuple(sorted((e.a, e.b, e.kind, e.state, e.lock) for e in self._net.edges)))
        if sig == self._schema_sig and not force:
            return
        self._schema_sig = sig
        canvas.delete('all')
        if width < 50 or height < 50:
            return
        pos = layout_schematic(self._net)
        radius = (min(width, height) / 2 - 60) * self._zoom
        cx, cy = width / 2 + self._pan[0], height / 2 + self._pan[1]
        xy = {call: (cx + x * radius, cy + y * radius) for call, (x, y) in pos.items()}
        c = self._colors
        selected = self._selected
        # links last: they stay visible where destination lines cross them
        edges = sorted(self._net.edges, key=lambda e: e.kind == 'link')
        lock_marks = []
        for edge in edges:
            if edge.a not in xy or edge.b not in xy:
                continue
            (x1, y1), (x2, y2) = xy[edge.a], xy[edge.b]
            touch = selected in (edge.a, edge.b)
            if edge.kind == 'link':
                # PRIO 10 (P10-3): transit locked -> dashed; the marks (E< E> T) near the link end, readable
                # without colour (colour only as addition: warning)
                canvas.create_line(x1, y1, x2, y2, fill=c.get(edge.state, c['off']), width=3,
                                   dash=(8, 4) if 'T' in edge.lock.split() else None)
                if edge.lock:
                    lock_marks.append((x1 + (x2 - x1) * 0.7, y1 + (y2 - y1) * 0.7, edge.lock))
            elif edge.kind == 'best':
                canvas.create_line(x1, y1, x2, y2, fill=c['up'] if touch else c['off'], width=2 if touch else 1)
            elif edge.kind == 'alt':
                if touch:
                    canvas.create_line(x1, y1, x2, y2, fill=c['wait'], dash=(4, 3))
            elif edge.kind == 'nrr':
                canvas.create_line(x1, y1, x2, y2, fill=c['own'], width=2, dash=(6, 2))
            elif edge.kind == 'check':
                canvas.create_line(x1, y1, x2, y2, fill=c.get(edge.state, c['off']), width=2, dash=(3, 3))
        for x, y, text in lock_marks:   # on top of the lines, with a background so that it stays readable
            item = canvas.create_text(x, y, text=text, fill=c['wait'], font='TkSmallCaptionFont', tags=('lock',))
            box = canvas.bbox(item)
            if box:
                canvas.tag_lower(canvas.create_rectangle(box[0] - 2, box[1] - 1, box[2] + 2, box[3] + 1,
                                                         fill=canvas.cget('background'), outline=c['wait'],
                                                         tags=('lock',)), item)
        dense = sum(1 for n in self._net.nodes.values() if n.kind == 'dest') > 60 * self._zoom   # zoomed: labels
        for call, (x, y) in xy.items():
            node = self._net.nodes[call]
            size = {'own': 9, 'link': 7}.get(node.kind, 4)
            color = c.get(node.state, c['off'])
            outline = c['own'] if call == selected else color
            canvas.create_oval(x - size, y - size, x + size, y + size, fill=color, outline=outline,
                               width=3 if call == selected else 1, tags=('node', f'n:{call}'))
            if node.kind == 'own':
                canvas.create_text(x, y - size - 4, text=node_label(node), anchor='s', fill=color,
                                   font='TkSmallCaptionFont', tags=('node', f'n:{call}'))
            elif node.kind != 'dest' or not dense or call == selected:
                anchor = 'w' if x >= cx else 'e'
                offset = size + 4 if anchor == 'w' else -size - 4
                canvas.create_text(x + offset, y, text=node_label(node), anchor=anchor, fill=color,
                                   font='TkSmallCaptionFont', tags=('node', f'n:{call}'))

    # ---- zoom / move (schema) ------------------------------------------------------------------
    def _zoom_by(self, factor: float, at=None):
        """Zoom by factor around the point at (canvas px; None = centre of the canvas): it stays in place."""
        old = self._zoom
        new = min(ZOOM_MAX, max(ZOOM_MIN, old * factor))
        if new == old:
            return
        width, height = self._canvas.winfo_width(), self._canvas.winfo_height()
        mx, my = at if at is not None else (width / 2, height / 2)
        cx, cy = width / 2 + self._pan[0], height / 2 + self._pan[1]
        k = new / old
        self._pan = (mx - (mx - cx) * k - width / 2, my - (my - cy) * k - height / 2)
        if new == ZOOM_MIN:
            self._pan = (0.0, 0.0)          # fully out: the fitted picture again
        self._zoom = new
        self._zoom_label.configure(text=f'{round(new * 100)} %')
        self._draw_schema()

    def _zoom_fit(self):
        self._zoom, self._pan = ZOOM_MIN, (0.0, 0.0)
        self._zoom_label.configure(text='100 %')
        self._draw_schema()

    def _wheel(self, event):
        up = getattr(event, 'num', 0) == 4 or getattr(event, 'delta', 0) > 0
        self._zoom_by(ZOOM_STEP if up else 1 / ZOOM_STEP, at=(event.x, event.y))
        return 'break'

    def _drag_start(self, event):
        on_node = bool(self._canvas.find_withtag('current')) and bool(self._canvas_call())
        self._drag = None if on_node or self._zoom == ZOOM_MIN else (event.x, event.y, self._pan)

    def _drag_move(self, event):
        if self._drag is None:
            return
        x0, y0, (px, py) = self._drag
        self._pan = (px + event.x - x0, py + event.y - y0)
        self._draw_schema()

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

    # ---- right-click menu (same as Betrieb › Ziele) ---------------------------------------------
    def _popup(self, event, call: str):
        node = self._net.nodes.get(call) if call and self._net is not None else None
        if node is None or node.kind == 'own':
            return                          # no route check / connect to the own node
        self._menu.popup(event, call)

    def _list_menu(self, event):
        iid = self._list.tree.identify_row(event.y)
        if iid:
            self._list.tree.selection_set(iid)
            self._list.tree.focus(iid)
            self._popup(event, iid)

    def _canvas_menu(self, _event):
        call = self._canvas_call()
        if call:
            self._select(call)
            self._popup(_event, call)

    # ---- map --------------------------------------------------------------------------------------
    def _ensure_map(self):
        if self._map is not None:
            return
        from gui.MapView.tkMapView_override import SafeTkinterMapView
        self._map = SafeTkinterMapView(root_win=self, master=self._map_f, corner_radius=0)
        self._map.pack(fill=tk.BOTH, expand=True)
        ais = POPT_CFG.get_CFG_aprs_ais()
        self._map.set_position(ais.get('ais_lat', 0.0), ais.get('ais_lon', 0.0))
        self._map.set_zoom(6)
        self._layer = NetworkMapLayer(self._map, map_palette(), on_click=self._select)

    def _update_map(self):
        self._ensure_map()
        positions = {}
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
            for route in node['routes']:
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
