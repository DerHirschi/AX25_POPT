"""Zoom and move of a drawn picture on a tk.Canvas - one behaviour for the network pictures (R71, user 27.12. via
KOORDINATION: "verschieben und zoomen wie das NET/ROM-Netzbild"): gui/netmap/canvas.NetCanvas (Lagebild, MH tab,
FWD schema) and gui/routing/tab_network.py (DEV-GUI).

    view = ZoomPan(canvas, redraw, size=None, on_item=None, on_zoom=None)
    view.bind()                       mouse and keys on the canvas (add='+': the owner's own clicks stay)
    view.apply(positions, w, h)       {key: (x, y)} of the fitted picture -> the zoomed and moved one
    view.zoom_by(factor, at=None)     zoom around the point at (canvas px; None = the middle), 1x..8x
    view.fit()                        back to 100 %, centred
    view.pan_by(dx, dy)
    view.zoom, view.pan               state (pan in canvas px)

Mouse: the wheel zooms around the pointer (step 1.25, 100 % .. 800 %); dragging the empty canvas moves the picture,
also at 100 %; a double click on the empty canvas goes back to 100 %. on_item(x, y) -> True where a station/node
lies: a press there neither drags nor resets (the owner's click chooses it).
Keys, only while the canvas has the focus (taken by a click into the picture): + / - zoom, 0 back to 100 %, the
arrows move. They return 'break', so a binding of the window (e.g. the main window's <Key>) does not see them.
No dragging of stations (KOORDINATION 27.12.: not without a user wish).
redraw() draws again (the owner may delay it); size() -> (w, h) the frame apply() is used in, default the
canvas size; on_zoom(zoom) e.g. for a '%' label. Tk thread only.
"""
import tkinter as tk

from cfg.logger_config import logger

ZOOM_MIN, ZOOM_MAX, ZOOM_STEP = 1.0, 8.0, 1.25      # as gui/routing/tab_network.py before R71
KEY_STEP_PX = 40                                    # an arrow key moves the picture this far
ZOOM_IN_KEYS = ('<plus>', '<KP_Add>', '<equal>')    # '=' is the unshifted '+' key on US layouts
ZOOM_OUT_KEYS = ('<minus>', '<KP_Subtract>')
FIT_KEYS = ('<Key-0>', '<KP_0>', '<KP_Insert>')     # <KP_Insert>: not a keysym of Tk under Windows (W-P1)
_UNKNOWN_SEQS = set()                                   # sequences this Tk refused (logged once each)
ARROWS = {'<Left>': (1, 0), '<Right>': (-1, 0), '<Up>': (0, 1), '<Down>': (0, -1)}   # the picture follows


class ZoomPan:
    def __init__(self, canvas, redraw, size=None, on_item=None, on_zoom=None):
        self.canvas = canvas
        self._redraw = redraw
        self._size = size
        self._on_item = on_item or (lambda _x, _y: False)
        self._on_zoom = on_zoom
        self.zoom, self.pan = ZOOM_MIN, (0.0, 0.0)
        self._drag = None               # [x, y, pan] while the empty canvas is dragged

    # ------------------------------------------------------------------ state
    def size(self) -> tuple:
        if self._size is not None:
            return self._size()
        return max(1, self.canvas.winfo_width()), max(1, self.canvas.winfo_height())

    def apply(self, positions: dict, w, h) -> dict:
        if self.zoom == ZOOM_MIN and self.pan == (0.0, 0.0):
            return positions
        cx, cy = w / 2, h / 2
        z, (px, py) = self.zoom, self.pan
        return {key: (cx + (x - cx) * z + px, cy + (y - cy) * z + py) for key, (x, y) in positions.items()}

    def _changed(self):
        if self._on_zoom is not None:
            self._on_zoom(self.zoom)
        self._redraw()

    def zoom_by(self, factor: float, at=None):
        old = self.zoom
        new = min(ZOOM_MAX, max(ZOOM_MIN, old * factor))
        if new == old:
            return
        w, h = self.size()
        mx, my = at if at is not None else (w / 2, h / 2)
        cx, cy = w / 2 + self.pan[0], h / 2 + self.pan[1]
        k = new / old
        self.pan = (mx - (mx - cx) * k - w / 2, my - (my - cy) * k - h / 2)
        self.zoom = new
        self._changed()

    def fit(self):
        self.zoom, self.pan = ZOOM_MIN, (0.0, 0.0)
        self._changed()

    def pan_by(self, dx, dy):
        self.pan = (self.pan[0] + dx, self.pan[1] + dy)
        self._redraw()

    # ------------------------------------------------------------------ mouse and keys
    def bind(self):
        for seq in ('<MouseWheel>', '<Button-4>', '<Button-5>'):
            self._bind(seq, self.wheel, add='+')
        self._bind('<ButtonPress-1>', self.press, add='+')
        self._bind('<B1-Motion>', self.drag, add='+')
        self._bind('<ButtonRelease-1>', self.release, add='+')
        self._bind('<Double-Button-1>', self.double, add='+')
        for seq in ZOOM_IN_KEYS:
            self._bind(seq, lambda _e: self._key(self.zoom_by, ZOOM_STEP))
        for seq in ZOOM_OUT_KEYS:
            self._bind(seq, lambda _e: self._key(self.zoom_by, 1 / ZOOM_STEP))
        for seq in FIT_KEYS:
            self._bind(seq, lambda _e: self._key(self.fit))
        for seq, (dx, dy) in ARROWS.items():
            self._bind(seq, lambda _e, dx=dx, dy=dy: self._key(self.pan_by, dx * KEY_STEP_PX, dy * KEY_STEP_PX))

    def _bind(self, seq, fnc, add=None) -> bool:
        """ W-P1 (R82, Windows only): a keysym this Tk does not know (<KP_Insert> under Windows) made bind() raise
            TclError - no zoom/pan picture opened (the routing net picture, the NET/ROM one) since R71. Each
            sequence on its own: an unknown one is left out (DEBUG once), the others stay """
        try:
            self.canvas.bind(seq, fnc, add=add)
            return True
        except tk.TclError as ex:
            if seq not in _UNKNOWN_SEQS:
                _UNKNOWN_SEQS.add(seq)
                logger.debug(f'zoom/pan: {seq} not bound on this Tk: {ex}')
            return False

    @staticmethod
    def _key(fnc, *args):
        fnc(*args)
        return 'break'

    def wheel(self, event):
        up = getattr(event, 'num', 0) == 4 or getattr(event, 'delta', 0) > 0
        self.zoom_by(ZOOM_STEP if up else 1 / ZOOM_STEP, at=(event.x, event.y))
        return 'break'

    def press(self, event):
        try:
            self.canvas.focus_set()     # the keys work after a click into the picture
        except tk.TclError:
            pass
        self._drag = None if self._on_item(event.x, event.y) else [event.x, event.y, self.pan]

    def drag(self, event):
        if self._drag is None:
            return
        x0, y0, (px, py) = self._drag
        self.pan = (px + event.x - x0, py + event.y - y0)
        self._redraw()

    def release(self, _event=None):
        self._drag = None

    def double(self, event):
        if not self._on_item(event.x, event.y):
            self.fit()
