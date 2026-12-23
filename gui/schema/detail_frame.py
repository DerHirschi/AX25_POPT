"""Drawing part of a detail schema (PRIO 49 D0) as a frame of its own (moved out of SchemaDetailWin for the
converse network plan, N140 / KOORDINATION>CONVERSE-44): the detail windows (gui/schema/detail_win.py) and the
page 'Network plan' of the converse window show the same picture with the same code.
Toolbar (- zoom + / fit, room for own controls in .bar), summary line, canvas, detail panel on the right.
Interaction as the routing net schema: wheel and +/- zoom, drag moves, click shows the values of a box,
double-click calls on_goto(goto tuple). The picture is a DetailView of gui/schema/detail_view.py.
label_min_width: below this canvas width the lines carry no labels (they would cover boxes; the detail panel
still has them). 0 (default, D1/D2): always; LABEL_MIN_WIDTH for the converse pictures (user N140).
"""
import tkinter as tk
from tkinter import ttk

from gui.routing.common import LogText, palette, theme_background
from gui.schema.detail_view import ACTIVE, ERROR, OFF, OK, WARN, DetailView

ZOOM_MIN, ZOOM_MAX, ZOOM_STEP = 1.0, 6.0, 1.25
LABEL_MIN_WIDTH = 900
COLOR_OF = {ACTIVE: 'up', OK: 'static', WARN: 'wait', ERROR: 'down', OFF: 'off'}
MARK_OF = {ACTIVE: '●', OK: '■', WARN: '◐', ERROR: '✕', OFF: '○'}      # readable without colour


class DetailSchemaFrame(ttk.Frame):

    def __init__(self, master, tr, on_goto=None, detail_width=280, label_min_width=0):
        super().__init__(master)
        self._label_min_width = label_min_width
        self._tr, self._on_goto, self._detail_width = tr, on_goto, detail_width
        self._view = DetailView()
        self._sig = None
        self._zoom, self._pan, self._drag = ZOOM_MIN, (0.0, 0.0), None
        self._selected = ''
        self._build()

    def _build(self):
        self.bar = bar = ttk.Frame(self)
        bar.pack(side=tk.TOP, fill=tk.X, pady=(0, 2))
        ttk.Button(bar, text='−', width=3, command=lambda: self.zoom_by(1 / ZOOM_STEP)).pack(side=tk.LEFT)
        self._zoom_label = ttk.Label(bar, text='100 %', width=7, anchor=tk.CENTER)
        self._zoom_label.pack(side=tk.LEFT)
        ttk.Button(bar, text='+', width=3, command=lambda: self.zoom_by(ZOOM_STEP)).pack(side=tk.LEFT)
        ttk.Button(bar, text=self._tr('rt_zoom_fit'), command=self.zoom_fit).pack(side=tk.LEFT, padx=(6, 12))
        self._summary = ttk.Label(self, text='', anchor='w')
        self._summary.pack(side=tk.TOP, fill=tk.X)
        pane = ttk.PanedWindow(self, orient=tk.HORIZONTAL)
        pane.pack(fill=tk.BOTH, expand=True)
        self.canvas = tk.Canvas(pane, highlightthickness=0)
        if theme_background(self):
            self.canvas.configure(background=theme_background(self))
        detail = ttk.Frame(pane)
        self._detail = LogText(detail, height=10, width=24, wrap=tk.WORD)
        self._detail.pack(fill=tk.BOTH, expand=True)
        self._detail.set_text(self._tr('sy_d_select'))
        pane.add(self.canvas, weight=4)
        pane.add(detail, weight=1)
        self._pane = pane
        self.after(100, self._narrow_detail)
        self._colors = palette(self)
        c = self.canvas
        c.bind('<Configure>', lambda _e: self.redraw(force=True))
        c.bind('<MouseWheel>', self._wheel)
        c.bind('<Button-4>', self._wheel)
        c.bind('<Button-5>', self._wheel)
        c.bind('<ButtonPress-1>', self._drag_start, add='+')
        c.bind('<B1-Motion>', self._drag_move)
        c.tag_bind('node', '<Button-1>', self._click)
        c.tag_bind('node', '<Double-Button-1>', self._double_click)

    def _narrow_detail(self):
        try:
            width = self._pane.winfo_width()
            if width > 500:
                self._pane.sashpos(0, width - self._detail_width)
        except tk.TclError:         # closed already
            pass

    # ---------------------------------------------------------------- data
    def set_view(self, view: DetailView) -> bool:
        if view.signature() == self._view.signature():
            return False
        self._view = view
        self.redraw(force=True)
        if self._selected:
            self._show(self._selected)
        return True

    def select(self, nid: str):
        self._selected = nid
        self._show(nid)
        self.redraw()

    # ---------------------------------------------------------------- drawing
    def _xy(self, node, width, height):
        cx, cy = width / 2 + self._pan[0], height / 2 + self._pan[1]
        return cx + (node.x - 0.5) * (width - 160) * self._zoom, cy + (node.y - 0.5) * (height - 60) * self._zoom

    def redraw(self, force: bool = False):
        c, view, col = self.canvas, self._view, self._colors
        width, height = c.winfo_width(), c.winfo_height()
        sig = (width, height, self._zoom, self._pan, self._selected, view.signature())
        if sig == self._sig and not force:
            return
        self._sig = sig
        c.delete('all')
        self._summary.configure(text=view.summary)
        if width < 50 or height < 50:
            return
        fg = col['own']
        if view.empty:
            c.create_text(width / 2, height / 2, text=view.empty, fill=col['off'], font='TkDefaultFont')
            return
        xy = {nid: self._xy(n, width, height) for nid, n in view.nodes.items()}
        for e in view.edges:
            if e.a not in xy or e.b not in xy:
                continue                    # never a line without its two boxes
            (x1, y1), (x2, y2) = xy[e.a], xy[e.b]
            arrow = {'a': tk.FIRST, 'b': tk.LAST}.get(e.arrow, tk.NONE)
            c.create_line(x1, y1, x2, y2, fill=col[COLOR_OF.get(e.state, 'off')], width=e.width,
                          dash=(5, 3) if e.dash else None, arrow=arrow, arrowshape=(8, 10, 3))
            if e.label and width >= self._label_min_width:
                item = c.create_text((x1 + x2) / 2, (y1 + y2) / 2 - 7, text=e.label, fill=col[COLOR_OF.get(
                    e.state, 'off')], font='TkSmallCaptionFont')
                box = c.bbox(item)
                if box:
                    c.tag_lower(c.create_rectangle(box[0] - 2, box[1], box[2] + 2, box[3],
                                                   fill=c.cget('background'), outline=''), item)
        for nid, node in view.nodes.items():
            x, y = xy[nid]
            color = col[COLOR_OF.get(node.state, 'off')]
            text = '\n'.join([f"{MARK_OF.get(node.state, '')} {node.lines[0]}" if node.lines else ''] +
                             node.lines[1:])
            item = c.create_text(x, y, text=text, fill=color if node.kind != 'own' else fg,
                                 font='TkSmallCaptionFont', justify=tk.CENTER, tags=('node', f'n:{nid}'))
            box = c.bbox(item)
            if box:
                rect = c.create_rectangle(box[0] - 6, box[1] - 3, box[2] + 6, box[3] + 3,
                                          fill=c.cget('background'), outline=fg if nid == self._selected else color,
                                          width=3 if nid == self._selected or node.kind == 'own' else 1,
                                          tags=('node', f'n:{nid}'))
                c.tag_lower(rect, item)

    # ---------------------------------------------------------------- interaction
    def _node_at(self) -> str:
        for tag in self.canvas.gettags('current'):
            if tag.startswith('n:'):
                return tag[2:]
        return ''

    def _click(self, _event=None):
        nid = self._node_at()
        if nid:
            self.select(nid)

    def _show(self, nid: str):
        node = self._view.nodes.get(nid)
        if node is None:
            self._selected = ''
            self._detail.set_text(self._tr('sy_d_select'))
            return
        self._detail.set_text('\n'.join([' '.join(node.lines)] + ([self._view.details[nid]]
                                                                     if nid in self._view.details else [])))

    def _double_click(self, _event=None):
        nid = self._node_at()
        if self._on_goto is not None and nid in self._view.goto:
            self._on_goto(self._view.goto[nid])

    def zoom_by(self, factor: float):
        self._zoom = min(ZOOM_MAX, max(ZOOM_MIN, self._zoom * factor))
        self._zoom_label.configure(text=f'{self._zoom * 100:.0f} %')
        self.redraw()

    def zoom_fit(self):
        self._zoom, self._pan = ZOOM_MIN, (0.0, 0.0)
        self._zoom_label.configure(text='100 %')
        self.redraw()

    def _wheel(self, event):
        up = getattr(event, 'num', 0) == 4 or getattr(event, 'delta', 0) > 0
        self.zoom_by(ZOOM_STEP if up else 1 / ZOOM_STEP)

    def _drag_start(self, event):
        self._drag = (event.x, event.y, self._pan)

    def _drag_move(self, event):
        if self._drag is None:
            return
        x, y, pan = self._drag
        self._pan = (pan[0] + event.x - x, pan[1] + event.y - y)
        self.redraw()
