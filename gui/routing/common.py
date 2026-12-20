"""Shared helpers for the routing GUI: formatters, theme-aware state colours, sortable table."""
from __future__ import annotations
import time
import tkinter as tk
from tkinter import ttk

from cfg.popt_config import POPT_CFG
from core.routing.constants import rtt2qual
from fnc.str_fnc import get_strTab
from gui.gui_classes.guiCL_tables import bind_deselect
from gui.routing.status_model import link_state

# State colours (light theme, dark theme). Colour is never the only signal: every
# state also has a symbol and a text (BERICHT_PHASE6.md section 6).
STATE_COLORS = {
    'up':     ('#1d6b3a', '#7fcf95'),     # connected / ok
    'wait':   ('#9a5b00', '#f2b955'),     # set-up, choke, warning
    'down':   ('#a8231a', '#ff8f85'),     # disconnected, error, rejected
    'static': ('#34588a', '#94b8e8'),     # local, static, kernel
    'off':    ('#7c7c7c', '#9d9d9d'),     # disabled, stale
    'own':    ('#0e6670', '#62c7d1'),     # own node, selected path
    'hidden': ('#6a4fa0', '#b9a3e6'),     # hidden destination
    'probation': ('#5d7314', '#c2dc6a'),  # route check: released way on probation
}
STATE_SYMBOL = {'up': '●', 'wait': '◐', 'down': '✕', 'static': '■', 'off': '○', 'own': '◆', 'hidden': '●',
                'probation': '◑'}
LINK_STATE_TAG = {'up': 'up', 'static': 'static', 'connecting': 'wait', 'down': 'down'}


def get_str(key: str) -> str:
    """Routing GUI texts from the PoPT string table (cfg/string_tab_routing.py)."""
    return get_strTab(key, POPT_CFG.get_guiCFG_language())


def is_dark(widget) -> bool:
    """True when the active ttk theme has a dark background."""
    try:
        style = ttk.Style(widget)
        background = style.lookup('TFrame', 'background') or widget.winfo_toplevel().cget('background')
        red, green, blue = widget.winfo_rgb(background)
    except (tk.TclError, ValueError):
        return False
    return (0.299 * red + 0.587 * green + 0.114 * blue) / 65535 < 0.5


def theme_background(widget) -> str:
    """Background of the active ttk theme (for tk.Canvas / tk.Text, which ttk does not style)."""
    try:
        return ttk.Style(widget).lookup('TFrame', 'background') or widget.winfo_toplevel().cget('background')
    except tk.TclError:
        return ''


def theme_foreground(widget) -> str:
    """Text colour of the active ttk theme (tk.Canvas texts default to black)."""
    try:
        return ttk.Style(widget).lookup('TLabel', 'foreground') or ('#e6e6e6' if is_dark(widget) else '#000000')
    except tk.TclError:
        return '#000000'


def palette(widget) -> dict:
    index = 1 if is_dark(widget) else 0
    return {name: colors[index] for name, colors in STATE_COLORS.items()}


def map_palette() -> dict:
    """Colours for the map: the OSM tiles stay light in every theme, so the dark-on-light
    colours of the light palette are used there."""
    return {name: colors[0] for name, colors in STATE_COLORS.items()}


def peer_tag(peer: dict) -> str:
    if not peer.get('enabled', True):
        return 'off'
    return LINK_STATE_TAG.get(link_state(peer), 'down')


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


def fmt_bytes(num: int) -> str:
    num = int(num or 0)
    if num < 10000:
        return f'{num} B'
    if num < 10_000_000:
        return f'{num / 1024:.1f} kB'
    return f'{num / 1048576:.1f} MB'


def node_name(alias: str, call: str) -> str:
    return f'{alias}:{call}' if alias else call


class SortableTree(ttk.Frame):
    """Treeview with scrollbars, sortable columns and stable row ids (no flicker on refresh).
    columns: (key, string-table key or text, width[, anchor])."""

    def __init__(self, master, columns: list[tuple], height=10, show='headings', translate=True):
        super().__init__(master)
        self._getTabStr = lambda str_k: get_strTab(str_k, POPT_CFG.get_guiCFG_language())
        self.tree = ttk.Treeview(self, columns=[c[0] for c in columns], show=show, height=height)
        ysb = ttk.Scrollbar(self, orient=tk.VERTICAL, command=self.tree.yview)
        xsb = ttk.Scrollbar(self, orient=tk.HORIZONTAL, command=self.tree.xview)
        self.tree.configure(yscrollcommand=ysb.set, xscrollcommand=xsb.set)
        bind_deselect(self.tree)        # GUI-50: same deselect in every table
        self.tree.grid(row=0, column=0, sticky='nsew')
        ysb.grid(row=0, column=1, sticky='ns')
        xsb.grid(row=1, column=0, sticky='ew')
        self.rowconfigure(0, weight=1)
        self.columnconfigure(0, weight=1)
        self._sort = (None, False)
        self._values = {}           # iid -> (values, tags) last written (only changes are written)
        for key, title, width, *anchor in columns:
            text = self._getTabStr(title) if translate and title.startswith('rt_') else title
            self.tree.heading(key, text=text, command=lambda k=key: self._sort_by(k))
            self.tree.column(key, width=width, minwidth=30, anchor=anchor[0] if anchor else tk.W, stretch=True)
        self.apply_palette()

    def apply_palette(self):
        for tag, color in palette(self).items():
            self.tree.tag_configure(tag, foreground=color)

    def set_rows(self, rows: list[tuple]):
        """rows: (iid, values, tags)"""
        tree = self.tree
        wanted = {str(iid) for iid, _v, _t in rows}
        for iid in tree.get_children(''):
            if iid not in wanted:
                tree.delete(iid)
                self._values.pop(iid, None)
        changed = False
        for iid, values, tags in rows:
            iid = str(iid)
            item = (tuple(str(v) for v in values), tuple(tags))
            if tree.exists(iid):
                if self._values.get(iid) == item:
                    continue
                tree.item(iid, values=values, tags=tags)
            else:
                tree.insert('', tk.END, iid=iid, values=values, tags=tags)
            self._values[iid] = item
            changed = True
        if changed and self._sort[0]:
            self._apply_sort()

    def selected(self) -> str:
        sel = self.tree.selection()
        return sel[0] if sel else ''

    def context_menu(self, items: list[tuple]):
        """Right-click menu on the rows. items: (label, callback(iid)) - see row_menu()."""
        return self.row_menu([('action', label, callback) for label, callback in items])

    def row_menu(self, entries: list):
        """RM4 right-click menu (gui/gui_classes/row_menu_model.py): opening it does not change the
        selection; choosing an action selects the row under the mouse first and then calls
        callback(iid), so actions written for the selection (the buttons) act on that row.
        entries: ('copy', key, column[, transform]), ('copy_rows', key), ('sep',),
        ('action', key, callback(iid)[, enabled(values)]); keys rt_*/rm_* are translated."""
        from gui.gui_classes.guiCL_row_menu import RowMenu
        get = self._getTabStr

        def tr(key):
            return get(key) if key.startswith(('rt_', 'rm_')) else key

        def wrap(ent):
            if ent[0] != 'action':
                return ent
            callback = ent[2]
            enabled = ent[3] if len(ent) > 3 else None
            return 'action', ent[1], lambda iid, c=callback: self._act_on(iid, c), '#iid', enabled
        self.menu = RowMenu(self.tree, [wrap(e) for e in entries], tr)
        return self.menu

    def _act_on(self, iid: str, callback):
        if not iid or not self.tree.exists(iid):
            return
        self.tree.selection_set(iid)
        self.tree.focus(iid)
        self.tree.see(iid)
        callback(iid)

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


class LogText(ttk.Frame):
    """Read-only text with scrollbars that only appends (monitor, change log)."""

    def __init__(self, master, height=10, max_lines=3000, width=80, wrap=tk.NONE):
        super().__init__(master)
        self.text = tk.Text(self, height=height, width=width, wrap=wrap, font='TkFixedFont')
        ysb = ttk.Scrollbar(self, orient=tk.VERTICAL, command=self.text.yview)
        xsb = ttk.Scrollbar(self, orient=tk.HORIZONTAL, command=self.text.xview)
        self.text.configure(yscrollcommand=ysb.set, xscrollcommand=xsb.set)
        self.text.grid(row=0, column=0, sticky='nsew')
        ysb.grid(row=0, column=1, sticky='ns')
        xsb.grid(row=1, column=0, sticky='ew')
        self.rowconfigure(0, weight=1)
        self.columnconfigure(0, weight=1)
        self._max = max_lines
        for tag, color in palette(self).items():
            self.text.tag_configure(tag, foreground=color)

    def append(self, lines: list[tuple]):
        """lines: (text, tag)"""
        if not lines:
            return
        at_end = self.text.yview()[1] > 0.98
        for line, tag in lines:
            self.text.insert(tk.END, line + '\n', tag)
        count = int(self.text.index('end-1c').split('.')[0])
        if count > self._max:
            self.text.delete('1.0', f'{count - self._max}.0')
        if at_end:
            self.text.see(tk.END)

    def set_text(self, text: str):
        """Replace the whole content (detail views); keeps the scroll position."""
        if self.text.get('1.0', 'end-1c') == text:
            return
        pos = self.text.yview()[0]
        self.text.delete('1.0', tk.END)
        self.text.insert(tk.END, text)
        self.text.yview_moveto(pos)

    def clear(self):
        self.text.delete('1.0', tk.END)


class Tooltip:
    """Help text shown while the mouse rests on a widget (theme colours of the window)."""
    DELAY = 600                     # ms

    def __init__(self, widget, text: str, wraplength: int = 360):
        self._widget, self._text, self._wrap = widget, text, wraplength
        self._after = None
        self._tip = None
        widget.bind('<Enter>', self._schedule, add='+')
        widget.bind('<Leave>', self._hide, add='+')
        widget.bind('<ButtonPress>', self._hide, add='+')

    def set_text(self, text: str):
        """New help text (shown from the next hover on)."""
        self._text = text

    def _schedule(self, _event=None):
        self._cancel()
        self._after = self._widget.after(self.DELAY, self._show)

    def _cancel(self):
        if self._after is not None:
            try:
                self._widget.after_cancel(self._after)
            except tk.TclError:
                pass
            self._after = None

    def _show(self):
        self._after = None
        if self._tip is not None or not self._text:
            return
        try:
            x = self._widget.winfo_rootx() + 12
            y = self._widget.winfo_rooty() + self._widget.winfo_height() + 4
            tip = tk.Toplevel(self._widget)
            tip.wm_overrideredirect(True)
            tip.wm_geometry(f'+{x}+{y}')
            frame = ttk.Frame(tip, padding=6, relief=tk.SOLID, borderwidth=1)
            frame.pack()
            ttk.Label(frame, text=self._text, wraplength=self._wrap, justify=tk.LEFT).pack()
            self._tip = tip
        except tk.TclError:
            self._tip = None

    def _hide(self, _event=None):
        self._cancel()
        if self._tip is not None:
            try:
                self._tip.destroy()
            except tk.TclError:
                pass
            self._tip = None
