"""Small table helpers for existing ttk.Treeview widgets (DEV-GUI G3, Cleanup AP-13e – first part).

The Cleanup draft (``entwurf/gui_tables.py``) builds its own Treeview; the PoPT windows already have theirs
(columns, headings, bindings). These helpers wrap an existing Treeview, so the layout stays as it is.
Tk thread only.
"""
from collections import deque
from typing import Iterable, Optional, Sequence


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


def bind_deselect(tree, on_clear=None):
    """Same way to deselect in every table: click on the selected row, click below the rows, or Esc.
    A double click on a row still reaches its own <Double-1> binding (Tk takes the more specific one)."""
    def press(event):
        sel = tree.selection()
        if not deselect_on_click(tree.identify_region(event.x, event.y), tree.identify_row(event.y),
                                 sel, int(getattr(event, 'state', 0) or 0)):
            return None
        tree.focus_set()                # Esc works afterwards as well
        clear_selection(tree, on_clear)
        return 'break'                  # the class binding would select the row again

    tree.bind('<Button-1>', press, add='+')
    tree.bind('<Escape>', lambda _e: clear_selection(tree, on_clear), add='+')
