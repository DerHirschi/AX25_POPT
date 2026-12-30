"""
    PoPT - does a window fit without scrolling its main frame? (user rule 21.12., AGENTS/wissen/GUI_LEITFADEN.md
    "Layout: Der Hauptrahmen scrollt nicht")

        rows = fit_report(win)                  # every tab (nested notebooks too) at 1280x720 and 1536x810
        for row in rows: print(fit_line(name, row))

    A row is reported where the main frame would have to scroll:
      - a scroll frame (guiCL_scrollframe.ScrollFrame or any frame with needs_scroll()/_canvas/inner) whose
        content is taller/wider than its view, or
      - the window itself: its content asks for more than the window has (cut off at the bottom/right), or
      - a notebook whose tab row is wider than the notebook (ttk cuts the last tabs off, tab_cuts).
    Lists, tables and text fields scroll inside themselves and are not counted.

    Tk helper for tests and the GUI smoke (AGENTS/tools/gui_smoke.py step 'v3 fit'), not used at run time.
"""
import tkinter as tk
from tkinter import ttk

SIZES = ((1280, 720), (1536, 810))
TOLERANCE = 4               # px: borders and rounding
# R65 F3 (KOORDINATION): a frame whose too great HEIGHT the user accepted (N149 channel tab in the dev look,
# GUI-2-49 monitor fits the lower side frame): rows cut inside it only in height carry 'known'; width stays a finding
KNOWN_ATTR = '_popt_fit_known_h'


def settle(top):
    """ the new size applied: geometry and the window events it brings (Configure, Map) - never the after() timers.
    top.update() ran every due after() of the program nested inside the report: in the GUI smoke at 200 ms other
    steps ran there and closed windows under it (KOORDINATION, PRIO 98) """
    import _tkinter
    top.update_idletasks()
    while top.tk.dooneevent(_tkinter.WINDOW_EVENTS | _tkinter.DONT_WAIT):
        pass
    top.update_idletasks()


def mark_known_height(widget, reason: str):
    """ the height of widget (and what is inside) may exceed the window: an accepted decision named by reason """
    setattr(widget, KNOWN_ATTR, reason)


def known_height(top, where: str, dx: int) -> str:
    """ the reason when the row (where, dx) is cut only in height inside a marked frame, else '' """
    if dx > TOLERANCE:
        return ''
    if where.startswith('window(') and where.endswith(')'):
        where = where[len('window('):-1]            # the window row names its widget so
    try:
        widget = top.nametowidget(where)
    except (KeyError, tk.TclError, ValueError):
        return ''
    while widget is not None:
        reason = getattr(widget, KNOWN_ATTR, '')
        if reason:
            return reason
        widget = getattr(widget, 'master', None)
    return ''


def _children(widget):
    """ child widgets without other windows (a Toplevel is measured on its own) """
    try:
        return [c for c in widget.winfo_children() if not isinstance(c, (tk.Toplevel, tk.Tk))]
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


# widgets that work at any size: they scroll or shrink themselves, a smaller size is no cut
SHRINKS = ('Text', 'Listbox', 'Treeview', 'Canvas', 'Panedwindow', 'TPanedwindow', 'Scrollbar', 'TScrollbar',
           'TSeparator', 'TSizegrip', 'TNotebook')


def _rigid(widget, memo) -> bool:
    """ True: nothing under widget can shrink (no SHRINKS widget, no scroll frame, mapped or not) - then less
    room than the widget asks for is a cut, even when its geometry manager squeezes or unmaps the children
    silently (grid rows with weight, pack with no room left: DEV-Plan-Wizard PLAN-WIZARD>GUI-3) """
    key = str(widget)
    if key not in memo:
        memo[key] = widget.winfo_class() not in SHRINKS and not _is_scroll_frame(widget) and \
            all(_rigid(c, memo) for c in _children(widget))
    return memo[key]


def _in_canvas(widget, top) -> bool:
    try:
        parent = widget.nametowidget(widget.winfo_parent())
        while parent is not None and parent is not top:
            if parent.winfo_class() == 'Canvas':
                return True
            name = parent.winfo_parent()
            parent = parent.nametowidget(name) if name else None
    except (KeyError, tk.TclError):
        pass                            # a destroyed widget: not inside a canvas any more
    return False


def _walk(widget, skip=()):
    for child in _children(widget):
        if not _mapped(child) or child in skip:
            continue
        yield child
        yield from _walk(child, skip)


def _visible_edge(widget, top, right, bottom):
    """ (x, y) root position of the right and bottom edge that clips widget: the window or a container in
    between, whichever is tighter. Inside a Canvas (hand-made scroll areas, lists) the canvas clips on purpose -
    there only the window counts, as before. """
    win_right, win_bottom = right, bottom
    try:
        parent = widget.nametowidget(widget.winfo_parent())
    except (KeyError, tk.TclError):
        return right, bottom
    while parent is not None and parent is not top:
        try:
            if parent.winfo_class() == 'Canvas':
                return win_right, win_bottom
            right = min(right, parent.winfo_rootx() + parent.winfo_width())
            bottom = min(bottom, parent.winfo_rooty() + parent.winfo_height())
            name = parent.winfo_parent()
            parent = parent.nametowidget(name) if name else None
        except (KeyError, tk.TclError):
            break
    return right, bottom


def overflow(top) -> list:
    """ [(where, dx, dy)] px the main frame of top is short of, in its current tab selection:
    a scroll frame with more content than view, or the window: the largest cut of a widget that cannot shrink
    (smaller than it asks for, or reaching out of the window); content of scroll frames is left to them. """
    top.update_idletasks()
    out = []
    frames = [w for w in _walk(top) if _is_scroll_frame(w)]
    for widget in frames:
        canvas, inner = widget._canvas, widget.inner
        dx = inner.winfo_reqwidth() - canvas.winfo_width()
        dy = inner.winfo_reqheight() - canvas.winfo_height()
        if dx > TOLERANCE or dy > TOLERANCE:
            out.append((str(widget), max(0, dx), max(0, dy)))
    right = top.winfo_rootx() + top.winfo_width()
    bottom = top.winfo_rooty() + top.winfo_height()
    cut_x = cut_y = 0
    where = ''
    memo = {}
    for widget in _walk(top, skip={f.inner for f in frames}):
        if widget.winfo_class() in SHRINKS:
            continue
        if _children(widget):
            # a container: its children tell - unless it is squeezed as a whole (its children shrunk or
            # unmapped without being cut, see _rigid); inside a Canvas the canvas decides on purpose
            if not _rigid(widget, memo) or _in_canvas(widget, top):
                continue
            dx = widget.winfo_reqwidth() - widget.winfo_width()
            dy = widget.winfo_reqheight() - widget.winfo_height()
            if max(dx, dy) > max(cut_x, cut_y):
                where = str(widget)
            cut_x, cut_y = max(cut_x, dx), max(cut_y, dy)
            continue
        # the tightest edge of the widget's containers, not only of the window: a page cut by its own frame (a
        # footer below it) leaves the widgets inside the window but out of sight (DEV-Plan-Headless 22.12.)
        edge_x, edge_y = _visible_edge(widget, top, right, bottom)
        dx = max(widget.winfo_reqwidth() - widget.winfo_width(), widget.winfo_rootx() + widget.winfo_width() - edge_x)
        dy = max(widget.winfo_reqheight() - widget.winfo_height(),
                 widget.winfo_rooty() + widget.winfo_height() - edge_y)
        if max(dx, dy) >= max(cut_x, cut_y) and max(dx, dy) > 0:    # a tie: the widget names it, not its frame
            where = str(widget)
        cut_x, cut_y = max(cut_x, dx), max(cut_y, dy)
    if cut_x > TOLERANCE or cut_y > TOLERANCE:
        out.insert(0, (f'window({where})', max(0, cut_x), max(0, cut_y)))
    # R45: a table whose columns are wider than it, without horizontal scrolling, hides its right columns
    out.extend((f'tree({path})', total - width, 0) for path, total, width in tree_cuts(top))
    # GUI-2-149: a tab row wider than its notebook - ttk cuts the last tabs off without a sign (the widgets above
    # see no cut: the pages shrink); PRIO 193 had General's inner tab row 63 px too wide in RU, unseen
    out.extend((f'tabs({path})', dx, 0) for path, dx in tab_cuts(top))
    return out


TAB_PAGE_PAD = 8            # px a notebook adds around its pages (border, client padding) beyond the pages' request


def _horizontal_tabs(notebook) -> bool:
    try:
        pos = str(ttk.Style(notebook).lookup(str(notebook.cget('style')) or 'TNotebook', 'tabposition') or 'n')
    except tk.TclError:
        return True
    return pos[:1] in ('n', 's', '')


def tab_cuts(top) -> list:
    """ [(notebook path, px)] of every mapped ttk.Notebook in the current selection whose tab row asks for more width
    than the notebook has (more than TOLERANCE). A notebook asks for the wider of its tab row and its largest page:
    only when it asks clearly more than its pages, the tab row is what is cut (else a page is, see overflow) """
    top.update_idletasks()
    out = []
    for widget in _walk(top):
        if not isinstance(widget, ttk.Notebook) or not _mapped(widget) or _in_canvas(widget, top):
            continue
        try:
            if not _horizontal_tabs(widget):
                continue
            pages = [widget.nametowidget(t) for t in widget.tabs()]
            page_w = max((p.winfo_reqwidth() for p in pages), default=0)
            req, width = widget.winfo_reqwidth(), widget.winfo_width()
        except (tk.TclError, KeyError):
            continue
        if width > 1 and req - width > TOLERANCE and req > page_w + TAB_PAGE_PAD:
            out.append((str(widget), req - max(width, page_w + TAB_PAGE_PAD)))
    return out


def _notebooks(widget):
    """ mapped notebooks under widget, outermost first (not the ones inside another notebook) """
    for child in _children(widget):
        if not _mapped(child):
            continue
        if isinstance(child, ttk.Notebook) or getattr(child, 'FIT_TABS', False):
            yield child                 # FIT_TABS: settings_nav.NavNotebook (left column, notebook API)
        else:
            yield from _notebooks(child)


def _tab_text(notebook, tab) -> str:
    try:
        return str(notebook.tab(tab, 'text')).strip() or '?'
    except tk.TclError:
        return '?'


def each_tab(top, scope=None, path=()):
    """ yields the tab path (tuple of tab texts) for every tab, nested ones under their tab; notebooks side by
    side one after the other (not every combination); selects them and restores the selection """
    scope = top if scope is None else scope
    books = list(_notebooks(scope))
    if not books:
        yield path
        return
    for book in books:
        try:
            tabs = list(book.tabs())
            current = book.select()
        except tk.TclError:
            continue
        for tab in tabs:
            try:
                if str(book.tab(tab, 'state')) == 'disabled':
                    continue
                book.select(tab)
            except tk.TclError:
                continue
            top.update_idletasks()
            yield from each_tab(top, book.nametowidget(tab), path + (_tab_text(book, tab),))
        try:
            if current:
                book.select(current)
                top.update_idletasks()
        except tk.TclError:
            pass                        # the tab went away meanwhile


def fit_report(top, sizes=SIZES) -> list:
    """ [{'size': 'WxH', 'tab': 'A > B', 'where': ..., 'dx': px, 'dy': px}] for every tab and size """
    rows = []
    old = top.geometry()
    try:
        for width, height in sizes:
            top.geometry(f'{width}x{height}')
            settle(top)
            if not top.winfo_viewable():
                # an unmapped window measures nothing - an empty list would read as 'fits' (DEV-Multicast 22.12.:
                # a transient of a withdrawn test root stays unmapped); report it as a row instead
                rows.append({'size': f'{width}x{height}', 'tab': '', 'where': f'{top} NOT MAPPED',
                             'dx': 0, 'dy': 0})
                continue
            for path in each_tab(top):
                top.update_idletasks()
                for where, dx, dy in overflow(top):
                    rows.append({'size': f'{width}x{height}', 'tab': ' > '.join(path), 'where': where,
                                 'dx': dx, 'dy': dy, 'known': known_height(top, where, dx)})
    finally:
        try:
            top.geometry(old)
            # R83 (TESTWACHE Win desktop, m5): the old size applied before the caller measures - Windows delivers
            # it with the window events; without them overflow() saw the widgets still laid out at the last SIZES
            # (1536x810) in a window of the old geometry: a button 376x164 px "out" of the 1140x640 window
            settle(top)
        except tk.TclError:
            pass                        # window closed meanwhile
    return rows


def fit_line(name: str, row: dict) -> str:
    """ one line for logs: FIT <window> <size> <tab> <where> +dx +dy """
    return (f"FIT {name} {row['size']} [{row['tab'] or '-'}] {row['where']} "
            f"+{row['dx']}x +{row['dy']}y" + (f" known ({row['known']})" if row.get('known') else ''))


# ---------------------------------------------------------------------- table columns (DEV-UserDB, R45)
# overflow() counts a Treeview as SHRINKS: a table narrower than its columns is no cut there, yet without a
# horizontal scroll bar the right columns are cut off unseen (DEV-UserDB USERDB>GUI-2-10). tree_report lists them.
# R45 (KOORDINATION): first a report only; since the list of all windows was empty (TREE_FIT_R45) overflow()
# counts them too, as 'tree(<path>)' rows.

def _tree_columns(tree) -> list:
    """ the shown columns of a Treeview: '#0' when the tree column is shown, then the display columns """
    shown = tree.cget('show')
    shown = [str(x) for x in shown] if isinstance(shown, (tuple, list)) else str(shown).split()
    cols = ['#0'] if 'tree' in shown or not shown else []
    display = tree.cget('displaycolumns')
    if isinstance(display, str):
        display = (display,)
    display = list(display or ())
    if not display or display == ['#all']:
        display = list(tree.cget('columns') or ())
    return cols + [str(c) for c in display]


def _has_xscroll(tree) -> bool:
    try:
        return bool(str(tree.cget('xscrollcommand')).strip())
    except tk.TclError:
        return False


def tree_cuts(top) -> list:
    """ [(tree path, sum of column widths, tree width)] of every mapped Treeview in the current tab selection whose
    shown columns are wider than the table (more than TOLERANCE) and that has no horizontal scrolling """
    top.update_idletasks()
    out = []
    for widget in _walk(top):
        if widget.winfo_class() != 'Treeview' or _has_xscroll(widget):
            continue
        try:
            total = sum(int(widget.column(col, 'width')) for col in _tree_columns(widget))
            width = widget.winfo_width()
        except (tk.TclError, ValueError):
            continue
        if width > 1 and total - width > TOLERANCE:
            out.append((str(widget), total, width))
    return out


def tree_report(top, sizes=SIZES) -> list:
    """ [{'size', 'tab', 'where', 'columns', 'width', 'dx'}] for every tab and size (see tree_cuts) """
    rows = []
    old = top.geometry()
    try:
        for width, height in sizes:
            top.geometry(f'{width}x{height}')
            settle(top)
            for path in each_tab(top):
                top.update_idletasks()
                for where, total, tree_w in tree_cuts(top):
                    rows.append({'size': f'{width}x{height}', 'tab': ' > '.join(path), 'where': where,
                                 'columns': total, 'width': tree_w, 'dx': total - tree_w})
    finally:
        try:
            top.geometry(old)
            settle(top)                 # R83: the old size applied before the caller measures (see fit_report)
        except tk.TclError:
            pass                        # window closed meanwhile
    return rows


def tree_line(name: str, row: dict) -> str:
    """ TREE <window> <size> <tab> <where> columns <sum> in <width> +dx """
    return (f"TREE {name} {row['size']} [{row['tab'] or '-'}] {row['where']} "
            f"columns {row['columns']} in {row['width']} +{row['dx']}x")


# ---------------------------------------------------------------------- form scroll bars (user 22.12.)
# "No scroll bars in any window, only where it cannot be avoided (lists, tables, text)": a form scroll container is
# any Canvas with an embedded window (ScrollFrame, statistics ScrollArea, the hand-made canvas scrollers) - lists,
# tables and text fields are no Canvas. Charts (matplotlib) have no embedded window.

def form_scrolls(top) -> list:
    """ [(canvas path, content w, content h, view w, view h)] of every mapped form scroll container in the
    current tab selection, whether it has to scroll now or not """
    top.update_idletasks()
    out = []
    for widget in _walk(top):
        if not isinstance(widget, tk.Canvas):
            continue
        try:
            items = [i for i in widget.find_all() if widget.type(i) == 'window']
            inner = [widget.nametowidget(widget.itemcget(i, 'window')) for i in items]
        except (tk.TclError, KeyError):
            continue
        inner = [w for w in inner if w is not None]
        if not inner:
            continue
        cw = max(w.winfo_reqwidth() for w in inner)
        ch = max(w.winfo_reqheight() for w in inner)
        out.append((str(widget), cw, ch, widget.winfo_width(), widget.winfo_height()))
    return out


def scroll_report(top, sizes=SIZES) -> list:
    """ [{'size', 'tab', 'where', 'dx', 'dy', 'scrolls'}] for every form scroll container, every tab and size;
    dx/dy = content minus view (negative: room left); scrolls = it shows a scroll bar now """
    rows = []
    old = top.geometry()
    try:
        for width, height in sizes:
            top.geometry(f'{width}x{height}')
            settle(top)
            for path in each_tab(top):
                top.update_idletasks()
                for where, cw, ch, vw, vh in form_scrolls(top):
                    dx, dy = cw - vw, ch - vh
                    rows.append({'size': f'{width}x{height}', 'tab': ' > '.join(path), 'where': where,
                                 'dx': dx, 'dy': dy, 'scrolls': dx > TOLERANCE or dy > TOLERANCE})
    finally:
        try:
            top.geometry(old)
            settle(top)                 # R83: the old size applied before the caller measures (see fit_report)
        except tk.TclError:
            pass                        # window closed meanwhile
    return rows


def scroll_line(name: str, row: dict) -> str:
    """ SCROLL <window> <size> <tab> <where> <dx>x <dy>y BAR|room """
    return (f"SCROLL {name} {row['size']} [{row['tab'] or '-'}] {row['where']} "
            f"{row['dx']:+d}x {row['dy']:+d}y {'BAR' if row['scrolls'] else 'room'}")


# ---------------------------------------------------------------------- wider fonts (KOORDINATION 22.12.)
# The limits depend on the font: a host with other fonts ('vps', 296 fonts) failed fit tests that pass here.
# Tests and the smoke check with reserve: POPT_FIT_FONT_SCALE=1.1 makes the Tk named fonts 10 % larger.
FONT_SCALE_ENV = 'POPT_FIT_FONT_SCALE'
NAMED_FONTS = ('TkDefaultFont', 'TkTextFont', 'TkFixedFont', 'TkMenuFont', 'TkHeadingFont', 'TkCaptionFont',
               'TkSmallCaptionFont', 'TkIconFont', 'TkTooltipFont')


def font_scale(default: float = 1.0) -> float:
    import os
    try:
        value = float(os.environ.get(FONT_SCALE_ENV, '') or default)
    except ValueError:
        return default
    return value if 0.5 <= value <= 2.0 else default


def scale_fonts(root, factor: float = None) -> float:
    """ the Tk named fonts of root times factor (default: POPT_FIT_FONT_SCALE); returns the factor used.
    Sizes keep their sign (negative = pixels). Test and smoke helper only. """
    import tkinter.font as tkfont
    factor = font_scale() if factor is None else factor
    if factor == 1.0:
        return factor
    for name in NAMED_FONTS:
        try:
            # Font(name=, exists=True) instead of nametofont(root=) (Python 3.10+; PoPT runs from 3.8)
            font = tkfont.Font(root=root, name=name, exists=True)
        except tk.TclError:
            continue
        size = int(font.cget('size'))
        if size:
            new = int(round(abs(size) * factor)) or 1
            font.configure(size=new if size > 0 else -new)
    return factor
