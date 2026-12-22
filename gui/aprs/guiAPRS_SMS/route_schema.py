"""
APRS messages: route schema (PRIO 32 M4, BESTAND_APRS_MSG §2.1). A linear drawing in the style of the
routing window (gui/routing/tab_network): one row per received copy, the first (primary) one bold;
used hops solid, unused path rest and planned hops dashed and grey. Clicking a station calls
on_click(key); select(key) marks one (the map does the same, see to_map()).
The model is Tk-free: ax25aprs/aprs_msg_route.py.
Review DEV-GUI (GUI>APRS-18): background and colours from the theme (again on <<ThemeChanged>>), columns as wide as
the widest name in TkSmallCaptionFont, a route without hops draws nothing, empty_text in the middle without data.
"""
import tkinter as tk
import tkinter.font as tkfont

from ax25aprs.aprs_msg_route import layout_routes, route_graph
from gui.routing.common import palette, theme_background, theme_foreground
from gui.routing.topology import NetEdge, NetNode

KIND_STATE = {'sender': 'static', 'digi': 'up', 'alias': 'wait', 'unused': 'off', 'igate': 'static',
              'aprs-is': 'hidden', 'own': 'own', 'dest': 'static'}
KIND_SIZE = {'own': 8, 'sender': 7, 'dest': 7, 'aprs-is': 7}
MARGIN_X, MARGIN_Y, ROW_MIN, COL_MIN = 40, 28, 46, 70
LABEL_GAP = 12                  # px between two names of neighbouring columns


def node_label(hop: dict) -> str:
    if hop.get('kind') == 'own' and hop.get('port') not in (None, ''):
        return f"{hop['call']} ({hop['port']})"
    return hop.get('call', '')


class RouteSchema(tk.Canvas):
    def __init__(self, master, on_click=None, empty_text='', **kw):
        kw.setdefault('highlightthickness', 0)
        super().__init__(master, **kw)
        self._on_click = on_click
        self._empty_text = empty_text
        self._routes = []
        self._selected = None
        self._theme()
        self.bind('<Configure>', lambda _e: self.redraw())
        self.bind('<<ThemeChanged>>', lambda _e: (self._theme(), self.redraw()), add='+')
        self.tag_bind('node', '<Button-1>', self._click)

    def _theme(self):
        """ colours of the current ttk theme (also as a widget on its own, not only inside the window) """
        self._colors = palette(self)
        self._fg = theme_foreground(self)
        background = theme_background(self)
        if background:
            self.configure(background=background)

    def _label_width(self, texts) -> int:
        try:
            font = tkfont.Font(root=self, name='TkSmallCaptionFont', exists=True)
        except tk.TclError:
            return 8 * max((len(t) for t in texts), default=0)
        return max((font.measure(t) for t in texts), default=0)

    def set_routes(self, routes: list):
        self._routes = list(routes or [])
        self.redraw()

    def select(self, key):
        self._selected = key
        self.redraw()

    def _click(self, _event):
        tags = self.gettags('current')
        key = next((t[2:] for t in tags if t.startswith('n:')), None)
        if key is None:
            return
        self.select(key)
        if self._on_click:
            self._on_click(key)

    def redraw(self):
        self.delete('all')
        grid = layout_routes(self._routes) if self._routes else {}
        if not grid:                    # no data, or routes without hops
            if self._empty_text:
                self.create_text(self.winfo_width() / 2, self.winfo_height() / 2, text=self._empty_text,
                                 fill=self._colors['off'], font='TkSmallCaptionFont', tags=('empty',))
            self.configure(scrollregion=(0, 0, 0, 0))
            return
        nodes, edges = route_graph(self._routes)
        label_w = self._label_width([node_label(hop) for hop in nodes.values()])
        margin_x = max(MARGIN_X, label_w / 2 + 6)
        col_min = max(COL_MIN, label_w + LABEL_GAP)
        cols = max(c for c, _r in grid.values()) + 1
        width = max(self.winfo_width(), 2 * margin_x + col_min)
        step_x = max(col_min, (width - 2 * margin_x) / max(cols - 1, 1))
        xy = {k: (margin_x + c * step_x, MARGIN_Y + r * ROW_MIN) for k, (c, r) in grid.items()}
        c = self._colors
        for edge in sorted(edges, key=lambda e: e['primary']):        # primary on top
            if edge['a'] not in xy or edge['b'] not in xy:
                continue
            (x1, y1), (x2, y2) = xy[edge['a']], xy[edge['b']]
            color = c['up'] if edge['used'] else c['off']
            self.create_line(x1, y1, x2, y2, fill=color, width=3 if edge['primary'] else 1,
                             dash=None if edge['used'] else (4, 3), arrow=tk.LAST, arrowshape=(8, 10, 3))
        for key, (x, y) in xy.items():
            hop = nodes[key]
            size = KIND_SIZE.get(hop['kind'], 5)
            color = c.get(KIND_STATE.get(hop['kind'], 'off'), c['off'])
            sel = key == self._selected
            self.create_oval(x - size, y - size, x + size, y + size, fill=color,
                             outline=c['own'] if sel else color, width=3 if sel else 1, tags=('node', f'n:{key}'))
            self.create_text(x, y + size + 3, text=node_label(hop), anchor='n',
                             fill=self._fg if hop['used'] or hop['kind'] in ('own', 'dest') else c['off'],
                             font='TkSmallCaptionFont', tags=('node', f'n:{key}'))
        self.configure(scrollregion=self.bbox('all') or (0, 0, 0, 0))


def to_map(routes: list) -> tuple:
    """ routes -> (nodes {key: NetNode}, positions {key: (lat, lon)}, edges [NetEdge]) for
        gui.routing.map_layer.NetworkMapLayer; hops without a position stay off the map """
    nodes, edges = route_graph(routes)
    net_nodes, positions = {}, {}
    for key, hop in nodes.items():
        if not hop.get('pos'):
            continue
        net_nodes[key] = NetNode(call=key, kind='own' if hop['kind'] == 'own' else 'dest',
                                 state=KIND_STATE.get(hop['kind'], 'off'))
        positions[key] = hop['pos']
    net_edges = [NetEdge(a=e['a'], b=e['b'], kind='best', state='up' if e['used'] else 'off')
                 for e in edges if e['a'] in positions and e['b'] in positions]
    return net_nodes, positions, net_edges

