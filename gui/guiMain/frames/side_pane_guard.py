"""Side frame: both notebooks stay usable (user report 22.12.: the tab row showed twice, one half hidden).

The right side holds two notebooks in a vertical PanedWindow. With a small saved ratio or a sash dragged far
up, the upper pane was only as high as its tab row: its tabs sat half hidden on top of the tabs of the lower
notebook. The guard keeps each pane at least MIN_PX high (at most half of the window).
"""
MIN_PX = 110        # tab row (~26 px) and a few rows of content


def min_height(total: int) -> int:
    return max(0, min(MIN_PX, total // 2))


def keep_panes(pw) -> bool:
    """ moves the sash when a pane is too small; True when it moved """
    try:
        if len(pw.panes()) != 2:
            return False
        total = pw.winfo_height()
        if total <= 1:
            return False
        pos = pw.sashpos(0)
    except Exception:       # the window is being destroyed
        return False
    low = min_height(total)
    if pos < low:
        pw.sashpos(0, low)
        return True
    if total - pos < low:
        pw.sashpos(0, total - low)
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
            except Exception:
                pending['id'] = None

    pw.bind('<Configure>', later, add='+')
    pw.bind('<ButtonRelease-1>', later, add='+')
    for name in pw.panes():
        try:
            pw.nametowidget(name).bind('<Configure>', later, add='+')
        except Exception:
            pass
    return check
