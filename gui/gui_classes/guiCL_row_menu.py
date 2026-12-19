"""Right-click menu for a ttk.Treeview (DEV-GUI RM1). Rules and entry format: gui/gui_classes/row_menu_model.py.

    RowMenu(tree, entries, tr)          tr: str key -> text (e.g. lambda k: get_strTab(k, lang))

Right click (Button-3; on macOS also Button-2) on a row opens the menu for that row without changing the
selection. Copy goes to the clipboard of the tree's application.
"""
import tkinter as tk

from gui.gui_classes.row_menu_model import resolve


class RowMenu:
    def __init__(self, tree, entries, tr, columns=None):
        self._tree = tree
        self._entries = list(entries)
        self._tr = tr
        self._columns = columns            # columns for "copy rows"; default: the shown columns
        self._menu = tk.Menu(tree, tearoff=0)
        self.last_iid = ''
        tree.bind('<Button-3>', self._popup, add='+')
        try:
            if tree.tk.call('tk', 'windowingsystem') == 'aqua':
                tree.bind('<Button-2>', self._popup, add='+')
        except tk.TclError:
            pass

    # ------------------------------------------------------------------ data
    def _copy_columns(self):
        if self._columns:
            return list(self._columns)
        shown = self._tree.cget('displaycolumns')
        if not shown or shown in ('#all', ('#all',)):
            return list(self._tree.cget('columns'))
        return list(shown) if not isinstance(shown, str) else shown.split()

    def _row_values(self, iid):
        cols = self._copy_columns()
        return [self._tree.set(iid, c) for c in cols]

    def lines(self, iid):
        """resolve() result for a row (also used by tests)."""
        values = dict(self._tree.set(iid))
        values['#iid'] = iid
        selection = self._tree.selection()
        rows_iids = [i for i in selection] if iid in selection else [iid]
        rows_iids.sort(key=self._tree.index)
        return resolve(self._entries, values, self._tr, [self._row_values(i) for i in rows_iids])

    # ------------------------------------------------------------------ menu
    def copy(self, text: str):
        self._tree.clipboard_clear()
        self._tree.clipboard_append(text)

    def _run(self, kind, payload):
        if kind == 'copy':
            self.copy(payload)
        elif kind == 'action':
            callback, value = payload
            callback(value)

    def build(self, iid):
        self._menu.delete(0, tk.END)
        for kind, label, enabled, payload in self.lines(iid):
            if kind == 'sep':
                self._menu.add_separator()
                continue
            self._menu.add_command(label=label, state=tk.NORMAL if enabled else tk.DISABLED,
                                   command=lambda k=kind, p=payload: self._run(k, p))
        return self._menu

    def _popup(self, event):
        iid = self._tree.identify_row(event.y)
        if not iid:
            return
        self.last_iid = iid
        menu = self.build(iid)
        try:
            menu.tk_popup(event.x_root, event.y_root)
        finally:
            menu.grab_release()
        return 'break'


def open_userdb(gui_root, call: str):
    """Shared action: user database window at this call (the window falls back to the call without SSID)."""
    call = str(call or '').strip().rstrip('*').upper()
    if call:
        gui_root.toplevel_manager.open_user_db_win(ent_key=call)
