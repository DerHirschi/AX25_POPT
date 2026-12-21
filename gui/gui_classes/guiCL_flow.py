"""Groups that wrap with the window width instead of being cut off on the right (KOORDINATION, user report:
Settings > Port, "Show expert values": EAX.25 / DAMA slave / DAMA master cut off even at 1536x810).

FlowColumns(master).frame holds groups (LabelFrames etc., created as children of .frame and given with add()).
reflow(width) puts them into as many columns as fit the width; each next group goes into the column that is the
shortest so far, so a tall group keeps its column to itself and the small ones fill the gaps beside it.
side_by_side() puts a side column right of the main column while both fit, below it otherwise.

arrange() is the pure layout rule (tests). Tk thread only.
"""
import tkinter as tk
from tkinter import ttk


def arrange(widths, heights, avail: int, gap: int = 6, max_cols: int = 0) -> list:
    """Column index for each group: the most columns (at most one per group, at most max_cols if given) whose
    widths and gaps fit avail, each group in the shortest column so far (ties: the left one); one column if
    nothing else fits."""
    n = len(widths)
    for cols in range(min(n, max_cols) if max_cols else n, 0, -1):
        col_h = [0] * cols
        col_w = [0] * cols
        place = []
        for width, height in zip(widths, heights):
            col = col_h.index(min(col_h))
            place.append(col)
            col_h[col] += height
            col_w[col] = max(col_w[col], width)
        if cols == 1 or sum(col_w) + gap * (cols - 1) <= avail:
            return place
    return []


class FlowColumns:
    def __init__(self, master, gap: int = 6, vgap: int = 4, max_cols: int = 0, **kw):
        self.frame = ttk.Frame(master, **kw)
        self._max_cols = max_cols
        self._gap = gap
        self._vgap = vgap
        self._items = []
        self._cols = []
        self._layout = None

    def add(self, widget):
        """widget: a child of .frame; shown after the next reflow()"""
        self._items.append(widget)
        return widget

    def columns(self) -> int:
        return len(set(self._layout)) if self._layout else 0

    def reflow(self, avail: int) -> bool:
        """Lay the groups out for this width (pixels for .frame itself). True if the layout changed."""
        if not self._items:
            return False
        if min(w.winfo_reqwidth() for w in self._items) <= 1:
            self.frame.update_idletasks()       # just built: sizes not computed yet
        widths = [w.winfo_reqwidth() for w in self._items]
        heights = [w.winfo_reqheight() for w in self._items]
        layout = arrange(widths, heights, avail, self._gap, self._max_cols)
        if layout == self._layout:
            return False
        self._layout = layout
        used = max(layout) + 1
        while len(self._cols) < used:
            col = ttk.Frame(self.frame)
            self._cols.append(col)
        for i, col in enumerate(self._cols):
            if i < used:
                col.grid(row=0, column=i, sticky='nw', padx=(0, self._gap if i < used - 1 else 0))
            else:
                col.grid_remove()
        rows = [0] * used
        for widget, col in zip(self._items, layout):
            widget.grid(in_=self._cols[col], row=rows[col], column=0, sticky='nw', pady=(0, self._vgap))
            widget.lift(self._cols[col])        # a column frame made later would cover the group
            rows[col] += 1
        return True


def side_by_side(main, side, fits: bool, gap: int = 8):
    """side right of main (both in row 0 of their master) when fits, else below main"""
    if fits:
        side.grid(row=0, column=1, sticky='nsew', padx=0, pady=0)
        main.grid_configure(padx=(0, gap))
    else:
        side.grid(row=1, column=0, sticky='nsew', padx=0, pady=(gap, 0))
        main.grid_configure(padx=0)


def req_width(widget) -> int:
    """Requested width after pending geometry work (a reflow changes it at idle time)."""
    try:
        widget.update_idletasks()
        return widget.winfo_reqwidth()
    except tk.TclError:
        return 0
