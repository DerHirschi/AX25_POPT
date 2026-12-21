"""
    PoPT - does a window fit without scrolling its main frame? (user rule 21.12., AGENTS/wissen/GUI_LEITFADEN.md
    "Layout: Der Hauptrahmen scrollt nicht")

        rows = fit_report(win)                  # every tab (nested notebooks too) at 1280x720 and 1536x810
        for row in rows: print(fit_line(name, row))

    A row is reported where the main frame would have to scroll:
      - a scroll frame (guiCL_scrollframe.ScrollFrame or any frame with needs_scroll()/_canvas/inner) whose
        content is taller/wider than its view, or
      - the window itself: its content asks for more than the window has (cut off at the bottom/right).
    Lists, tables and text fields scroll inside themselves and are not counted.

    Tk helper for tests and the GUI smoke (AGENTS/tools/gui_smoke.py step 'v3 fit'), not used at run time.
"""
import tkinter as tk
from tkinter import ttk

SIZES = ((1280, 720), (1536, 810))
TOLERANCE = 4               # px: borders and rounding


def _children(widget):
    try:
        return widget.winfo_children()
    except tk.TclError:
        return []


def _mapped(widget) -> bool:
    try:
        return bool(widget.winfo_ismapped())
    except tk.TclError:
        return False


def _is_scroll_frame(widget) -> bool:
    return callable(getattr(widget, 'needs_scroll', None)) and hasattr(widget, '_canvas') \
        and hasattr(widget, 'inner')


def _walk(widget):
    for child in _children(widget):
        if not _mapped(child):
            continue
        yield child
        yield from _walk(child)


def _nb_excess(widget) -> tuple:
    """ (dx, dy): the most any mapped notebook inside widget asks for beyond its size """
    dx = dy = 0
    for child in _walk(widget):
        if isinstance(child, ttk.Notebook):
            dx = max(dx, child.winfo_reqwidth() - child.winfo_width())
            dy = max(dy, child.winfo_reqheight() - child.winfo_height())
    return dx, dy


def _own_excess(widget) -> tuple:
    """ what widget asks for beyond its size, minus what notebooks inside it explain (they ask for the size of
    their largest page; that page is reported when it is shown) """
    nb_dx, nb_dy = _nb_excess(widget)
    return (widget.winfo_reqwidth() - widget.winfo_width() - nb_dx,
            widget.winfo_reqheight() - widget.winfo_height() - nb_dy)


def overflow(top) -> list:
    """ [(where, dx, dy)] px the main frame of top is short of, in its current tab selection """
    top.update_idletasks()
    out = []
    dx, dy = _own_excess(top)
    if dx > TOLERANCE or dy > TOLERANCE:
        out.append(('window', max(0, dx), max(0, dy)))
    for widget in _walk(top):
        if isinstance(widget, ttk.Notebook):
            try:
                page = widget.nametowidget(widget.select())
            except (tk.TclError, KeyError):
                continue
            dx, dy = _own_excess(page)
        elif _is_scroll_frame(widget):
            canvas, inner = widget._canvas, widget.inner
            dx = inner.winfo_reqwidth() - canvas.winfo_width()
            dy = inner.winfo_reqheight() - canvas.winfo_height()
            page = widget
        else:
            continue
        if dx > TOLERANCE or dy > TOLERANCE:
            out.append((str(page), max(0, dx), max(0, dy)))
    return out


def _notebooks(widget):
    """ mapped notebooks under widget, outermost first (not the ones inside another notebook) """
    for child in _children(widget):
        if not _mapped(child):
            continue
        if isinstance(child, ttk.Notebook):
            yield child
        else:
            yield from _notebooks(child)


def _tab_text(notebook, tab) -> str:
    try:
        return str(notebook.tab(tab, 'text')).strip() or '?'
    except tk.TclError:
        return '?'


def each_tab(top, scope=None, path=()):
    """ yields the tab path (tuple of tab texts) for every combination of selected tabs; selects them """
    scope = top if scope is None else scope
    books = list(_notebooks(scope))
    if not books:
        yield path
        return
    book = books[0]                     # the others in the same scope are handled after this one
    rest = books[1:]
    try:
        tabs = list(book.tabs())
        current = book.select()
    except tk.TclError:
        yield path
        return
    for tab in tabs:
        try:
            if str(book.tab(tab, 'state')) == 'disabled':
                continue
            book.select(tab)
        except tk.TclError:
            continue
        top.update_idletasks()
        sub = path + (_tab_text(book, tab),)
        page = book.nametowidget(tab)
        for inner_path in each_tab(top, page, sub):
            if rest:
                for side_path in _each_of(top, rest, inner_path):
                    yield side_path
            else:
                yield inner_path
    try:
        if current:
            book.select(current)
    except tk.TclError:
        pass                            # the tab went away meanwhile


def _each_of(top, books, path):
    """ sibling notebooks in one scope (rare): every tab of each, one after the other """
    for book in books:
        for tab in book.tabs():
            book.select(tab)
            top.update_idletasks()
            yield path + (_tab_text(book, tab),)


def fit_report(top, sizes=SIZES) -> list:
    """ [{'size': 'WxH', 'tab': 'A > B', 'where': ..., 'dx': px, 'dy': px}] for every tab and size """
    rows = []
    old = top.geometry()
    try:
        for width, height in sizes:
            top.geometry(f'{width}x{height}')
            top.update()
            for path in each_tab(top):
                top.update_idletasks()
                for where, dx, dy in overflow(top):
                    rows.append({'size': f'{width}x{height}', 'tab': ' > '.join(path), 'where': where,
                                 'dx': dx, 'dy': dy})
    finally:
        try:
            top.geometry(old)
        except tk.TclError:
            pass                        # window closed meanwhile
    return rows


def fit_line(name: str, row: dict) -> str:
    """ one line for logs: FIT <window> <size> <tab> <where> +dx +dy """
    return (f"FIT {name} {row['size']} [{row['tab'] or '-'}] {row['where']} "
            f"+{row['dx']}x +{row['dy']}y")
