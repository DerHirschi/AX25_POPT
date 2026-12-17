"""Shared helpers for the routing GUI (no Tk state)."""
import time
import tkinter as tk
from tkinter import ttk

from core.routing.constants import rtt2qual


def fmt_ms(time10: int) -> str:
    """Transport time (10 ms units) as ms text."""
    if not time10:
        return '-'
    return f'{int(time10) * 10}'


def fmt_quality(time10: int) -> str:
    """'ms / NET/ROM quality' like TNN shows L3SRTT."""
    if not time10:
        return '-'
    return f'{int(time10) * 10} ms ({rtt2qual(time10)})'


def fmt_age(ts: float) -> str:
    if not ts:
        return ''
    sec = int(time.time() - ts)
    if sec < 0:
        return ''
    days, rest = divmod(sec, 86400)
    hours, rest = divmod(rest, 3600)
    minutes, sec = divmod(rest, 60)
    if days:
        return f'{days}d,{hours}h'
    if hours:
        return f'{hours}h,{minutes}m'
    return f'{minutes}m,{sec:02d}s'


def fmt_clock(ts: float) -> str:
    return time.strftime('%H:%M:%S', time.localtime(ts)) if ts else ''


class SortableTree(ttk.Frame):
    """Treeview with scrollbars, sortable columns and stable row ids (no flicker on refresh)."""

    def __init__(self, master, columns: list[tuple], height=10, show='headings'):
        super().__init__(master)
        self.tree = ttk.Treeview(self, columns=[c[0] for c in columns], show=show, height=height)
        ysb = ttk.Scrollbar(self, orient=tk.VERTICAL, command=self.tree.yview)
        xsb = ttk.Scrollbar(self, orient=tk.HORIZONTAL, command=self.tree.xview)
        self.tree.configure(yscrollcommand=ysb.set, xscrollcommand=xsb.set)
        self.tree.grid(row=0, column=0, sticky='nsew')
        ysb.grid(row=0, column=1, sticky='ns')
        xsb.grid(row=1, column=0, sticky='ew')
        self.rowconfigure(0, weight=1)
        self.columnconfigure(0, weight=1)
        self._sort = (None, False)
        for key, title, width, *anchor in columns:
            self.tree.heading(key, text=title, command=lambda k=key: self._sort_by(k))
            self.tree.column(key, width=width, minwidth=30, anchor=anchor[0] if anchor else tk.W, stretch=True)
        self.tree.tag_configure('up', foreground='#0a7d00')
        self.tree.tag_configure('down', foreground='#b00000')
        self.tree.tag_configure('wait', foreground='#a06a00')
        self.tree.tag_configure('off', foreground='#808080')
        self.tree.tag_configure('hidden', foreground='#6a4fa0')

    def set_rows(self, rows: list[tuple]):
        """rows: (iid, values, tags)"""
        tree = self.tree
        wanted = {str(iid) for iid, _v, _t in rows}
        for iid in tree.get_children(''):
            if iid not in wanted:
                tree.delete(iid)
        for iid, values, tags in rows:
            iid = str(iid)
            if tree.exists(iid):
                tree.item(iid, values=values, tags=tags)
            else:
                tree.insert('', tk.END, iid=iid, values=values, tags=tags)
        if self._sort[0]:
            self._apply_sort()

    def selected(self) -> str:
        sel = self.tree.selection()
        return sel[0] if sel else ''

    def _sort_by(self, key):
        col, rev = self._sort
        self._sort = (key, not rev if col == key else False)
        self._apply_sort()

    def _apply_sort(self):
        key, rev = self._sort
        tree = self.tree

        def conv(value):
            text = str(value).split(' ')[0]
            try:
                return 0, float(text)
            except ValueError:
                return 1, str(value).upper()
        items = [(conv(tree.set(iid, key)), iid) for iid in tree.get_children('')]
        items.sort(reverse=rev)
        for index, (_v, iid) in enumerate(items):
            tree.move(iid, '', index)
