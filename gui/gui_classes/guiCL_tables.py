"""Small table helpers for existing ttk.Treeview widgets (DEV-GUI G3, Cleanup AP-13e – first part).

The Cleanup draft (``entwurf/gui_tables.py``) builds its own Treeview; the PoPT windows already have theirs
(columns, headings, bindings). These helpers wrap an existing Treeview, so the layout stays as it is.
Tk thread only.
"""
import tkinter as tk
from collections import deque
from typing import Iterable, Optional, Sequence

from gui.gui_classes.guiCL_bind import bind_class_owned


class BoundedTree:
    """Treeview with at most ``max_rows`` rows, newest on top; the oldest row goes first.

    Rows are trimmed by insertion order, not by display order (the user may have sorted the table).
    """

    def __init__(self, tree, max_rows: int):
        self.tree = tree
        self.max_rows = max(1, int(max_rows))
        self._iids = deque()            # insertion order, oldest left

    def __len__(self):
        return len(self._iids)

    def clear(self):
        children = self.tree.get_children()
        if children:
            self.tree.delete(*children)
        self._iids.clear()

    def add(self, values: Sequence, image=None, tags: tuple = ()) -> str:
        """Insert one row on top and drop the oldest rows above the limit."""
        kw = {'values': list(values), 'tags': tags}
        if image:
            kw['image'] = image
        iid = self.tree.insert('', 0, **kw)
        self._iids.append(iid)
        self._trim()
        return iid

    def fill(self, rows: Iterable[tuple]):
        """Clear and insert ``(values, image, tags)`` rows, oldest first (the newest ends up on top)."""
        self.clear()
        for values, image, tags in rows:
            self.add(values, image, tags)

    def _trim(self):
        drop = []
        while len(self._iids) > self.max_rows:
            drop.append(self._iids.popleft())
        if drop:
            exists = [i for i in drop if self.tree.exists(i)]
            if exists:
                self.tree.delete(*exists)


# ------------------------------------------------------------------ pages (R69, KOORDINATION: load more at the end)
PAGE_ROWS = 250             # rows a paged table shows at first, and adds each time its view reaches the end
AT_END = 0.999              # yview()[1] from here on: the last shown row is in view


class PagedTree:
    """Treeview showing a long row list one page at a time: the first ``page`` rows, a page more each time the
    view reaches the end (scrolled down, or all shown rows fit in). The rows are the window's own data - nothing
    is asked from the core while scrolling, so the Tk thread never waits; the next page goes in at the next idle
    moment. A new row list keeps the pages already loaded, the selection (by ``key`` column) and the scroll
    position. Rows: ``(values, image, tags)``; image may be a function (called when its row goes in). Tk thread only.
    on_end(): the view reached the end and every row is shown - the window may fetch older rows (V1, R70: the
    connect history from the database), without waiting; it shows them with show() when they come.
    """

    def __init__(self, tree, page: int = PAGE_ROWS, scroll_set=None, key: Optional[str] = None, on_end=None):
        self.tree = tree
        self.page = max(1, int(page))
        self._scroll_set = scroll_set   # the scrollbar's set (the tree's yscrollcommand goes through here)
        self._key = key                 # column that names a row (selection kept over a new row list)
        self._rows = []
        self._shown = 0                 # rows in the tree
        self._want = self.page          # rows to show: grows by a page at the end
        self._idle = None
        self._on_end = on_end
        tree.configure(yscrollcommand=self._on_yscroll)

    def __len__(self):
        return len(self._rows)

    @property
    def shown(self) -> int:
        return self._shown

    def has_more(self) -> bool:
        return self._shown < len(self._rows)

    def show(self, rows: Iterable[tuple], first_page: bool = False):
        """The table shows ``rows`` (display order) from now on; first_page: back to one page, view on top."""
        rows = list(rows)
        if first_page:
            self._want = self.page
        chosen = self._chosen()
        top = self.tree.yview()[0]
        children = self.tree.get_children()
        if children and not first_page and self._key is None:
            self.tree.delete(*children)
            children = ()
        elif children and first_page:
            self.tree.delete(*children)
            children = ()
        self._rows = rows
        if children:
            # R75 TW-P147-7: the rows in the tree stay, only a changed one is set anew (x20: a rebuild of the
            # page every 2 s was 20-60 ms); the selection follows the key, the view stays
            self._update_shown(children, min(self._want, len(rows)), chosen)
        else:
            self._shown = 0
            self._insert(min(self._want, len(rows)), chosen)
        self.tree.yview_moveto(0.0 if first_page else top)

    def _update_shown(self, children, end: int, chosen: set):
        keep = min(len(children), end)
        col = list(self.tree['columns']).index(self._key)
        selected = []
        for iid, (values, image, tags) in zip(children[:keep], self._rows[:keep]):
            values = list(values)
            item = self.tree.item(iid)
            old = [str(v) for v in item.get('values') or ()]
            if old != [str(v) for v in values] or tuple(item.get('tags') or ()) != tuple(tags or ()):
                if callable(image):
                    image = image()
                self.tree.item(iid, values=values, tags=tags, image=image or '')
            if str(values[col]) in chosen:
                selected.append(iid)
        if len(children) > keep:
            self.tree.delete(*children[keep:])
        if set(selected) != set(self.tree.selection()):
            self.tree.selection_set(selected)     # only a change: <<TreeviewSelect>> draws a path
        self._shown = keep
        if keep < end:
            self._insert(end, chosen)

    def more(self) -> int:
        """One page more (the view reached the end): the number of rows added."""
        if not self.has_more():
            return 0
        before = self._shown
        self._want = self._shown + self.page
        self._insert(min(self._want, len(self._rows)), set())
        return self._shown - before

    def _chosen(self) -> set:
        if self._key is None:
            return set()
        return {self.tree.set(i, self._key) for i in self.tree.selection()}

    def _insert(self, end: int, chosen: set):
        col = None
        if chosen:
            col = list(self.tree['columns']).index(self._key)
        for values, image, tags in self._rows[self._shown:end]:
            if callable(image):
                image = image()             # looked up for the shown rows only
            kw = {'values': list(values), 'tags': tags}
            if image:
                kw['image'] = image
            iid = self.tree.insert('', 'end', **kw)
            if col is not None and str(values[col]) in chosen:
                self.tree.selection_add(iid)
        self._shown = max(self._shown, end)

    def _on_yscroll(self, first, last):
        if self._scroll_set is not None:
            self._scroll_set(first, last)
        if float(last) >= AT_END and (self.has_more() or self._on_end is not None) and self._idle is None:
            self._idle = self.tree.after_idle(self._at_end)

    def _at_end(self):
        self._idle = None
        try:
            if self.tree.yview()[1] < AT_END:      # still at the end once the shown rows are drawn
                return
        except tk.TclError:
            return                                  # the window is gone meanwhile
        if self.has_more():
            self.more()
        elif self._on_end is not None:
            self._on_end()


def feed_rows(entries: Iterable[dict], row_fn, image_tab: Optional[dict], image_key_fn) -> list:
    """``(values, image, tags)`` for BoundedTree from history entries."""
    image_tab = image_tab or {}
    return [(row_fn(ent), image_tab.get(image_key_fn(ent), None), ()) for ent in entries]


# ------------------------------------------------------------------ deselect (KOORDINATION>GUI-50)
SHIFT_MASK, CONTROL_MASK = 0x0001, 0x0004


def deselect_on_click(region: str, row: str, selection: Sequence[str], state: int = 0) -> bool:
    """True when a plain left click should clear the selection (Tk-free): a click on the only
    selected row, or on the empty area below the rows. Shift/Control clicks keep the Treeview's own
    behaviour (extend / toggle), a click on a heading sorts and keeps the selection."""
    if state & (SHIFT_MASK | CONTROL_MASK) or not selection:
        return False
    if region == 'nothing':
        return True
    return region in ('cell', 'tree') and bool(row) and tuple(selection) == (row,)


def clear_selection(tree, on_clear=None):
    """Clear the selection of a Treeview. Its <<TreeviewSelect>> handlers then see an empty
    selection and reset what they show; on_clear() is for anything that is not driven by them."""
    if tree.selection():
        tree.selection_remove(*tree.selection())
    if on_clear is not None:
        on_clear()


DESELECT_DELAY_MS = 550     # longer than Tk's double click time (500 ms): a double click wins


def bind_deselect(tree, on_clear=None):
    """Same way to deselect in every table: click on the selected row, click below the rows, or Esc.

    GUI-56: the click only plans the deselect (DESELECT_DELAY_MS); a double click cancels it, so the
    <Double-1> handlers of the tables (edit, add) still see their row selected. The bindings sit in a
    bindtag of their own right after the widget's tag: a later tree.bind() of a table cannot replace
    them, and the table's own <Double-1> runs first."""
    state = {'after': None}
    tag = f'PoPTDeselect{id(tree)}'

    def cancel():
        if state['after'] is not None:
            try:
                tree.after_cancel(state['after'])
            except Exception:
                pass
            state['after'] = None

    def fire():
        state['after'] = None
        clear_selection(tree, on_clear)

    def press(event):
        cancel()
        sel = tree.selection()
        if not deselect_on_click(tree.identify_region(event.x, event.y), tree.identify_row(event.y),
                                 sel, int(getattr(event, 'state', 0) or 0)):
            return None
        tree.focus_set()                # Esc works afterwards as well
        state['after'] = tree.after(DESELECT_DELAY_MS, fire)
        return 'break'                  # the class binding would select the row again

    def double(_event):
        cancel()                        # it was a double click: keep the row selected
        return None

    def escape(_event):
        cancel()
        clear_selection(tree, on_clear)

    tags = list(tree.bindtags())
    if tag not in tags:
        tags.insert(1, tag)
        tree.bindtags(tuple(tags))
    # PRIO 28: bind_class() keeps its command (and through it the table and its window) until PoPT ends
    bind_class_owned(tree, tag, '<Button-1>', press)
    bind_class_owned(tree, tag, '<Double-1>', double)
    bind_class_owned(tree, tag, '<Escape>', escape)
    tree.bind('<Destroy>', lambda _e: cancel(), add='+')
    return tag
