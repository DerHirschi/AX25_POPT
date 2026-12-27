"""
PRIO 101 (SKIZZE_PRIO101.md 1.2): the schema of a network view on a tk.Canvas - stations by gui/netmap/layout,
edges by gui/netmap/styles (line and colour per layer, strength and '?' per certainty). Tk thread only, draws only
what it is given (no core access); redrawn after a resize (once per idle round) and on show().

    NetCanvas(master, on_select=fnc(call), compact=False, tip_text=fnc(kind, obj), on_menu=fnc(call, event))
    .show(view, marked=set of (a, b) pairs, selected='', nearest='')   nearest: the node a way search reached
                                                                         nearest to its target (A6), a dashed ring
    .selected
    .zoom_by(factor, at=None) / .zoom_fit()  zoom 1-8x around a point, as in the routing schema (R71, A3): mouse
                                             wheel, the small bar at the top right; dragging the empty canvas moves
                                             the zoomed picture
tip_text('station', call) / tip_text('edge', Edge) gives the tooltip ('' none); on_menu(call, event) for a
right click on a station (call '' on the empty canvas).
FWD frame (R71 C2/C3): edge_colour(edge) -> colour or None (the run time), badge(call) -> 'down' (red cross) /
'held' (a lock) / '', on_double(call) for a double click on a station; a box with the flag 'passive' is hollow.
"""
import math
import tkinter as tk
from tkinter import ttk

from gui.gui_classes.guiCL_tooltip import Tooltip
from gui.netmap import layout, styles
from gui.routing.common import is_dark, palette, theme_background, theme_foreground

R_NODE = 7
R_OWN = 10
MARK_COLOUR = '#e67e22'         # a found way (route search / connect chain): orange, wider, on top
DOWN_COLOUR = '#c0392b'         # a partner that is down: a red cross over its box (FWD frame)
ZOOM_MIN, ZOOM_MAX, ZOOM_STEP = 1.0, 8.0, 1.25      # as gui/routing/tab_network.py


def _lighter_tk(widget, colour: str, share: float = styles.LIGHTER) -> str:
    try:
        r, g, b = (v // 256 for v in widget.winfo_rgb(colour))
    except tk.TclError:
        return colour
    return '#%02x%02x%02x' % tuple(int(c + (255 - c) * share) for c in (r, g, b))


class CanvasTip(Tooltip):
    """ the tooltip of the item under the mouse: text_of(item tags) ('' = none); moving to another item shows its
        text (as guiCL_tooltip.CellTip for tree cells) """

    def __init__(self, canvas, text_of, **kw):
        self._text_of = text_of
        self._item = None
        self._pointer = (0, 0)
        super().__init__(canvas, self._item_text, focus=False, **kw)
        canvas.bind('<Motion>', self._motion, add='+')

    def _item_text(self) -> str:
        return self._text_of(self._item) if self._item else ''

    def _motion(self, event):
        self._pointer = (event.x, event.y)
        key = self._text_of.key_at(event.x, event.y) if hasattr(self._text_of, 'key_at') else None
        if key != self._item:
            self._item = key
            self._hide()
            if key:
                self._schedule()

    def _anchor(self) -> tuple:
        x, y = self._pointer
        return self._widget.winfo_rootx() + x, self._widget.winfo_rooty() + y, 20


class NetCanvas(ttk.Frame):
    def __init__(self, master, on_select=None, compact: bool = False, tip_text=None, on_menu=None,
                 edge_colour=None, badge=None, on_double=None):
        super().__init__(master)
        self._edge_colour = edge_colour
        self._badge = badge
        self._on_double = on_double
        self._on_select = on_select
        self._compact = compact
        self._tip_text = tip_text
        self._on_menu = on_menu
        self.canvas = tk.Canvas(self, highlightthickness=0, background=theme_background(self) or None)
        self.canvas.pack(fill=tk.BOTH, expand=True)
        self._view = None
        self._marked = set()
        self.selected = ''
        self.nearest = ''
        self._pending = None
        self._size = (0, 0)
        self.positions = {}
        self.zoom, self.pan = ZOOM_MIN, (0.0, 0.0)
        self._drag = None
        self._wh = (50, 50)
        self.canvas.bind('<Configure>', self._resized)
        self.canvas.bind('<ButtonPress-1>', self._press)
        self.canvas.bind('<B1-Motion>', self._drag_move)
        self.canvas.bind('<ButtonRelease-1>', self._release)
        for seq in ('<MouseWheel>', '<Button-4>', '<Button-5>'):
            self.canvas.bind(seq, self._wheel)
        self.canvas.bind('<Button-3>', self._menu)
        self.canvas.bind('<Double-Button-1>', self._double)
        # the zoom bar on the canvas (place: no height taken from the picture, no scroll)
        bar = self.zoom_bar = ttk.Frame(self)
        ttk.Button(bar, text='−', width=2, command=lambda: self.zoom_by(1 / ZOOM_STEP)).pack(side=tk.LEFT)
        self.zoom_label = ttk.Label(bar, text='100 %', width=6, anchor=tk.CENTER)
        self.zoom_label.pack(side=tk.LEFT)
        ttk.Button(bar, text='+', width=2, command=lambda: self.zoom_by(ZOOM_STEP)).pack(side=tk.LEFT)
        self.fit_btn = ttk.Button(bar, text='⤢', width=2, command=self.zoom_fit)
        self.fit_btn.pack(side=tk.LEFT)
        bar.place(relx=1.0, x=-2, y=2, anchor=tk.NE)
        self.tip = CanvasTip(self.canvas, _TipText(self)) if tip_text is not None else None

    # ---------------------------------------------------------------- public
    def show(self, view, marked=None, selected: str = None, nearest: str = ''):
        self._view = view
        self._marked = {tuple(sorted(p)) for p in (marked or ())}
        self.nearest = nearest or ''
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
        self._wh = (w, h)                 # zoom_by works in the same frame as the drawing
        pos = self.positions = self._zoomed(layout.ring_layout(view, w, h), w, h)
        fg = theme_foreground(self)
        for i, edge in enumerate(view.edges):
            if edge.a in pos and edge.b in pos:
                self._edge(edge, pos[edge.a], pos[edge.b], i)
        c.tag_raise('edge_marked')         # a found way over the other lines, under the stations
        for call, st in view.stations.items():
            self._station(call, st, pos[call], fg, view.rings.get(call))

    def _zoomed(self, pos: dict, w, h) -> dict:
        if self.zoom == ZOOM_MIN and self.pan == (0.0, 0.0):
            return pos
        cx, cy = w / 2, h / 2
        z, (px, py) = self.zoom, self.pan
        return {call: (cx + (x - cx) * z + px, cy + (y - cy) * z + py) for call, (x, y) in pos.items()}

    def _edge(self, edge, p1, p2, index=0):
        c = self.canvas
        st = styles.edge_style(edge.layer, edge.cert, edge.n)
        colour = self._colour(st.colour)
        if edge.cert == 'reported' and not colour.startswith('#'):
            colour = _lighter_tk(self, colour)
        if self._edge_colour is not None:
            colour = self._edge_colour(edge) or colour
        marked = tuple(sorted((edge.a, edge.b))) in self._marked
        tag = 'e:%d' % index
        kw = dict(fill=MARK_COLOUR if marked else colour, width=st.width + (2 if marked else 0),
                  tags=('edge', 'edge_marked', tag) if marked else ('edge', tag))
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
                          font='TkSmallCaptionFont', tags=('edge', tag))

    def _station(self, call, st, p, fg, ring):
        c = self.canvas
        shape, hollow = styles.station_shape(st.typ, st.unproven or 'passive' in st.flags)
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
        if call == self.nearest:          # A6: no way found - so far the search came
            c.create_oval(x - r - 7, y - r - 7, x + r + 7, y + r + 7, outline=MARK_COLOUR, width=2, dash=(4, 3),
                          tags=('station', 'nearest', 'st:' + call))
        badge = self._badge(call) if self._badge is not None else ''
        if badge == 'down':
            c.create_line(x - r - 2, y - r - 2, x + r + 2, y + r + 2, fill=DOWN_COLOUR, width=3,
                          tags=('station', 'badge_down', 'st:' + call))
            c.create_line(x - r - 2, y + r + 2, x + r + 2, y - r - 2, fill=DOWN_COLOUR, width=3,
                          tags=('station', 'badge_down', 'st:' + call))
        elif badge == 'held':                # a small lock at the top right
            bx, by = x + r + 2, y - r - 2
            c.create_arc(bx - 3, by - 8, bx + 3, by - 2, start=0, extent=180, style=tk.ARC, outline=fg, width=2,
                         tags=('station', 'badge_held', 'st:' + call))
            c.create_rectangle(bx - 4, by - 5, bx + 4, by + 1, fill=fg, outline=fg,
                               tags=('station', 'badge_held', 'st:' + call))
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

    def edge_at(self, x, y):
        """ the edge (model Edge) under x, y, None if there is none or a station lies over it """
        if self._view is None or self.call_at(x, y):
            return None
        for item in reversed(self.canvas.find_overlapping(x - 3, y - 3, x + 3, y + 3)):
            for t in self.canvas.gettags(item):
                if t.startswith('e:'):
                    try:
                        return self._view.edges[int(t[2:])]
                    except (ValueError, IndexError):
                        return None
        return None

    def _click(self, event):
        call = self.call_at(event.x, event.y)
        if not call:
            return
        self.selected = call
        self._redraw_soon()
        if self._on_select is not None:
            self._on_select(call)

    def _press(self, event):
        on_station = bool(self.call_at(event.x, event.y))
        self._drag = None if on_station or self.zoom == ZOOM_MIN else [event.x, event.y, self.pan, False]
        if on_station:
            self._click(event)

    def _drag_move(self, event):
        if self._drag is None:
            return
        x0, y0, (px, py), _moved = self._drag
        self._drag[3] = True
        self.pan = (px + event.x - x0, py + event.y - y0)
        self._redraw_soon()

    def _release(self, _event):
        self._drag = None

    def _wheel(self, event):
        up = getattr(event, 'num', 0) == 4 or getattr(event, 'delta', 0) > 0
        self.zoom_by(ZOOM_STEP if up else 1 / ZOOM_STEP, at=(event.x, event.y))
        return 'break'

    def zoom_by(self, factor: float, at=None):
        """ zoom by factor around the point at (canvas px; None = the middle): that point stays in place """
        old = self.zoom
        new = min(ZOOM_MAX, max(ZOOM_MIN, old * factor))
        if new == old:
            return
        w, h = self._wh
        mx, my = at if at is not None else (w / 2, h / 2)
        cx, cy = w / 2 + self.pan[0], h / 2 + self.pan[1]
        k = new / old
        self.pan = (0.0, 0.0) if new == ZOOM_MIN else (mx - (mx - cx) * k - w / 2, my - (my - cy) * k - h / 2)
        self.zoom = new
        self.zoom_label.configure(text=f'{round(new * 100)} %')
        self._redraw_soon()

    def zoom_fit(self):
        self.zoom, self.pan = ZOOM_MIN, (0.0, 0.0)
        self.zoom_label.configure(text='100 %')
        self._redraw_soon()

    def _double(self, event):
        call = self.call_at(event.x, event.y)
        if call and self._on_double is not None:
            self._on_double(call)

    def _menu(self, event):
        if self._on_menu is not None:
            self._on_menu(self.call_at(event.x, event.y), event)

    def destroy(self):
        if self._pending is not None:
            try:
                self.after_cancel(self._pending)
            except tk.TclError:
                pass
            self._pending = None
        super().destroy()


class _TipText:
    """ the tooltip text of a station or an edge under the mouse, over the frame's tip_text """

    def __init__(self, net_canvas):
        self._nc = net_canvas

    def key_at(self, x, y):
        call = self._nc.call_at(x, y)
        if call:
            return ('station', call)
        edge = self._nc.edge_at(x, y)
        return ('edge', edge) if edge is not None else None

    def __call__(self, key) -> str:
        try:
            return self._nc._tip_text(*key) or ''
        except Exception:       # noqa: BLE001 - a tip never takes the window down
            return ''


def _now() -> float:
    import time
    return time.time()


class LegendBox(ttk.Frame):
    """ A5 (R71): the legend as drawn samples over the picture (place, not packed: no height taken, no scroll) -
        the layers and certainties as real lines, the station shapes, the found way and the nearest node.
        Shown and hidden by the frame's 'Legend' button; a click on it hides it. text(key) gives the words. """
    LINES = [('layer', what, key) for what, key in styles.LEGEND if what in styles.LAYERS] + \
            [('cert', what, key) for what, key in styles.LEGEND if what not in styles.LAYERS]
    SHAPES = (('own', 'nm_leg_own'), ('node', 'nm_leg_node'), ('digi', 'nm_leg_digi'), ('bbs', 'nm_leg_bbsbox'),
              ('user', 'nm_leg_user'), ('hollow', 'nm_leg_hollow'), ('way', 'nm_leg_way'),
              ('nearest', 'nm_leg_nearest'))
    ROW = 18

    def __init__(self, master, text, on_hide=None):
        super().__init__(master, relief=tk.SOLID, borderwidth=1)
        self._on_hide = on_hide
        self.canvas = tk.Canvas(self, highlightthickness=0, background=theme_background(self) or None)
        self.canvas.pack()
        self.canvas.bind('<Button-1>', lambda _e: self.hide())
        self._text = text
        self.draw()

    def _colour(self, role):
        return (palette(self).get('up') or '#2e8b57') if role == 'theme_up' else role

    def draw(self):
        from tkinter import font as tkfont
        c, row, fg = self.canvas, self.ROW, theme_foreground(self) or '#000000'
        c.delete('all')
        f = tkfont.nametofont('TkSmallCaptionFont')
        words = {key: self._text(key) for _k, _w, key in self.LINES}
        words.update({key: self._text(key) for _w, key in self.SHAPES})
        col1 = 36 + max(f.measure(words[key]) for _k, _w, key in self.LINES)
        y = row // 2 + 2
        for kind, what, key in self.LINES:
            st = styles.edge_style(what, 'proven') if kind == 'layer' else styles.edge_style('ax25', what)
            colour = self._colour(st.colour)
            kw = dict(fill=colour, width=st.width + 1, dash=st.dash or None)
            if st.double:
                c.create_line(4, y - 2, 28, y - 2, **kw)
                c.create_line(4, y + 2, 28, y + 2, **kw)
            else:
                c.create_line(4, y, 28, y, **kw)
            c.create_text(34, y, text=words[key], anchor=tk.W, fill=fg, font=f)
            y += row
        x0, y = col1 + 10, row // 2 + 2
        for what, key in self.SHAPES:
            self._shape(what, x0 + 10, y, fg)
            c.create_text(x0 + 24, y, text=words[key], anchor=tk.W, fill=fg, font=f)
            y += row
        width = x0 + 28 + max(f.measure(words[key]) for _w, key in self.SHAPES)
        c.configure(width=width, height=row * max(len(self.LINES), len(self.SHAPES)) + 4)

    def _shape(self, what, x, y, fg):
        c, r = self.canvas, 6
        up = palette(self).get('up') or fg
        if what == 'way':
            c.create_line(x - 10, y, x + 10, y, fill=MARK_COLOUR, width=3)
        elif what == 'nearest':
            c.create_oval(x - r, y - r, x + r, y + r, fill=up, outline=fg)
            c.create_oval(x - r - 3, y - r - 3, x + r + 3, y + r + 3, outline=MARK_COLOUR, width=2, dash=(4, 3))
        elif what == 'node':
            c.create_rectangle(x - r, y - r, x + r, y + r, fill=up, outline=fg)
        elif what == 'digi':
            c.create_polygon(x, y - r, x + r, y, x, y + r, x - r, y, fill=up, outline=fg)
        elif what == 'bbs':
            pts = []
            for i in range(5):
                a = -math.pi / 2 + 2 * math.pi * i / 5
                pts += [x + r * math.cos(a), y + r * math.sin(a)]
            c.create_polygon(*pts, fill=up, outline=fg)
        elif what == 'own':
            c.create_oval(x - r + 2, y - r + 2, x + r - 2, y + r - 2, fill=up, outline=fg)
            c.create_oval(x - r - 1, y - r - 1, x + r + 1, y + r + 1, outline=fg)
        else:                           # user; hollow = a call that is only claimed
            c.create_oval(x - r, y - r, x + r, y + r, fill='' if what == 'hollow' else up, outline=fg)

    @property
    def shown(self) -> bool:
        return bool(self.winfo_manager())

    def show(self):
        self.place(relx=0.0, rely=1.0, x=4, y=-4, anchor=tk.SW)
        self.lift()

    def hide(self):
        self.place_forget()
        if self._on_hide is not None:
            self._on_hide()

    def toggle(self):
        self.hide() if self.shown else self.show()
