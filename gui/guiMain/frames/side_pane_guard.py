"""Side frame: both notebooks stay usable (user report 22.12.: the tab row showed twice, one half hidden).

The right side holds two notebooks in a vertical PanedWindow. With a small saved ratio or a sash dragged far
up, the upper pane was lower than its tab row: its tabs sat half hidden on top of the tabs of the lower
notebook. The guard keeps each pane at least as high as its tab rows - measured, every level of the shown
page (the lower frame: Post > BBS / Box / APRS) - plus TAB_MARGIN_PX (at most half of the window).
KOORDINATION>GUI-330 (user 31.12.): the sash goes down (or up) to that, not to a fixed 110 px - a big list
(MH, RT status) can use the upper frame in its full height, the other frame keeps its tabs whole and clickable.
"""
TAB_MARGIN_PX = 4       # below the tab rows: the row is never cut, its lower border stays visible
FALLBACK_PX = 30        # before the first draw (no tab row measured yet): one tab row
NESTED_TOP_PX = 8       # a notebook this close to the top of a page is the page's own second tab row
SASH_MAX_PX = 12        # the sash between the panes (theme dependent, ~4-6 px); more is a layout not done yet


def _first_notebook(widget, depth: int = 3):
    """ the first ttk.Notebook in widget or below it (breadth first, depth levels) """
    level = [widget]
    for _ in range(depth + 1):
        nxt = []
        for w in level:
            try:
                if w.winfo_class() == 'TNotebook':
                    return w
                nxt.extend(w.winfo_children())
            except Exception:   # noqa: BLE001 - a widget being destroyed
                continue
        level = nxt
    return None


def tab_rows(pane) -> int:
    """ the height of the tab rows of pane: from its top to the content of the shown page, through a notebook at
    the top of that page (a second tab row); FALLBACK_PX before anything is drawn """
    try:
        top = pane.winfo_rooty()
        nb, y = _first_notebook(pane), None
        while nb is not None:
            sel = nb.select()
            if not sel:
                break
            page = nb.nametowidget(sel)
            y = page.winfo_rooty() - top
            inner = _first_notebook(page, depth=2)
            nb = inner if inner is not None and inner.winfo_rooty() - page.winfo_rooty() <= NESTED_TOP_PX else None
    except Exception:           # noqa: BLE001 - the window is being destroyed
        return FALLBACK_PX
    return FALLBACK_PX if y is None or y <= 1 else y + TAB_MARGIN_PX


def min_height(total: int, rows: int) -> int:
    """ the least height of a pane with tab rows of rows px, at most half of total """
    return max(0, min(rows, total // 2))


def keep_panes(pw) -> bool:
    """ moves the sash when a pane is lower than its tab rows; True when it moved """
    try:
        panes = pw.panes()
        if len(panes) != 2:
            return False
        total = pw.winfo_height()
        if total <= 1:
            return False
        pos = pw.sashpos(0)
        upper, lower = (pw.nametowidget(name) for name in panes)
    except Exception:       # noqa: BLE001 - the window is being destroyed
        return False
    low_up, low_down = min_height(total, tab_rows(upper)), min_height(total, tab_rows(lower))
    # the sash itself takes a few px between the panes: the lower pane is total - pos - sash high (DIREWOLF-76:
    # without it the lower frame kept 0 px below its tab rows in the main window, the upper one TAB_MARGIN_PX)
    try:
        sash = max(0, total - upper.winfo_height() - lower.winfo_height())
    except Exception:       # noqa: BLE001 - the window is being destroyed
        sash = 0
    sash = min(sash, SASH_MAX_PX)
    if pos < low_up:
        pw.sashpos(0, low_up)
        return True
    if total - pos - sash < low_down:
        pw.sashpos(0, total - low_down - sash)
        return True
    return False


def install(pw):
    """ checks after every resize of the panes (window, sash) and returns the check for after a restore """
    pending = {'id': None}

    def check(_event=None):
        pending['id'] = None
        return keep_panes(pw)

    def later(_event=None):
        if pending['id'] is None:
            try:
                pending['id'] = pw.after_idle(check)
            except Exception:   # noqa: BLE001 - the window is being destroyed: no check queued
                pending['id'] = None

    pw.bind('<Configure>', later, add='+')
    pw.bind('<ButtonRelease-1>', later, add='+')
    for name in pw.panes():
        try:
            pw.nametowidget(name).bind('<Configure>', later, add='+')
        except Exception:   # noqa: BLE001
            pass            # a pane being destroyed: nothing to watch
    return check
