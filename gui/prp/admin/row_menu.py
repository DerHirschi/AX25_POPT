"""
PRIO 67 stage 2 (DEV-GUI list PRIO67_STUFE2_LISTEN): right-click entries of the PRP admin tables.

Only open, show or copy (N5): nothing sends, starts, stops or deletes. "Open"/"show" selects the row the way a
left click would; the tab's own <<TreeviewSelect>> handler then shows it. The name column (#0) is not a Treeview
value, so "copy name" copies the item text as the table shows it. The base entries (copy cell / rows) follow.
"""
from gui.gui_classes.guiCL_row_menu import RowMenu
from .theme import tr


def show_row(tree, iid):
    """ select, focus and scroll to a row: the same as a left click on it """
    if iid and tree.exists(iid):
        tree.selection_set(iid)
        tree.focus(iid)
        tree.see(iid)


def copy_text(tree, iid):
    text = tree.item(iid, 'text') if iid and tree.exists(iid) else ''
    if text:
        tree.clipboard_clear()
        tree.clipboard_append(text)


def has_text(tree):
    return lambda values: bool(tree.exists(values.get('#iid', '')) and tree.item(values['#iid'], 'text'))


def show_entry(tree, key, enabled=None):
    return ('action', key, lambda iid: show_row(tree, iid), '#iid', enabled)


def name_entry(tree, key='prpa_rm_copy_name'):
    return ('action', key, lambda iid: copy_text(tree, iid), '#iid', has_text(tree))


def attach(tree, entries):
    """ the RowMenu of a PRP admin table (owner entries first, then the base entries) """
    return RowMenu(tree, entries, tr)
