"""User 22.12. (main window accepted "as long as the real monitor frame is still there, not only the table monitor"):
the text monitor keeps at least a few lines in the monitor PanedWindow; the table monitor (and the Direwolf pane,
if any) is the extra and gives way.

Why it is needed: the text monitor is the only pane with weight, so when the window gets smaller (a fresh profile
starts at 1400x850, a 1280x720 screen shrinks it) ttk takes the whole loss from the text monitor and it ends at
1 px while the table keeps its height. The guard moves the sashes back after every resize of the PanedWindow
and after the saved layout was restored. A sash the user drags is left alone until the next resize.
"""
import tkinter as tk
import tkinter.font as tkfont

MIN_LINES = 4           # lines of the text monitor that always stay visible (at most half the monitor height)


def min_text_height(text_widget, total: int, lines: int = MIN_LINES) -> int:
    """ px the text monitor keeps: `lines` lines of its font, at most half of the monitor area """
    try:
        line = tkfont.Font(font=text_widget.cget('font')).metrics('linespace')
    except (tk.TclError, AttributeError):
        line = 16
    return max(0, min(lines * line + 8, total // 2))


def keep_text_pane(pw, text_widget) -> bool:
    """ the first pane of pw (the text monitor) at least min_text_height; the room comes from the panes below.
        Returns True if a sash was moved. """
    try:
        panes = pw.panes()
        total = pw.winfo_height()
    except tk.TclError:
        return False
    if len(panes) < 2 or total <= 1:
        return False
    want = min_text_height(text_widget, total)
    first = pw.sashpos(0)
    if first >= want:
        return False
    delta = want - first
    # from the bottom up, so the sashes below make room before the upper ones move (ttk keeps their order)
    for i in range(len(panes) - 2, -1, -1):
        pos = pw.sashpos(i)
        pw.sashpos(i, min(pos + delta, total - 1))
    return True


def install(pw, text_widget):
    """ bind the guard to pw (debounced, one check per idle time); returns the check function """
    state = {'job': None}

    def check():
        state['job'] = None
        try:
            if pw.winfo_exists():
                keep_text_pane(pw, text_widget)
        except tk.TclError:
            pass                # the window is closing

    def later(_event=None):
        if state['job'] is None:
            state['job'] = pw.after_idle(check)

    pw.bind('<Configure>', later, add='+')
    return check
