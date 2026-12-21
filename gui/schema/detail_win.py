"""PRIO 49 D0: window of a detail schema (sketch DEV-GUI/berichte/SKIZZE_PRIO49_DETAILSCHEMATA.md §2-3).

Opened from the overall system: right-click on a box -> 'Detail-Schema …' (ToplevelManager.open_schema_detail).
One window per kind (key schema_detail_<kind> in the ToplevelManager), refreshed every 2 s by the manager's
tasker while it is open. The picture comes from a Tk-free model (gui/schema/detail_*.py -> DetailView); this
window only draws it: boxes with lines of text, lines with a label, zoom (wheel, +/-) and move (drag) like the
routing net schema. Click on a box: its values in the detail panel; double-click: the window it belongs to.
"""
import time
import tkinter as tk
from tkinter import ttk

from cfg.logger_config import logger
from cfg.popt_config import POPT_CFG
from fnc.str_fnc import get_strTab
from gui.guiToplevelBase import PoPTToplevel
from gui.routing.common import LogText, palette, theme_background
from gui.schema import detail_circuits, detail_converse, detail_mcast
from gui.schema.sources import Background
from gui.schema.detail_view import ACTIVE, ERROR, OFF, OK, WARN, DetailView

INTERVAL_S = 2.0
ZOOM_MIN, ZOOM_MAX, ZOOM_STEP = 1.0, 6.0, 1.25
COLOR_OF = {ACTIVE: 'up', OK: 'static', WARN: 'wait', ERROR: 'down', OFF: 'off'}
MARK_OF = {ACTIVE: '●', OK: '■', WARN: '◐', ERROR: '✕', OFF: '○'}      # readable without colour


def open_goto(manager, goto: tuple) -> bool:
    """Double-click target of a box: ('routing', area, key, select) | ('converse',). True if opened."""
    if not goto or manager is None:
        return False
    if goto[0] == 'routing' and hasattr(manager, 'open_RoutingTab_win'):
        manager.open_RoutingTab_win(goto[1], goto[2], select=goto[3] if len(goto) > 3 else '')
        return True
    if goto[0] == 'converse' and hasattr(manager, 'open_converse_win'):
        manager.open_converse_win()
        return True
    return False


class SchemaDetailWin(PoPTToplevel):
    KIND = ''
    TITLE_KEY = ''

    def __init__(self, root_win, source=None):
        self._tr = lambda k: get_strTab(k, POPT_CFG.get_guiCFG_language())
        super().__init__(root_win, title=self._tr(self.TITLE_KEY), size=(1000, 620),
                         manager_attr=f'schema_detail_{self.KIND}')
        self.minsize(560, 360)
        self._source = source if source is not None else self.collect
        self._view = DetailView()
        self._sig = None
        self._next = 0.0
        self._zoom, self._pan, self._drag = ZOOM_MIN, (0.0, 0.0), None
        self._selected = ''
        self._build()
        self.after(50, self.tasker)

    # ---------------------------------------------------------------- to override
    def collect(self):
        """data for build(); Tk thread, so only lock-free reads (or a sources.Background)"""
        return None

    def build(self, data) -> DetailView:
        return DetailView()

    # ---------------------------------------------------------------- window
    def _build(self):
        bar = ttk.Frame(self)
        bar.pack(side=tk.TOP, fill=tk.X, padx=4, pady=(4, 0))
        ttk.Button(bar, text='−', width=3, command=lambda: self.zoom_by(1 / ZOOM_STEP)).pack(side=tk.LEFT)
        self._zoom_label = ttk.Label(bar, text='100 %', width=7, anchor=tk.CENTER)
        self._zoom_label.pack(side=tk.LEFT)
        ttk.Button(bar, text='+', width=3, command=lambda: self.zoom_by(ZOOM_STEP)).pack(side=tk.LEFT)
        ttk.Button(bar, text=self._tr('rt_zoom_fit'), command=self.zoom_fit).pack(side=tk.LEFT, padx=(6, 12))
        self._summary = ttk.Label(bar, text='')
        self._summary.pack(side=tk.LEFT)
        pane = ttk.PanedWindow(self, orient=tk.HORIZONTAL)
        pane.pack(fill=tk.BOTH, expand=True, padx=4, pady=4)
        self.canvas = tk.Canvas(pane, highlightthickness=0)
        if theme_background(self):
            self.canvas.configure(background=theme_background(self))
        detail = ttk.Frame(pane)
        self._detail = LogText(detail, height=20, width=26, wrap=tk.WORD)
        self._detail.pack(fill=tk.BOTH, expand=True)
        self._detail.set_text(self._tr('sy_d_select'))
        pane.add(self.canvas, weight=4)
        pane.add(detail, weight=1)
        self.after(100, lambda: self._narrow_detail(pane))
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

    def _narrow_detail(self, pane):
        """the picture gets the room: the detail panel starts about 280 px wide"""
        try:
            width = self.winfo_width()
            if width > 600:
                pane.sashpos(0, width - 290)
        except tk.TclError:         # closed already
            pass

    def tasker(self) -> bool:
        """ToplevelManager every 250 ms; reads and draws every INTERVAL_S."""
        now = time.monotonic()
        if now < self._next:
            return False
        self._next = now + INTERVAL_S
        try:
            view = self.build(self._source())
        except Exception as ex:
            logger.exception(f'Detail schema {self.KIND}: {ex}')
            return False
        if view.signature() == self._view.signature():
            return False
        self._view = view
        self.redraw(force=True)
        if self._selected:
            self._show(self._selected)
        return True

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
                continue
            (x1, y1), (x2, y2) = xy[e.a], xy[e.b]
            arrow = {'a': tk.FIRST, 'b': tk.LAST}.get(e.arrow, tk.NONE)
            c.create_line(x1, y1, x2, y2, fill=col[COLOR_OF.get(e.state, 'off')], width=e.width,
                          dash=(5, 3) if e.dash else None, arrow=arrow, arrowshape=(8, 10, 3))
            if e.label:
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
            self._selected = nid
            self._show(nid)
            self.redraw()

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
        open_goto(getattr(self._root_win, 'toplevel_manager', None), self._view.goto.get(nid))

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


class CircuitsDetailWin(SchemaDetailWin):
    """D1: routing circuits (published routing snapshot: lock-free, read in the Tk thread)."""
    KIND = 'circuits'
    TITLE_KEY = 'sy_d_cir_title'

    def collect(self):
        try:
            engine = self._root_win.get_PH_mainGUI().get_routing_engine()
        except Exception:           # no core / no routing (tests, start-up): the window shows "no data"
            return None
        if engine is None:
            return None
        engine.want_snapshot(*detail_circuits.PARTS)
        return engine.latest_snapshot()

    def build(self, data) -> DetailView:
        return detail_circuits.build(data, self._tr)


class ConverseDetailWin(SchemaDetailWin):
    """D3: converse host network. LocalConverse takes its locks: read in a thread of its own (sources.Background,
    like the CONVERSE box), the window shows the last finished value."""
    KIND = 'converse'
    TITLE_KEY = 'sy_d_conv_title'

    def __init__(self, root_win, source=None):
        self._bg = Background('detail-converse', self._read)
        super().__init__(root_win, source=source)

    def _read(self):
        conv = self._root_win.get_PH_mainGUI().get_loConverse()
        if conv is None:
            return None
        status, snap = conv.host_status(), conv.snapshot()
        return {'hostname': status.get('hostname', ''), 'partners': conv.link_rows(),
                'links': snap.get('links'), 'dests': snap.get('dests')}

    def collect(self):
        return self._bg.get()

    def build(self, data) -> DetailView:
        return detail_converse.build(data, self._tr)


class McastDetailWin(SchemaDetailWin):
    """D2: MCast server, channels and members (MULTICAST>GUI-4). Read in a thread of its own, never in the Tk
    thread (server lock); a failed read keeps the last picture, no log per tick."""
    KIND = 'mcast'
    TITLE_KEY = 'sy_d_mc_title'

    def __init__(self, root_win, source=None):
        self._bg = Background('detail-mcast', self._read)
        self._last = None
        self._last_at = ''
        super().__init__(root_win, source=source)

    def _read(self):
        return detail_mcast.read(self._root_win.get_PH_mainGUI().get_mcast_server())

    def collect(self):
        value = self._bg.get()
        if value is not None:
            self._last, self._last_at = value, time.strftime('%H:%M:%S')
            return value
        if self._last is None:
            return None
        return dict(self._last, stale=self._last_at)     # MULTICAST>GUI-5 a): last picture, with its time

    def build(self, data) -> DetailView:
        return detail_mcast.build(data, self._tr)


# box of the overall system -> detail window
DETAILS = {'router': CircuitsDetailWin, 'converse': ConverseDetailWin, 'mcast': McastDetailWin}
