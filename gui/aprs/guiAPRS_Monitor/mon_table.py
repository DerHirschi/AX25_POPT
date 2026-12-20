"""
    PoPT - APRS monitor: common table (PRIO 23 G3, SKIZZE_APRS_GUI §3.3).

    One base for the monitor tabs (packets, stations, objects, WX, messages, bulletins): column
    definition, rows keyed by station/object (replace through an index instead of a scan, M5), sort
    by number or time with an arrow in the header that stays while new rows come in (M6), the monitor
    filter applied to the rows already shown (M1), a row limit and a row menu.

    Rows keep the packet they were made from, so a changed filter re-decides every row: rows that do not
    match are detached (Treeview.detach), not deleted, and come back when the filter allows them again.
    Tk thread only (the monitor's tasker feeds it).
"""
import tkinter as tk
from bisect import bisect_left
from collections import OrderedDict
from datetime import datetime
from tkinter import ttk

from cfg.popt_config import POPT_CFG
from gui.gui_classes.guiCL_tables import bind_deselect
from fnc.str_fnc import get_strTab, tk_filter_bad_chars

ARROW = {False: ' ▲', True: ' ▼'}


def fmt_rx_time(value, now: datetime = None) -> str:
    """ HH:MM:SS for today, with the date for older times (M2) """
    if not isinstance(value, datetime):
        return str(value or '')
    now = now or datetime.now()
    if value.date() == now.date():
        return value.strftime('%H:%M:%S')
    return value.strftime('%Y-%m-%d %H:%M:%S')


def fmt_km(value) -> str:
    try:
        num = float(value)
    except (TypeError, ValueError):
        return ''
    if num < 0:
        return ''
    return f'{num:.1f}' if num < 10 else f'{num:.0f}'


def sort_value(kind: str, value):
    """ (group, value): numbers/times sort as such, empty values last in both directions """
    if kind == 'num':
        try:
            num = float(value)
        except (TypeError, ValueError):
            return 1, 0.0
        return (1, 0.0) if num < 0 else (0, num)
    if kind == 'time':
        if isinstance(value, datetime):
            return 0, value.timestamp()
        return 1, 0.0
    text = str(value or '')
    return (0, text.upper()) if text else (1, '')


class _Rev:
    """ reverses the order of a sort value (descending sort with bisect, which has no key= before 3.10) """
    __slots__ = ('v',)

    def __init__(self, v):
        self.v = v

    def __lt__(self, other):
        return other.v < self.v

    def __eq__(self, other):
        return self.v == other.v


class Col:
    """ column: id, header (string key or text), width, kind 'text' | 'num' | 'time', stretch, anchor """
    __slots__ = ('id', 'title', 'width', 'kind', 'stretch', 'anchor')

    def __init__(self, col_id, title, width=80, kind='text', stretch=False, anchor='w'):
        self.id, self.title, self.width, self.kind, self.stretch, self.anchor = \
            col_id, title, width, kind, stretch, anchor


class _Row:
    __slots__ = ('iid', 'key', 'raw', 'pack', 'shown', 'seq', 'skey')

    def __init__(self, iid, key, raw, pack, seq=0):
        self.iid, self.key, self.raw, self.pack, self.shown = iid, key, raw, pack, True
        self.seq = seq          # age: higher = newer (also the tie breaker of equal sort values)
        self.skey = None        # its key in _skeys while the table is sorted and the row shown


class MonTable(ttk.Frame):
    def __init__(self, master, columns, keyed=False, max_rows=10000, icons=None, show_icons=True, check_type=True):
        """ columns: [Col]; keyed: rows are replaced by key (station tables), else appended (packets);
        icons: {(symbol_table, symbol): PhotoImage} """
        super().__init__(master)
        self._tr = lambda key: get_strTab(key, POPT_CFG.get_guiCFG_language())
        self.columns = list(columns)
        self._kind = {c.id: c.kind for c in self.columns}
        self.keyed = keyed
        self.check_type = check_type    # False: station/object tables ignore the packet type filter
        self.max_rows = max_rows
        self._icons = icons or {}
        self._rows = OrderedDict()      # iid -> _Row, newest first in iteration order (see _order)
        self._by_key = {}               # key -> iid (M5: replace without a scan)
        self._next_iid = 0
        self._filter = None             # APRSMonFilter or None
        self._sort = (None, False)      # (column id, reverse)
        # GUI>APRS-7 #1: while sorted, the shown rows in display order as two parallel lists; a new row
        # goes to its place by bisect (no full resort under load), full sort only on click / set_filter
        self._skeys = []
        self._siids = []
        self.tree = ttk.Treeview(self, columns=[c.id for c in self.columns],
                                 show='tree headings' if show_icons else 'headings')
        ysb = ttk.Scrollbar(self, orient=tk.VERTICAL, command=self.tree.yview)
        xsb = ttk.Scrollbar(self, orient=tk.HORIZONTAL, command=self.tree.xview)
        self.tree.configure(yscrollcommand=ysb.set, xscrollcommand=xsb.set)
        bind_deselect(self.tree)
        self.tree.grid(row=0, column=0, sticky='nsew')
        ysb.grid(row=0, column=1, sticky='ns')
        xsb.grid(row=1, column=0, sticky='ew')
        self.rowconfigure(0, weight=1)
        self.columnconfigure(0, weight=1)
        if show_icons:
            self.tree.heading('#0', text='')
            self.tree.column('#0', width=34, stretch=False, anchor='w')
        for col in self.columns:
            self.tree.column(col.id, width=col.width, minwidth=30, stretch=col.stretch, anchor=col.anchor)
        self._set_headings()

    # ---------------------------------------------------------------- headings / sort
    def _title(self, col):
        return self._tr(col.title) if '_' in col.title and ' ' not in col.title else col.title

    def _set_headings(self):
        key, rev = self._sort
        for col in self.columns:
            text = self._title(col) + (ARROW[rev] if col.id == key else '')
            self.tree.heading(col.id, text=text, command=lambda c=col.id: self.sort_by(c))

    def sort_by(self, col_id, reverse=None):
        """ click on a header: sort by this column, a second click turns the direction """
        key, rev = self._sort
        if reverse is None:
            reverse = (not rev) if key == col_id else (self._kind.get(col_id) == 'time')
        self._sort = (col_id, reverse)
        self._set_headings()
        self._apply_sort()

    def clear_sort(self):
        self._sort = (None, False)
        self._set_headings()
        self._drop_sorted()
        self._reorder_by_age()

    def _sort_key(self, row):
        """ display order key: values (ascending or descending), empty values last, newest first on ties """
        key, rev = self._sort
        idx = self._col_index(key)
        group, value = sort_value(self._kind.get(key, 'text'), row.raw[idx] if idx is not None else None)
        return group, (_Rev(value) if rev else value), -row.seq

    def _drop_sorted(self):
        self._skeys, self._siids = [], []
        for row in self._rows.values():
            row.skey = None

    def _sorted_remove(self, row):
        if row.skey is None:
            return
        pos = bisect_left(self._skeys, row.skey)
        if pos < len(self._siids) and self._siids[pos] == row.iid:
            del self._skeys[pos]
            del self._siids[pos]
        else:                                   # not expected; stay consistent anyway
            try:
                pos = self._siids.index(row.iid)
                del self._skeys[pos]
                del self._siids[pos]
            except ValueError:
                pass
        row.skey = None

    def _sorted_insert(self, row) -> int:
        row.skey = self._sort_key(row)
        pos = bisect_left(self._skeys, row.skey)
        self._skeys.insert(pos, row.skey)
        self._siids.insert(pos, row.iid)
        return pos

    def _col_index(self, col_id):
        for i, col in enumerate(self.columns):
            if col.id == col_id:
                return i
        return None

    def _apply_sort(self):
        """ full sort: header click and set_filter only """
        if self._sort[0] is None:
            return
        self._drop_sorted()
        ordered = sorted(((self._sort_key(r), r) for r in self._rows.values() if r.shown),
                         key=lambda item: item[0])
        for skey, row in ordered:
            row.skey = skey
        self.tree.set_children('', *[r.iid for _k, r in ordered])   # one Tk call; others are detached
        self._skeys = [k for k, _r in ordered]
        self._siids = [r.iid for _k, r in ordered]

    def _reorder_by_age(self):
        self.tree.set_children('', *[r.iid for r in self._rows.values() if r.shown])

    # ---------------------------------------------------------------- rows
    def _display(self, raw):
        out = []
        for col, value in zip(self.columns, raw):
            if col.kind == 'time':
                out.append(fmt_rx_time(value))
            elif col.kind == 'num' and col.id in ('dist', 'distance', 'km'):
                out.append(fmt_km(value))
            elif isinstance(value, str):
                out.append(tk_filter_bad_chars(value))
            elif value is None:
                out.append('')
            else:
                out.append(value)
        return out

    def add(self, raw, pack=None, key=None, symbol=None):
        """ raw: one value per column (numbers and datetimes as such); pack: the packet for the filter;
        key: station/object id of keyed tables. Newest rows on top (or sorted in). Returns the iid. """
        image = self._icons.get(symbol) if symbol else None
        values = self._display(raw)
        row = None
        if self.keyed and key is not None:
            iid = self._by_key.get(key)
            row = self._rows.get(iid) if iid is not None else None
        if row is not None:
            self._sorted_remove(row)
            self._next_iid += 1
            row.raw, row.pack, row.seq = list(raw), pack, self._next_iid
            self._rows.move_to_end(row.iid, last=False)
            kw = {'values': values}
            if image is not None:
                kw['image'] = image
            self.tree.item(row.iid, **kw)
        else:
            self._next_iid += 1
            iid = f'r{self._next_iid}'
            row = _Row(iid, key, list(raw), pack, self._next_iid)
            self._rows[iid] = row
            self._rows.move_to_end(iid, last=False)
            if key is not None:
                self._by_key[key] = iid
            kw = {'iid': iid, 'values': values}
            if image is not None:
                kw['image'] = image
            self.tree.insert('', 0, **kw)
        self._show_or_hide(row)
        self._trim()
        return row.iid

    def _wanted(self, row) -> bool:
        return self._filter is None or row.pack is None or self._filter.matches(row.pack, self.check_type)

    def _show_or_hide(self, row):
        """ new or updated row: on top, or at its place while sorted, or detached when the filter hides it """
        if self._wanted(row):
            index = self._sorted_insert(row) if self._sort[0] is not None else 0
            self.tree.move(row.iid, '', index)
            row.shown = True
        else:
            self._sorted_remove(row)
            self.tree.detach(row.iid)
            row.shown = False

    def _trim(self):
        while len(self._rows) > self.max_rows:
            iid, row = self._rows.popitem(last=True)          # oldest
            self._sorted_remove(row)
            if row.key is not None and self._by_key.get(row.key) == iid:
                del self._by_key[row.key]
            self.tree.delete(iid)

    def remove_key(self, key):
        iid = self._by_key.pop(key, None)
        if iid is not None:
            row = self._rows.pop(iid, None)
            if row is not None:
                self._sorted_remove(row)
            self.tree.delete(iid)

    def clear(self):
        iids = [iid for iid in self._rows if self.tree.exists(iid)]     # detached rows as well
        self._rows.clear()
        self._by_key.clear()
        self._skeys, self._siids = [], []
        if iids:
            self.tree.delete(*iids)

    def set_filter(self, flt):
        """ apply the monitor filter to every row, also the ones already shown (M1) """
        self._filter = flt if flt is not None and flt.applies_to_tables() else None
        for row in self._rows.values():
            row.shown = self._wanted(row)       # set_children below attaches/detaches in one call
        if self._sort[0] is None:
            self._reorder_by_age()
        else:
            self._apply_sort()                  # sorted order directly (no age order first)

    # ---------------------------------------------------------------- access
    def count(self) -> int:
        return len(self._rows)

    def shown_count(self) -> int:
        return sum(1 for r in self._rows.values() if r.shown)

    def row_pack(self, iid):
        row = self._rows.get(iid)
        return row.pack if row is not None else None

    def row_key(self, iid):
        row = self._rows.get(iid)
        return row.key if row is not None else None

    def selected_packs(self) -> list:
        return [self.row_pack(iid) for iid in self.tree.selection() if self.row_pack(iid) is not None]

    def shown_iids(self) -> list:
        return list(self.tree.get_children(''))

    def column_values(self, col_id) -> list:
        """ display values of a column in the shown order (tests, export) """
        return [self.tree.set(iid, col_id) for iid in self.tree.get_children('')]

    def row_menu(self, entries: list, tr=None):
        """ RM4 row menu (gui/gui_classes/guiCL_row_menu.RowMenu); entries as there """
        from gui.gui_classes.guiCL_row_menu import RowMenu
        self.menu = RowMenu(self.tree, entries, tr or self._tr)
        return self.menu
