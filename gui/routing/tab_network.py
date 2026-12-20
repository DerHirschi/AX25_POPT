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
from gui.routing.node_menu import NodeMenu
from gui.routing.common import SortableTree, LogText, fmt_ms, fmt_age, palette, map_palette, theme_background, \
    STATE_SYMBOL
from gui.routing.map_layer import NetworkMapLayer
from gui.routing.topology import build_network, layout_schematic, NetFilter, node_label

LIST_COLUMNS = [('call', 'rt_col_alias_call', 150), ('kind', 'rt_col_kind', 70, tk.CENTER),
                ('state', 'rt_col_state', 80, tk.CENTER), ('via', 'rt_col_via_link', 90, tk.CENTER),
                ('hops', 'Hops', 45, tk.CENTER), ('q', 'rt_col_runtime_ms', 80, tk.CENTER),
                ('ways', 'rt_col_ways', 45, tk.CENTER), ('ip', 'IP', 120), ('loc', 'rt_col_location', 90)]
POSITION_TTL = 60.0         # s: User-DB positions are looked up again after this time
TYPES = ('', 'I', 'N+', 'N', 'N-', 'F', 'L', 'L+')


class NetworkTab(ttk.Frame):
    parts = ('peers', 'nodes', 'nrr', 'check')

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
        ttk.Label(bar, text=s('rt_filter') + ':').pack(side=tk.LEFT, padx=(8, 0))
        self._f_text = tk.StringVar(self)
        ttk.Entry(bar, textvariable=self._f_text, width=10).pack(side=tk.LEFT, padx=2)
        for widget in (self._f_link, self._f_reach, self._f_proto):
            widget.bind('<<ComboboxSelected>>', lambda _e: self._mark())
        for var in (self._f_hops, self._f_text):
            var.trace_add('write', lambda *_a: self._mark())
        self._count = ttk.Label(bar, text='')
        self._count.pack(side=tk.RIGHT)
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
        self._canvas = tk.Canvas(schema_f, highlightthickness=0)
        if theme_background(self):
            self._canvas.configure(background=theme_background(self))
        self._canvas.pack(fill=tk.BOTH, expand=True)
        self._canvas.bind('<Configure>', lambda _e: self._draw_schema(force=True))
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
        self.dirty = False

    # ---- filters -------------------------------------------------------------------------
    def _mark(self):
        self.dirty = True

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
        self._net = build_network(snap, nrr=nrr, flt=self._filter())
        if self._f_located.get():
            self._drop_unlocated()
        dests = sum(1 for n in self._net.nodes.values() if n.kind == 'dest')
        self._count.configure(text=self._getTabStr('rt_net_count').format(
            dests=dests, total=len(snap.get('nodes', [])), links=len(snap.get('peers', []))))
        view = self._visible_view()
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
        sig = (width, height, self._selected,
               tuple(sorted((c, n.state, n.kind) for c, n in self._net.nodes.items())),
               tuple(sorted((e.a, e.b, e.kind, e.state) for e in self._net.edges)))
        if sig == self._schema_sig and not force:
            return
        self._schema_sig = sig
        canvas.delete('all')
        if width < 50 or height < 50:
            return
        pos = layout_schematic(self._net)
        radius = min(width, height) / 2 - 60
        cx, cy = width / 2, height / 2
        xy = {call: (cx + x * radius, cy + y * radius) for call, (x, y) in pos.items()}
        c = self._colors
        selected = self._selected
        # links last: they stay visible where destination lines cross them
        edges = sorted(self._net.edges, key=lambda e: e.kind == 'link')
        for edge in edges:
            if edge.a not in xy or edge.b not in xy:
                continue
            (x1, y1), (x2, y2) = xy[edge.a], xy[edge.b]
            touch = selected in (edge.a, edge.b)
            if edge.kind == 'link':
                canvas.create_line(x1, y1, x2, y2, fill=c.get(edge.state, c['off']), width=3)
            elif edge.kind == 'best':
                canvas.create_line(x1, y1, x2, y2, fill=c['up'] if touch else c['off'], width=2 if touch else 1)
            elif edge.kind == 'alt':
                if touch:
                    canvas.create_line(x1, y1, x2, y2, fill=c['wait'], dash=(4, 3))
            elif edge.kind == 'nrr':
                canvas.create_line(x1, y1, x2, y2, fill=c['own'], width=2, dash=(6, 2))
            elif edge.kind == 'check':
                canvas.create_line(x1, y1, x2, y2, fill=c.get(edge.state, c['off']), width=2, dash=(3, 3))
        dense = sum(1 for n in self._net.nodes.values() if n.kind == 'dest') > 60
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
        last = [r for r in self._snap.get('nrr', []) if r['dest'] == call]
        if last:
            lines.append(s('rt_net_detail_nrr').format(text=last[-1]['text'], age=fmt_age(last[-1]['finished'])))
        self._detail.set_text('\n'.join(lines))
