"""Drawing layer of the system schema (DEV-GUI SY2): one tk.Canvas, model in gui/schema/model.py.

Boxes at their grid slots, right-angled lines with direction arrows, a security circle on the outer lines
(○ empty / ◐ half / ● full, '?' without data, '!' alert, '…' busy), the chosen path drawn wider underneath.
The canvas is rebuilt only when the view signature, the size, the style or the selection change; otherwise
only the text items get new numbers (no flicker, little load).
"""
import time
import tkinter as tk
import tkinter.font as tkfont
from typing import Callable, Dict, List, Optional

from gui.gui_classes.guiCL_row_menu import mouse_buttons
from gui.gui_classes.guiCL_tooltip import Tooltip
from gui.routing.common import palette, theme_background, theme_foreground, is_dark
from gui.schema import model as m

# control-room style (user N23/5: default, switchable to "follow the theme")
DARK = {'bg': '#101418', 'fg': '#d8dee4', 'dim': '#6b7785', m.OK: '#3ddc84', m.ACTIVE: '#4fc3f7',
        m.WARN: '#ffb300', m.FAULT: '#ff5252', m.OFF: '#6b7785', m.NODATA: '#6b7785', 'sel': '#e040fb'}
THEME_STATE = {m.OK: 'up', m.ACTIVE: 'static', m.WARN: 'wait', m.FAULT: 'down', m.OFF: 'off', m.NODATA: 'off',
               'sel': 'own', 'dim': 'off'}
# grid: model columns 0 radio ports, 1-3 stages, 4 IP side; narrow lanes between the port columns and the
# stages carry the outer lines, so they never cross a stage box
COL_WEIGHTS = (1.0, 0.3, 1.0, 1.0, 1.0, 0.3, 1.0)
COL_INDEX = {0: 0, 1: 2, 2: 3, 3: 4, 4: 6}
HEADER_H, LEGEND_H = 34, 30
MIN_W, MIN_H = 900, 520     # requested size of the canvas
COMPACT_W, COMPACT_H = 640, 400     # below: compact boxes (title and state only)
TEXT_Y = 21                          # first text line below the box title
BOX_SCALE = 0.90                     # GUI-49: boxes ~10 % narrower than their column, wider gaps for the lines
# R50 (user): these stages are as high as their text and sit at the top of their row - the router above the
# host left a 12 px stub of the HOST-ROUTER line, now the line is long and easy to see
TOP_STAGES = ('router',)
# PRIO 133 b (user): the remote GUI box is a flat strip in a band of its own under the header, over the SECURITY
# and IP columns - the lines of row 0 (IP ports -> DIGI) run below it, so no line crosses it; the rows lose only
# the band's height (one text line), no box goes away
STRIP_IDS = ('rgui',)
STRIP_PAD = 8                        # px of the strip above/below its text line
STRIP_GAP = 6                        # px between the strip and row 0
TABLE_TOGGLE = 'tbl_toggle'          # canvas tag of the header switch for the connection table


def smaller_size(size: int) -> int:
    """One step smaller font: points (> 0) minus 1, pixels (< 0) one pixel less; never below 7 pt / 9 px."""
    if size > 0:
        return max(7, size - 1)
    if size < 0:
        return min(-9, size + 1)
    return 8


def clip_lines(lines, max_chars: int) -> str:
    """Box text: every line cut to the box width with '…' (a number never runs over the frame)."""
    max_chars = max(4, max_chars)
    return '\n'.join(ln if len(ln) <= max_chars else ln[:max_chars - 1] + '…' for ln in lines)


def colors(widget, style: str) -> dict:
    if style == 'dark':
        return dict(DARK)
    pal = palette(widget)
    out = {key: pal[name] for key, name in THEME_STATE.items()}
    out['bg'] = theme_background(widget) or ('#202020' if is_dark(widget) else '#f0f0f0')
    out['fg'] = theme_foreground(widget)
    return out


def demo_colors(c: dict) -> dict:
    """Demo mode (GUI-45): no state colours at all - simulated values must never look like a real alarm."""
    out = dict(c)
    for key in (m.OK, m.ACTIVE, m.WARN, m.FAULT, m.OFF, m.NODATA):
        out[key] = c['dim']
    out['sel'] = c['fg']
    return out


# 'none:' (R48): the 'no ports' box is in a port column too; as an inner line it ran through the digi column
OUTER_PREFIX = ('port:', 'web', 'mail', 'mcast', 'aprsis', 'more:', 'none:', 'mqtt', 'ip_srv', 'ftp', 'prp', 'fs')   # PRIO 133
LANE_FIRST, LANE_MAX, LANE_MIN = 26.0, 12.0, 10.0   # px: first lane beside a box, lane spacing max/min (GUI-62)
SEC_GAP = 16.0                                      # px more between the AX.25 lanes and the security lanes
INNER_STEP = 6.0                                    # px between lines that share a middle between columns


def lane_weights(view: m.SchemaView, width: float) -> list:
    """Column weights with room for the lanes (GUI-62): the gaps beside the port columns grow until every
    line leaving that column has LANE_MAX px (plus SEC_GAP before the security lines); the other columns
    get a little narrower for it."""
    weights = list(COL_WEIGHTS)
    col_of = {n.id: n.slot[0] for n in view.nodes.values()}
    for col, gap_i in ((0, 1), (4, 5)):
        lines = [e for e in view.edges if col_of.get(e.a) == col and e.a.startswith(OUTER_PREFIX)]
        if not lines:
            continue
        secured = any(e.b == 'security' for e in lines) and any(e.b != 'security' for e in lines)
        need = LANE_FIRST + LANE_MAX * len(lines) + (SEC_GAP if secured else 0.0) + 12.0
        for _ in range(3):              # the unit changes with the weights: a few rounds are enough
            unit = width / sum(weights)
            box_w = min(190.0, (unit - 10) * BOX_SCALE)
            room = weights[gap_i] * unit + (unit - box_w)        # gap column + the margins of both boxes
            if room >= need:
                break
            weights[gap_i] += (need - room) / unit
    return weights


def box_sides(a, b):
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    if ax + aw < bx:
        return 'r', 'l'
    if bx + bw < ax:
        return 'l', 'r'
    return ('b', 't') if ay < by else ('t', 'b')


def box_anchor(box, side: str, k: int = 0, n: int = 1):
    x, y, w, h = box
    frac = (k + 1) / (n + 1)
    if side == 'l':
        return x, y + h * frac
    if side == 'r':
        return x + w, y + h * frac
    if side == 't':
        return x + w * frac, y
    return x + w * frac, y + h


def _below_security(e, boxes, side: str) -> bool:
    """Security line of a radio-side port below the security box (TNC-EMU server, GUI-48): it runs through
    the gap above the port's own row and enters the security box from below."""
    if e.b != 'security' or side != 'r' or not e.a.startswith('port:') or 'security' not in boxes:
        return False
    sx, sy, sw, sh = boxes['security']
    return boxes[e.a][1] > sy + sh


def _up_to_security(boxes: Dict[str, tuple], xs: float, gap_y: float, n: int, count: int = 1,
                    taken: Optional[List[float]] = None) -> tuple:
    """The rest of a detour line from the gap at gap_y up into the security box from below (GUI-48). A box
    between them (R48: the converse box right under security) is passed on its left: up in the gap beside the
    security column, then right in the gap under the security box - no line runs through a box it does not
    end at."""
    sx, sy, sw, sh = boxes['security']
    bottom = sy + sh
    between = [b for nid, b in boxes.items() if nid != 'security' and b[0] < xs < b[0] + b[2]
               and bottom < b[1] < gap_y]
    if not between:
        return xs, gap_y, xs, bottom
    # n of count detours: steps that always fit into the row gap; close to the security column, away from the
    # inner lines in the middle of the column gap
    top = min(b[1] for b in between)
    room = top - 8 - bottom             # above the height where other detours leave a row gap (row top - 6)
    under = bottom + (room if room > 2 else top - bottom) * (n + 1) / (count + 1)
    left = max([b[0] + b[2] for b in boxes.values() if b[0] + b[2] < sx] or [sx - 30])
    xg = sx - 2
    while any(abs(xg - x) < 1.5 for x in taken or ()) and xg - 2 > left + 1:
        xg -= 2                         # never into the column on the left: rather share a piece of line
    return xg, gap_y, xg, under, xs, under, xs, bottom


END_SHIFT = 7.0       # px: an outer line's end moved off the height of another line's stub (PRIO 31)


def _free_outer_ends(items: list, boxes: Dict[str, tuple]):
    """A port box and a stage box in the same row have the same height: an outer line that ends at the stage
    on exactly the height where another line leaves a port would share that piece (e.g. port 0 with digi,
    RX-Echo and host: 2/4 = 1/2 of the digi). Such an end moves up/down by END_SHIFT inside its box; ends
    that are free stay where they are (no change to the other layouts)."""
    stubs = [it['p1'][1] for it in items if it['outer']]
    # PRIO 133 b: the ends of inner lines on the same box side too (a shifted end met the host-bbs stub)
    inner = [p for it in items if not it['outer'] for p in (it['p1'], it['p2'])]
    used: list = []
    for it in sorted((it for it in items if it['outer'] and not it['detour']), key=lambda it: it['p2'][1]):
        x2, y2 = it['p2']
        _bx, by, _bw, bh = boxes[it['e'].b]
        here = [py for px, py in inner if abs(px - x2) < 1.0]
        for shift in (0.0, END_SHIFT, -END_SHIFT, 2 * END_SHIFT, -2 * END_SHIFT):
            y = y2 + shift
            if not by + 3 <= y <= by + bh - 3:
                continue
            if all(abs(y - other) > 2.0 for other in stubs + used + here):
                it['p2'] = (x2, y)
                break
        used.append(it['p2'][1])


def edge_routes(view: m.SchemaView, boxes: Dict[str, tuple]) -> list:
    """Polyline of every edge (Tk-free): [(edge, pts, mid, side, k)] - k is the index of the line among the
    lines on that side of its first box (labels). GUI-61: no two lines share a segment. Lines that leave a
    column of boxes on one side get a lane each (not one per box), security lines in the outer lanes, so
    they stay apart from the direct AX.25 lines; lines between two columns and lines over/under boxes get
    their own offset where they would share a middle."""
    ends: Dict[tuple, list] = {}
    geo = []
    for e in view.edges:
        if e.a not in boxes or e.b not in boxes:
            continue
        sa, sb = box_sides(boxes[e.a], boxes[e.b])
        ends.setdefault((e.a, sa), []).append(e)
        ends.setdefault((e.b, sb), []).append(e)
        geo.append((e, sa, sb))
    for (nid, side), lst in ends.items():
        if side in 'lr':
            lst.sort(key=lambda ed, n=nid: boxes[ed.b if ed.a == n else ed.a][1])
        else:
            lst.sort(key=lambda ed, n=nid: boxes[ed.b if ed.a == n else ed.a][0])
    items = []
    for e, sa, sb in geo:
        la, lb = ends[(e.a, sa)], ends[(e.b, sb)]
        k = la.index(e)
        p1 = box_anchor(boxes[e.a], sa, k, len(la))
        p2 = box_anchor(boxes[e.b], sb, lb.index(e), len(lb))
        if e.a in STRIP_IDS and sa == 'b':      # PRIO 133 b: straight down from the strip into its box
            p1 = (p2[0], p1[1])
        items.append({'e': e, 'side': sa, 'k': k, 'p1': p1, 'p2': p2,
                      'outer': e.a.startswith(OUTER_PREFIX) and sa in 'lr',
                      'detour': _below_security(e, boxes, sa)})
    _free_outer_ends(items, boxes)
    # lanes of the outer lines: one per line and column side
    groups: Dict[tuple, list] = {}
    for it in items:
        if it['outer']:
            groups.setdefault((round(it['p1'][0]), it['side']), []).append(it)
    lefts = sorted(b[0] for b in boxes.values())
    rights = sorted(b[0] + b[2] for b in boxes.values())
    for (x1, side), lst in groups.items():
        lst.sort(key=lambda it: (it['e'].b == 'security', it['detour'], it['p1'][1], it['p2'][1]))
        if side == 'r':
            room = min([x - x1 for x in lefts if x > x1 + 1] or [80.0])
        else:
            room = min([x1 - x for x in rights if x < x1 - 1] or [80.0])
        mixed = any(it['e'].b == 'security' for it in lst) and any(it['e'].b != 'security' for it in lst)
        gap = SEC_GAP if mixed else 0.0
        step = max(LANE_MIN, min(LANE_MAX, (room - LANE_FIRST - gap - 8) / max(1, len(lst))))
        sign = 1 if side == 'r' else -1
        for n, it in enumerate(lst):        # security lines: a group of their own, clearly apart (GUI-62)
            extra = gap if it['e'].b == 'security' else 0.0
            it['lane_x'] = x1 + sign * (LANE_FIRST + step * n + extra)
    detours = sorted((it for it in items if it['detour']), key=lambda it: it['p1'][1])
    for n, it in enumerate(detours):
        it['detour_n'] = n
    # inner lines between two columns: lines with the same middle get an offset each
    mids: Dict[int, list] = {}
    for it in items:
        if not it['outer'] and it['side'] in 'lr':
            mids.setdefault(round((it['p1'][0] + it['p2'][0]) / 2), []).append(it)
        elif not it['outer']:
            mids.setdefault(10 ** 6 + round((it['p1'][1] + it['p2'][1]) / 2), []).append(it)
    for lst in mids.values():
        lst.sort(key=lambda it: (it['p1'][1], it['p1'][0]))
        for n, it in enumerate(lst):
            it['shift'] = (n - (len(lst) - 1) / 2) * INNER_STEP
    # R48: the detours last - their way up beside the security column takes an x no other line uses there
    taken: List[float] = []
    for it in sorted(items, key=lambda it: it['detour']):
        e, side = it['e'], it['side']
        (x1, y1), (x2, y2) = it['p1'], it['p2']
        if it['detour']:
            sx, sy, sw, sh = boxes['security']
            xm = it['lane_x']
            gap_y = boxes[e.a][1] - 6
            xs = sx + sw / 2 + 8 * it['detour_n']
            pts = (x1, y1, xm, y1, xm, gap_y) + _up_to_security(boxes, xs, gap_y, it['detour_n'], len(detours),
                                                                 taken)
            mid = (x1 + 14, y1)
        elif it['outer']:
            # own lane beside the column, the security circle on the stub before it
            xm = it['lane_x']
            pts = (x1, y1, xm, y1, xm, y2, x2, y2)
            mid = (x1 + (14 if side == 'r' else -14), y1)
        elif side in 'lr':
            xm = (x1 + x2) / 2 + it['shift']
            lo, hi = sorted((x1, x2))
            if hi - lo > 4:             # R48: a narrow gap never pushes the line into a box of either column
                xm = min(max(xm, lo + 2), hi - 2)
            pts = (x1, y1, xm, y1, xm, y2, x2, y2)
            mid = (xm, (y1 + y2) / 2)
        else:
            ym = (y1 + y2) / 2 + it['shift']
            pts = (x1, y1, x1, ym, x2, ym, x2, y2)
            mid = ((x1 + x2) / 2, ym)
        taken += [a[0] for a, b in segments(pts) if abs(a[0] - b[0]) < 0.5]
        it['route'] = (e, pts, mid, side, it['k'])
    return [it['route'] for it in items]


LIFT_GAP = 10           # px between a lifted box and the lowest foreign line above it
LIFT_MAX = 0.6          # at most this part of a row height up: 'a bit up', the box stays at its row


def _foreign_segments(view: m.SchemaView, boxes: Dict[str, tuple], nid: str) -> list:
    out = []
    for e, pts, _mid, _side, _k in edge_routes(view, boxes):
        if nid not in (e.a, e.b):
            out += segments(pts)
    return out


def _hits(box, segs) -> bool:
    bx, by, bw, bh = box
    return any(max(x1, x2) > bx - 1 and min(x1, x2) < bx + bw + 1 and max(y1, y2) > by - 1 and min(y1, y2) < by + bh + 1
               for (x1, y1), (x2, y2) in segs)


def lift_box(view: m.SchemaView, boxes: Dict[str, tuple], nid: str, row_h: float = 0.0) -> tuple:
    """ R50 (user): the box moves up into the free room above its row - the column of the router has no box
        in the digi row, only the lines DIGI <-> right ports run there - but stays LIFT_GAP below the lowest of
        the lines over it; it never moves onto a line. -> the new (x, y, w, h), else the old one. """
    bx, by, bw, bh = boxes[nid]
    segs = _foreign_segments(view, boxes, nid)
    above = [max(y1, y2) for (x1, y1), (x2, y2) in segs
             if max(x1, x2) > bx - 1 and min(x1, x2) < bx + bw + 1 and min(y1, y2) < by]
    others = [b for k, b in boxes.items() if k != nid and b[0] < bx + bw and b[0] + b[2] > bx and b[1] < by]
    top = max([HEADER_H + 4.0, by - LIFT_MAX * row_h] + [y + LIFT_GAP for y in above]
              + [b[1] + b[3] + LIFT_GAP for b in others])
    if top >= by:
        return boxes[nid]
    moved = (bx, top, bw, bh)
    lifted = dict(boxes, **{nid: moved})
    if _hits(moved, _foreign_segments(view, lifted, nid)):
        return boxes[nid]
    return moved


def segments(pts) -> list:
    """Axis-parallel pieces of a polyline: [((x1, y1), (x2, y2))]."""
    return [((pts[i], pts[i + 1]), (pts[i + 2], pts[i + 3])) for i in range(0, len(pts) - 2, 2)]


def overlaps(routes, tol: float = 0.5) -> list:
    """Pairs of different edges sharing a piece of a line (collinear and overlapping by more than 1 px)."""
    found = []
    segs = [(e, seg) for e, pts, _mid, _side, _k in routes for seg in segments(pts)]
    for i, (e1, ((ax1, ay1), (ax2, ay2))) in enumerate(segs):
        for e2, ((bx1, by1), (bx2, by2)) in segs[i + 1:]:
            if e1 is e2:
                continue
            if abs(ax1 - ax2) < tol and abs(bx1 - bx2) < tol and abs(ax1 - bx1) < tol:        # vertical
                lo, hi = max(min(ay1, ay2), min(by1, by2)), min(max(ay1, ay2), max(by1, by2))
            elif abs(ay1 - ay2) < tol and abs(by1 - by2) < tol and abs(ay1 - by1) < tol:      # horizontal
                lo, hi = max(min(ax1, ax2), min(bx1, bx2)), min(max(ax1, ax2), max(bx1, bx2))
            else:
                continue
            if hi - lo > 1:
                found.append((f'{e1.a}-{e1.b}', f'{e2.a}-{e2.b}'))
    return found


class BoxTip(Tooltip):
    """ R48: the whole text of a box whose lines the drawing had to cut ('…' or lines left out); text_of(node id)
        gives it, '' = no tip. Moving to another box shows its text. """

    def __init__(self, canvas, text_of, **kw):
        self._text_of = text_of
        self._node = ''
        self._pointer = (0, 0)
        super().__init__(canvas, self._node_text, focus=False, **kw)
        canvas.bind('<Motion>', self._motion, add='+')

    def _node_text(self) -> str:
        return self._text_of(self._node) if self._node else ''

    def _motion(self, event):
        node = ''
        try:
            for tag in self._widget.gettags('current'):
                if tag.startswith('n:'):
                    node = tag[2:]
        except tk.TclError:
            node = ''
        self._pointer = (event.x, event.y)
        if node != self._node:
            self._node = node
            self._hide()
            if node:
                self._schedule()

    def _anchor(self) -> tuple:
        x, y = self._pointer
        return self._widget.winfo_rootx() + x, self._widget.winfo_rooty() + y, 20


class SchemaCanvas(tk.Canvas):
    def __init__(self, master, tr: Callable[[str], str], style: str = 'dark',
                 on_pick: Optional[Callable[[str, str], None]] = None, demo: bool = False,
                 on_open: Optional[Callable[[str], None]] = None,
                 on_menu: Optional[Callable[[str, int, int], None]] = None,
                 on_toggle: Optional[Callable[[], None]] = None):
        super().__init__(master, highlightthickness=0, width=MIN_W, height=MIN_H)
        self._demo = demo
        self._tr = tr
        self._style = style
        self._on_pick = on_pick
        self._on_open = on_open         # double-click on a box: node id (PRIO 10: router -> routing window)
        self._on_menu = on_menu         # right-click on a box: node id, x_root, y_root (PRIO 49: detail schema)
        self._on_toggle = on_toggle     # R50: header switch, connection table off/on (None: no switch)
        self.table_shown = True
        self._view: Optional[m.SchemaView] = None
        self._path: List[str] = []
        self._sig = None
        self._texts: Dict[str, int] = {}        # node id -> text item of its lines
        self._chars: Dict[str, int] = {}        # node id -> characters that fit in one line of its box
        self._rows: Dict[str, int] = {}         # node id -> text lines that fit in its box
        self._labels: Dict[tuple, list] = {}
        self._widths: Dict[str, float] = {}     # node id -> pixels for one text line
        self._cut: Dict[str, bool] = {}         # node id -> its text did not fit (R48: tooltip with all of it)
        self._line_h = 15
        self._header_item = None
        self._boxes: Dict[str, tuple] = {}      # node id -> (x, y, w, h)
        self._compact_now = False               # compact drawing: no protocol labels (SY7, side tab)
        base = tkfont.nametofont('TkFixedFont')
        small = smaller_size(int(base.actual('size')))       # GUI-49: one step smaller, more room for lines
        self._f_text = base.copy()
        self._f_text.configure(size=small)
        self._f_title = base.copy()
        self._f_title.configure(size=small, weight='bold')
        self._f_mark = base.copy()
        self._f_mark.configure(size=30, weight='bold')
        self.bind('<Configure>', lambda _e: self.redraw(force=True))
        self.tag_bind('pick', '<Button-1>', self._click)
        self.tag_bind('pick', '<Double-Button-1>', self._double_click)
        for seq in mouse_buttons(self):            # PRIO 67: macOS Button-2 / Ctrl+click as well
            self.tag_bind('pick', seq, self._right_click)
        self._box_tip = BoxTip(self, self.full_text)
        self.tag_bind(TABLE_TOGGLE, '<Button-1>', lambda _e: self._on_toggle and self._on_toggle())

    def full_text(self, node_id: str) -> str:
        """ R48: all lines of a box whose drawing had to cut them, else '' (no tooltip) """
        if node_id == TABLE_TOGGLE:
            return self._tr('sy_tip_table')
        node = self._view.nodes.get(node_id) if self._view is not None else None
        if node is None or not self._cut.get(node_id):
            return ''
        return '\n'.join([node.title] + list(node.lines))

    # ---------------------------------------------------------------- public
    def set_style(self, style: str):
        self._style = style
        self.redraw(force=True)

    def set_table_shown(self, shown: bool):
        """ R50: only the glyph of the header switch changes; the new width redraws by <Configure> """
        self.table_shown = bool(shown)
        self.redraw(force=True)

    def show(self, view: m.SchemaView, path: Optional[List[str]] = None):
        self._view = view
        self._path = list(path or [])
        self.redraw()

    def redraw(self, force: bool = False):
        view = self._view
        if view is None:
            return
        width, height = self.winfo_width(), self.winfo_height()
        sig = (view.signature(), width, height, self._style, tuple(self._path))
        if sig == self._sig and not force:
            self._update_texts(view)
            return
        self._sig = None                # set only after a complete drawing: an error is retried, not frozen
        self._draw(view, width, height)
        self._sig = sig

    # ---------------------------------------------------------------- layout
    def _layout(self, view: m.SchemaView, width: int, height: int, line_h: int = 15) -> Dict[str, tuple]:
        rows = max([5] + [n.slot[1] + 1 for n in view.nodes.values() if n.id not in STRIP_IDS])
        weights = lane_weights(view, width)
        unit = width / sum(weights)
        starts = [sum(weights[:i]) * unit for i in range(len(weights))]
        strip_h = line_h + STRIP_PAD
        band = strip_h + STRIP_GAP if any(nid in view.nodes for nid in STRIP_IDS) else 0
        top = HEADER_H + band
        row_h = (height - top - LEGEND_H) / rows
        compact = width < COMPACT_W or height < COMPACT_H
        box_w = min(190.0, (unit - 10) * BOX_SCALE)
        most = max([1] + [len(n.lines) for n in view.nodes.values()])
        box_h = min(row_h - 12, 40.0 if compact else TEXT_Y + most * line_h + 6)   # room for every line
        boxes = {}
        for node in view.nodes.values():
            col, row = node.slot
            x = starts[COL_INDEX[col]] + (unit - box_w) / 2
            if node.id in STRIP_IDS:        # from its column to the right end of the IP column
                right = starts[COL_INDEX[4]] + (unit + box_w) / 2
                boxes[node.id] = (x, HEADER_H, right - x, strip_h)
                continue
            y = top + row * row_h + (row_h - box_h) / 2
            h = box_h
            if node.id in TOP_STAGES and not compact:
                h = min(box_h, TEXT_Y + max(1, len(node.lines)) * line_h + 6)
                y = top + row * row_h + (row_h - box_h) / 2     # top edge as its row neighbours
            boxes[node.id] = (x, y, box_w, h)
        if not compact:
            for nid in TOP_STAGES:
                if nid in boxes:
                    boxes[nid] = lift_box(view, boxes, nid, row_h)
        return boxes

    # ---------------------------------------------------------------- draw
    def _draw(self, view: m.SchemaView, width: int, height: int):
        self.delete('all')
        self._texts.clear()
        self._chars.clear()
        self._rows.clear()
        self._widths.clear()
        self._cut.clear()
        self._labels = {}               # (port id, side) -> protocols already written beside it
        c = colors(self, self._style)
        if self._demo:
            c = demo_colors(c)
        self.configure(background=c['bg'])
        if width < 100 or height < 100:
            return
        self._line_h = max(1, int(self._f_text.metrics('linespace')))
        boxes = self._boxes = self._layout(view, width, height, self._line_h)
        compact = self._compact_now = width < COMPACT_W or height < COMPACT_H
        on_path = set(zip(self._path, self._path[1:])) | set(zip(self._path[1:], self._path))
        for e, pts, mid, side, k in edge_routes(view, boxes):
            self._draw_edge(e, pts, mid, side, c, (e.a, e.b) in on_path, k)
        for node in view.nodes.values():
            self._draw_node(node, boxes[node.id], c, node.id in self._path, compact)
        self._draw_header(view, width, c)
        self._draw_legend(height, c)
        if self._demo:          # across the whole schema, on top of the boxes
            self.create_text(width / 2, height / 2, text=self._tr('sy_demo_mark'), angle=18, fill=c['dim'],
                             font=self._f_mark)

    def _draw_edge(self, e: m.SchemaEdge, pts, mid, side: str, c: dict, selected: bool, lane: int = 0):
        x1, y1 = pts[0], pts[1]
        outer = e.a.startswith(OUTER_PREFIX)
        col = c.get(e.state, c[m.OK])
        width = {1: 1, 2: 2, 3: 4}[e.width]
        dash = (4, 4) if e.state in (m.OFF, m.NODATA) else None
        tag = ('pick', f'e:{e.a}|{e.b}')
        if selected:
            self.create_line(*pts, fill=c['sel'], width=width + 7, tags=tag)
        arrow = None if e.state in (m.OFF, m.NODATA) or e.arrow == 'none' else e.arrow
        self.create_line(*pts, fill=col, width=width, dash=dash, arrow=arrow, arrowshape=(8, 10, 3), tags=tag)
        if e.proto and not self._compact_now and (not outer or e.proto not in self._labels.setdefault((e.a, side), [])):
            if outer:       # each protocol once per port side: above the top stub, below any lower one
                below = lane > 0
                self._labels[(e.a, side)].append(e.proto)
                anchor = ('nw' if side == 'r' else 'ne') if below else ('sw' if side == 'r' else 'se')
                px, py = x1 + (3 if side == 'r' else -3), y1 + (10 if below else -10)
            else:
                anchor, py = 'sw', mid[1] - 12
                px = mid[0] + 6 + getattr(e, 'label_dx', 0) * self._f_text.measure('0')
            self.create_text(px, py, text=e.proto, anchor=anchor, fill=c['fg'], font=self._f_text, tags=tag)
        if (e.a.startswith(('port:', 'web', 'mail', 'mcast')) or e.b == 'security') and (e.sec_level or e.sec_text):
            self._circle(mid[0], mid[1], e, col, c, tag)

    def _circle(self, x, y, e: m.SchemaEdge, col: str, c: dict, tag):
        r = 8
        tag = tuple(tag) + ('sec',)          # a click on the circle: events of this service
        self.create_oval(x - r, y - r, x + r, y + r, outline=col, width=2, fill=c['bg'], tags=tag)
        if e.sec_level is None:
            self.create_text(x, y, text='?', fill=col, font=self._f_text, tags=tag)
        elif e.sec_level == 'full':
            self.create_oval(x - r, y - r, x + r, y + r, outline=col, width=2, fill=col, tags=tag)
        elif e.sec_level == 'half':
            self.create_arc(x - r, y - r, x + r, y + r, start=90, extent=180, fill=col, outline=col, tags=tag)
        mark = '' if self._demo else {'alert': '!', 'busy': '…'}.get(e.sec_alarm, '')
        if mark:
            self.create_text(x + r + 3, y - r, text=mark, anchor='w', fill=c[m.WARN], font=self._f_title, tags=tag)

    def _draw_node(self, node: m.SchemaNode, box, c: dict, selected: bool, compact: bool):
        x, y, w, h = box
        col = c.get(node.state, c[m.OK])
        tag = ('pick', f'n:{node.id}')
        dash = (4, 3) if node.state in (m.OFF, m.NODATA) else None
        self.create_rectangle(x, y, x + w, y + h, outline=col, width=2, dash=dash, fill=c['bg'], tags=tag)
        if selected:
            self.create_rectangle(x - 4, y - 4, x + w + 4, y + h + 4, outline=c['sel'], width=2, tags=tag)
        mark = '' if self._demo else m.STATE_MARK.get(node.state, '')
        title = node.title.upper() if node.state == m.FAULT and not self._demo else node.title
        head = self.create_text(x + 7, y + 5 if node.id not in STRIP_IDS else y + h / 2,
                                text=f'{title} {mark}'.strip(), anchor='nw' if node.id not in STRIP_IDS else 'w',
                                fill=col, font=self._f_title, tags=tag)
        if node.id in STRIP_IDS:            # PRIO 133 b: one line - the title, then the lines joined
            bbox = self.bbox(head)
            tx = (bbox[2] if bbox else x + 80) + 10
            self._widths[node.id] = max(10, x + w - 6 - tx)
            self._rows[node.id] = 1
            self._texts[node.id] = self.create_text(tx, y + h / 2, text=self._box_text(node), anchor='w',
                                                    fill=c['fg'], font=self._f_text, tags=tag)
            return
        if compact:                     # title and state only: the tooltip has the lines
            self._cut[node.id] = bool(node.lines)
        else:
            self._chars[node.id] = int((w - 12) / max(1, self._f_text.measure('0')))
            self._widths[node.id] = w - 12
            self._rows[node.id] = int((h - TEXT_Y - 2) / self._line_h)
            self._texts[node.id] = self.create_text(x + 7, y + TEXT_Y, text=self._box_text(node),
                                                    anchor='nw',
                                                    fill=c['fg'], font=self._f_text, tags=tag)

    def _box_text(self, node: m.SchemaNode) -> str:
        # only the lines that fit inside the frame (a small window drops the last ones, never overlaps);
        # each line cut by its real width in pixels, '…' only when it really does not fit
        room = self._widths.get(node.id, 400)
        rows = max(1, self._rows.get(node.id, 4))
        out = []
        lines = ['  ·  '.join(node.lines)] if node.id in STRIP_IDS else node.lines
        cut = len(lines) > rows
        for line in lines[:rows]:
            if self._f_text.measure(line) > room:
                while len(line) > 1 and self._f_text.measure(line + '…') > room:
                    line = line[:-1]
                line += '…'
                cut = True
            out.append(line)
        self._cut[node.id] = cut
        return '\n'.join(out)

    def _header_text(self, view: m.SchemaView) -> str:
        h = view.header
        conns = '–' if h['conns'] is None else h['conns']
        clock = time.strftime('%H:%M:%S', time.localtime(view.ts)) if view.ts else ''
        dec = m.decimal_sep(self._tr)
        if self._demo:
            return f"{self._tr('sy_demo_mark')}   {clock}"
        return (f"{clock}   ▲ {m.fmt_rate(h['rate_tx'], dec)}  ▼ {m.fmt_rate(h['rate_rx'], dec)}   "
                f"CONN {conns}   ⚠ {h['warnings']}")

    def _draw_header(self, view: m.SchemaView, width: int, c: dict):
        self.create_text(12, 8, text=self._tr('sy_title'), anchor='nw', fill=c['fg'], font=self._f_title)
        right = width - 12
        if self._on_toggle is not None:     # R50: switch for the table, at the right end of the header
            item = self.create_text(right, 6, text='⇥' if self.table_shown else '⇤', anchor='ne', fill=c['fg'],
                                    font=self._f_title, tags=(TABLE_TOGGLE, f'n:{TABLE_TOGGLE}'))
            bbox = self.bbox(item)
            right = (bbox[0] if bbox else right - 16) - 14
        self._header_item = self.create_text(right, 8, text=self._header_text(view), anchor='ne',
                                             fill=c['fg'], font=self._f_text)

    def _draw_legend(self, height: int, c: dict):
        y = height - LEGEND_H + 8
        items = [('━ ok', c[m.OK]), ('━ ' + self._tr('sy_lg_active'), c[m.ACTIVE]),
                 ('━ ⚠ ' + self._tr('sy_lg_warn'), c[m.WARN]), ('━ ✖ ' + self._tr('sy_lg_fault'), c[m.FAULT]),
                 ('┅ ' + self._tr('sy_off') + ' / ?', c[m.OFF]), ('━ ' + self._tr('sy_lg_path'), c['sel']),
                 ('○ ◐ ● Security', c['fg'])]
        x = 12
        for text, col in items:
            item = self.create_text(x, y, text=text, anchor='nw', fill=col, font=self._f_text)
            bbox = self.bbox(item)
            x = (bbox[2] if bbox else x + 100) + 18

    def _update_texts(self, view: m.SchemaView):
        for nid, item in self._texts.items():
            node = view.nodes.get(nid)
            if node is not None:
                self.itemconfigure(item, text=self._box_text(node))
        if self._header_item is not None:
            self.itemconfigure(self._header_item, text=self._header_text(view))

    # ---------------------------------------------------------------- pick
    def _right_click(self, event):
        if self._on_menu is None:
            return
        for tag in self.gettags('current'):
            if tag.startswith('n:'):
                self._on_menu(tag[2:], event.x_root, event.y_root)
                return

    def _double_click(self, _event):
        if self._on_open is None:
            return
        for tag in self.gettags('current'):
            if tag.startswith('n:'):
                self._on_open(tag[2:])
                return

    def _click(self, _event):
        if self._on_pick is None:
            return
        tags = self.gettags('current')
        for tag in tags:
            if tag.startswith('e:') and 'sec' in tags:
                self._on_pick('sec', tag[2:])
                return
            if tag.startswith('n:'):
                self._on_pick('node', tag[2:])
                return
            if tag.startswith('e:'):
                self._on_pick('edge', tag[2:])
                return
