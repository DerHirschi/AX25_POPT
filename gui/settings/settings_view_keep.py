"""
R73 (user, 2.127.91): after Save the settings window builds its pages again (SettingsMain._reinit_tabs) - Port jumped
back to port 0 and its first inner tab, every other page with tabs to its first tab, lists to their top.
The window now takes the view of each built page before and gives it back when the page is built again:

    capture(top)            {'nb': [selected index of every ttk.Notebook below top, in creation order],
                             'lists': [first visible fraction of every Treeview / Listbox]}
    restore(top, state)     the same tabs again (where the notebook still has that many), the lists scrolled back
                            (after_idle and once more a little later: lists the core fills come late)
    view_of(page) / give_back(page, state)   a page's own view_state() / restore_view(state) if it has them
                            (PortSettingsWin: the port by port_id, then its inner tabs), else capture / restore
"""
import tkinter as tk
from tkinter import ttk

LATE_MS = 300


def _below(top, kinds) -> list:
    out, todo = [], [top]
    while todo:
        widget = todo.pop(0)
        if isinstance(widget, kinds):
            out.append(widget)
        try:
            todo = list(widget.winfo_children()) + todo     # depth first, in creation order
        except tk.TclError:
            pass
    return out


def capture(top) -> dict:
    tabs = []
    for nb in _below(top, ttk.Notebook):
        try:
            tabs.append(nb.index(nb.select()) if nb.select() else None)
        except tk.TclError:
            tabs.append(None)
    lists = []
    for lst in _below(top, (ttk.Treeview, tk.Listbox)):
        try:
            lists.append(float(lst.yview()[0]))
        except (tk.TclError, IndexError, TypeError, ValueError):
            lists.append(None)
    return {'nb': tabs, 'lists': lists}


def restore(top, state) -> None:
    if not isinstance(state, dict):
        return
    for nb, index in zip(_below(top, ttk.Notebook), state.get('nb') or ()):
        try:
            if index is not None and 0 <= index < nb.index('end') and nb.tab(index, 'state') != 'hidden':
                nb.select(index)
        except tk.TclError:
            pass
    tops = list(state.get('lists') or ())
    if not any(tops):
        return

    def scroll():
        for lst, first in zip(_below(top, (ttk.Treeview, tk.Listbox)), tops):
            try:
                if first:
                    lst.yview_moveto(first)
            except tk.TclError:
                pass
    try:
        top.after_idle(scroll)
        top.after(LATE_MS, scroll)
    except tk.TclError:
        pass


def view_of(page):
    own = getattr(page, 'view_state', None)
    try:
        return own() if callable(own) else capture(page)
    except tk.TclError:
        return None


def give_back(page, state) -> None:
    if state is None:
        return
    own = getattr(page, 'restore_view', None)
    try:
        if callable(own):
            own(state)
        else:
            restore(page, state)
    except tk.TclError:
        pass
