"""
Scroll frame for settings pages (KOORDINATION, R33: port settings tab cut off at ~430 px, no scroll bar).

ScrollFrame(master).inner is the content frame. It fills the visible area (columns/rows with weight grow with the
window) and scrolls when the content needs more room than the window gives: vertical scroll bar and mouse wheel,
a horizontal bar only when the content is wider than the window.
The wheel scrolls the page while the pointer is over it, except over elements that scroll themselves (text,
lists, tables, combo/spin boxes, inner lists and scroll frames): gui/gui_classes/guiCL_wheel.py.
"""
import tkinter as tk
from tkinter import ttk
from gui.gui_classes import guiCL_wheel
from gui.gui_classes.guiCL_wheel import wheel_steps  # noqa: F401  (kept importable from here)


class ScrollFrame(ttk.Frame):

    def __init__(self, master, **kw):
        super().__init__(master)
        self._canvas = tk.Canvas(self, highlightthickness=0, borderwidth=0)
        try:
            from gui.routing.common import theme_background
            bg = theme_background(self)
        except Exception:           # theme lookup is cosmetic only
            bg = ''
        if bg:
            self._canvas.configure(background=bg)
        self._ysb = ttk.Scrollbar(self, orient=tk.VERTICAL, command=self._canvas.yview)
        self._xsb = ttk.Scrollbar(self, orient=tk.HORIZONTAL, command=self._canvas.xview)
        self._canvas.configure(yscrollcommand=self._ysb.set, xscrollcommand=self._xsb.set)
        self._canvas.grid(row=0, column=0, sticky='nsew')
        self.rowconfigure(0, weight=1)
        self.columnconfigure(0, weight=1)
        self.inner = ttk.Frame(self._canvas, **kw)
        self._item = self._canvas.create_window(0, 0, window=self.inner, anchor='nw')
        self.inner.bind('<Configure>', lambda _e: self.fit(), add='+')
        self.bind('<Configure>', lambda _e: self.fit(), add='+')
        guiCL_wheel.register(self, self.scroll_step)        # one wheel for all windows (no bind_all here)
        self._width_cbs = []
        self._width_seen = 0
        self._width_job = None

    # ------------------------------------------------------------ width for content that wraps
    def on_width(self, fnc):
        """fnc(width): called (Tk idle) with the width the content has without a horizontal bar, at once if
        known and again whenever it changes; content that wraps (guiCL_flow) lays itself out for it."""
        self._width_cbs.append(fnc)
        if self._width_seen:
            self.after_idle(fnc, self._width_seen)

    def _width_changed(self, width: int):
        if width == self._width_seen or not self._width_cbs:
            return
        self._width_seen = width
        if self._width_job is None:
            self._width_job = self.after_idle(self._run_width_cbs)

    def _run_width_cbs(self):
        self._width_job = None
        for fnc in list(self._width_cbs):
            try:
                fnc(self._width_seen)
            except tk.TclError:
                pass        # content already destroyed (window closing)
        # the content may now ask for less room: <Configure> only follows real size changes, so measure again
        # once the geometry managers are through (they pass the new size up one level per idle round)
        try:
            self.update_idletasks()
            self.fit()
        except tk.TclError:
            pass        # window closed meanwhile

    # ------------------------------------------------------------ size
    def needs_scroll(self) -> bool:
        return bool(self._ysb.winfo_manager())

    def fit(self):
        """ inner = visible size, or larger when the content needs it (then the bars appear) """
        width, height = self.winfo_width(), self.winfo_height()
        if width <= 1 or height <= 1:
            return
        rw, rh = self.inner.winfo_reqwidth(), self.inner.winfo_reqheight()
        bar_w, bar_h = self._ysb.winfo_reqwidth(), self._xsb.winfo_reqheight()
        self._width_changed(width - bar_w)      # the vertical bar's room always counts: no flip-flop
        # decide from the OUTER size (fixed while the bars come and go): no show/hide loop
        need_y = rh > height
        need_x = rw > width - (bar_w if need_y else 0)
        need_y = need_y or (need_x and rh > height - bar_h)
        cw = width - (bar_w if need_y else 0)
        ch = height - (bar_h if need_x else 0)
        self._canvas.itemconfigure(self._item, width=max(cw, rw), height=max(ch, rh))
        self._canvas.configure(scrollregion=(0, 0, max(cw, rw), max(ch, rh)))
        for bar, need, pos in ((self._ysb, need_y, dict(row=0, column=1, sticky='ns')),
                               (self._xsb, need_x, dict(row=1, column=0, sticky='ew'))):
            if need and not bar.winfo_manager():
                bar.grid(**pos)
            elif not need and bar.winfo_manager():
                bar.grid_remove()
        if not need_y:
            self._canvas.yview_moveto(0)

    # ------------------------------------------------------------ wheel
    def scroll_step(self, step: int) -> bool:
        """ guiCL_wheel: scroll the page; False when it has nothing to scroll (the frame around it may) """
        if not step or not self.needs_scroll():
            return False
        self._canvas.yview_scroll(step, 'units')
        return True

    def on_wheel(self, event):
        """ a wheel event aimed at this page (kept for callers and tests; the wheel itself comes through
        guiCL_wheel.dispatch) """
        widget = getattr(event, 'widget', None)
        if (isinstance(widget, tk.Misc) and widget is not self and widget is not self._canvas
                and guiCL_wheel.handles_itself(widget, guiCL_wheel._event_seq(event))):
            return None
        return 'break' if self.scroll_step(wheel_steps(event)) else None

    def view(self) -> tuple:
        return self._canvas.yview()
