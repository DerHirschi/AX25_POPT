"""
PRIO 101 (SKIZZE_PRIO101.md 1.2): the schema of a network view on a tk.Canvas - stations by gui/netmap/layout,
edges by gui/netmap/styles (line and colour per layer, strength and '?' per certainty). Tk thread only, draws only
what it is given (no core access); redrawn after a resize (once per idle round) and on show().

    NetCanvas(master, on_select=fnc(call), compact=False)
    .show(view, marked=set of (a, b) pairs, selected='')
    .selected
"""
import math
import tkinter as tk
from tkinter import ttk

from gui.netmap import layout, styles
from gui.routing.common import is_dark, palette, theme_background, theme_foreground

R_NODE = 7
R_OWN = 10
MARK_COLOUR = '#e67e22'         # a found way (route search / connect chain): orange, wider, on top


def _lighter_tk(widget, colour: str, share: float = styles.LIGHTER) -> str:
    try:
        r, g, b = (v // 256 for v in widget.winfo_rgb(colour))
    except tk.TclError:
        return colour
    return '#%02x%02x%02x' % tuple(int(c + (255 - c) * share) for c in (r, g, b))


class NetCanvas(ttk.Frame):
    def __init__(self, master, on_select=None, compact: bool = False):
        super().__init__(master)
        self._on_select = on_select
        self._compact = compact
        self.canvas = tk.Canvas(self, highlightthickness=0, background=theme_background(self) or None)
        self.canvas.pack(fill=tk.BOTH, expand=True)
        self._view = None
        self._marked = set()
        self.selected = ''
        self._pending = None
        self._size = (0, 0)
        self.positions = {}
        self.canvas.bind('<Configure>', self._resized)
        self.canvas.bind('<Button-1>', self._click)

    # ---------------------------------------------------------------- public
    def show(self, view, marked=None, selected: str = None):
        self._view = view
        self._marked = {tuple(sorted(p)) for p in (marked or ())}
        if selected is not None:
            self.selected = selected
        self._redraw_soon()

    # ---------------------------------------------------------------- drawing
    def _resized(self, event):
        if (event.width, event.height) != self._size:
            self._size = (event.width, event.height)
            self._redraw_soon()

    def _redraw_soon(self):
        if self._pending is None:
            self._pending = self.after_idle(self._redraw)

    def _redraw(self):
        self._pending = None
        try:
            self.draw()
        except tk.TclError:
            pass                        # the window is going

    def _colour(self, role: str) -> str:
        if role == 'theme_up':
            return palette(self).get('up') or '#2e8b57'
        return role

    def draw(self):
        c = self.canvas
        c.delete('all')
        view = self._view
        if view is None or not view.stations:
            return
        # not mapped yet (window just built, or withdrawn): the requested size
        w = c.winfo_width() if c.winfo_width() > 1 else c.winfo_reqwidth()
        h = c.winfo_height() if c.winfo_height() > 1 else c.winfo_reqheight()
        w, h = max(50, w), max(50, h)
        pos = self.positions = layout.ring_layout(view, w, h)
        fg = theme_foreground(self)
        for edge in view.edges:
            if edge.a in pos and edge.b in pos:
                self._edge(edge, pos[edge.a], pos[edge.b])
        c.tag_raise('edge_marked')         # a found way over the other lines, under the stations
        for call, st in view.stations.items():
            self._station(call, st, pos[call], fg, view.rings.get(call))

    def _edge(self, edge, p1, p2):
        c = self.canvas
        st = styles.edge_style(edge.layer, edge.cert, edge.n)
        colour = self._colour(st.colour)
        if edge.cert == 'reported' and not colour.startswith('#'):
            colour = _lighter_tk(self, colour)
        marked = tuple(sorted((edge.a, edge.b))) in self._marked
        kw = dict(fill=MARK_COLOUR if marked else colour, width=st.width + (2 if marked else 0),
                  tags=('edge', 'edge_marked') if marked else ('edge',))
        if st.dash:
            kw['dash'] = st.dash
        if st.double and not marked:
            dx, dy = p2[0] - p1[0], p2[1] - p1[1]
            length = math.hypot(dx, dy) or 1.0
            ox, oy = -dy / length * 1.5, dx / length * 1.5
            c.create_line(p1[0] + ox, p1[1] + oy, p2[0] + ox, p2[1] + oy, **kw)
            c.create_line(p1[0] - ox, p1[1] - oy, p2[0] - ox, p2[1] - oy, **kw)
        else:
            if edge.dir in ('ab', 'ba'):
                kw['arrow'] = tk.LAST if edge.dir == 'ab' else tk.FIRST
            c.create_line(*p1, *p2, **kw)
        if st.mark:
            c.create_text((p1[0] + p2[0]) / 2, (p1[1] + p2[1]) / 2, text=st.mark, fill=colour,
                          font='TkSmallCaptionFont', tags=('edge',))

    def _station(self, call, st, p, fg, ring):
        c = self.canvas
        shape, hollow = styles.station_shape(st.typ, st.unproven)
        r = R_OWN if st.typ == 'own' else R_NODE
        x, y = p
        sel = call == self.selected
        colour = palette(self).get('up' if ring is not None else 'off') or fg
        fill = '' if hollow else colour
        outline = MARK_COLOUR if sel else fg
        tags = ('station', 'shape', 'st:' + call)
        width = 3 if sel else 1
        if shape == 'square':
            c.create_rectangle(x - r, y - r, x + r, y + r, fill=fill, outline=outline, width=width, tags=tags)
        elif shape == 'diamond':
            c.create_polygon(x, y - r, x + r, y, x, y + r, x - r, y, fill=fill, outline=outline, width=width,
                             tags=tags)
        elif shape == 'pentagon':
            pts = []
            for i in range(5):
                a = -math.pi / 2 + 2 * math.pi * i / 5
                pts += [x + r * math.cos(a), y + r * math.sin(a)]
            c.create_polygon(*pts, fill=fill, outline=outline, width=width, tags=tags)
        else:
            c.create_oval(x - r, y - r, x + r, y + r, fill=fill, outline=outline, width=width, tags=tags)
            if shape == 'double_circle':
                c.create_oval(x - r - 3, y - r - 3, x + r + 3, y + r + 3, outline=outline, tags=tags)
        if self._compact and st.typ != 'own' and not sel:
            return
        shade = styles.label_shade(None if st.last is None else max(0.0, _now() - st.last))
        text_fg = fg if shade != 'grey' else (palette(self).get('off') or fg)
        label = f'{st.alias}:{call}' if st.alias and st.typ != 'bbs' else call
        font = 'TkSmallCaptionFont' if shade != 'full' else 'TkDefaultFont'
        tags = ('station', 'label', 'st:' + call)
        item = c.create_text(x, y + r + 2, text=label, anchor=tk.N, fill=text_fg, font=font, tags=tags)
        box = c.bbox(item)
        if box:
            bg = theme_background(self) or ('#202020' if is_dark(self) else '#ffffff')
            c.tag_lower(c.create_rectangle(box[0] - 1, box[1], box[2] + 1, box[3], fill=bg, outline='',
                                           tags=tags), item)

    # ---------------------------------------------------------------- input
    def call_at(self, x, y) -> str:
        """ the station under x, y: its shape before any label (a label may lie over a neighbour) """
        items = list(reversed(self.canvas.find_overlapping(x - 3, y - 3, x + 3, y + 3)))
        for want in ('shape', 'label'):
            for item in items:
                tags = self.canvas.gettags(item)
                if want in tags:
                    return next((t[3:] for t in tags if t.startswith('st:')), '')
        return ''

    def _click(self, event):
        call = self.call_at(event.x, event.y)
        if not call:
            return
        self.selected = call
        self._redraw_soon()
        if self._on_select is not None:
            self._on_select(call)

    def destroy(self):
        if self._pending is not None:
            try:
                self.after_cancel(self._pending)
            except tk.TclError:
                pass
            self._pending = None
        super().destroy()


def _now() -> float:
    import time
    return time.time()
