"""Shared helpers for the routing GUI: formatters, theme-aware state colours, sortable table."""
from __future__ import annotations
import time
import tkinter as tk
from tkinter import ttk

from cfg.popt_config import POPT_CFG
from core.routing.constants import rtt2qual
from fnc.str_fnc import get_strTab
from gui.gui_classes.guiCL_tables import bind_deselect
from gui.gui_classes.guiCL_tooltip import Tooltip, HeadingTip, tip_colors   # shared tooltip (PRIO 40); routing users import it here
from gui.gui_classes.tooltip_model import tip_position
from gui.routing.param_tips import tip as param_tip_text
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
ROWS_BLOCK = 1000           # PRIO 167 (R80): table rows per Tk round in set_rows_blocks
BLOCK_POLL_MS = 20         # how often a waiting block looks again
BLOCK_WAIT_MAX_S = 2.0     # s: a block waits at most this long for busy()
LINK_STATE_TAG = {'up': 'up', 'static': 'static', 'connecting': 'wait', 'down': 'down'}


def get_str(key: str) -> str:
    """Routing GUI texts from the PoPT string table (cfg/string_tab_routing.py)."""
    return get_strTab(key, POPT_CFG.get_guiCFG_language())


def param_tip(key: str, *widgets):
    """Tooltip from the router parameter reference (core/routing/param_doc) on each widget; the text is
    read when the tip opens, so it follows a language change. Unknown key: no tip."""
    for widget in widgets:
        Tooltip(widget, lambda: param_tip_text(key, POPT_CFG.get_guiCFG_language()))


def heading_tips(table, keys: dict):
    """Parameter tooltips on the column headings of a SortableTree: {column: parameter key}."""
    return HeadingTip(table.tree, lambda col: param_tip_text(keys.get(col, ''), POPT_CFG.get_guiCFG_language()))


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
        """rows: (iid, values, tags); rows not in it go"""
        self._fill_gen = getattr(self, '_fill_gen', 0) + 1     # the rest of a set_rows_blocks still on its way goes
        self.keep_only(iid for iid, _v, _t in rows)
        self.add_rows(rows)

    def set_rows_blocks(self, rows: list, done=None, busy=None, block: int = ROWS_BLOCK):
        """ PRIO 167 (R80): set_rows, but over `block` rows put in by blocks, one per Tk round - the Tk thread never
        fills thousands at a stretch (x50: 9100 node rows were 0.6 s). A newer set_rows / set_rows_blocks drops the
        rest of an older one. busy(): a block waits while it is true (the window's helper thread holds the GIL),
        at most BLOCK_WAIT_MAX_S. done() once the last row is in (at once for a small table) """
        self._fill_gen = gen = getattr(self, '_fill_gen', 0) + 1
        if len(rows) <= block:
            self.keep_only(iid for iid, _v, _t in rows)
            self.add_rows(rows)
            if done is not None:
                done()
            return
        self.keep_only(iid for iid, _v, _t in rows)
        changed = [False]

        def step(start, since):
            if gen != self._fill_gen:
                return                  # a newer table fills the list
            try:
                if busy is not None and busy() and time.monotonic() - since < BLOCK_WAIT_MAX_S:
                    self.tree.after(BLOCK_POLL_MS, step, start, since)
                    return
                end = start + block
                changed[0] = self.add_rows(rows[start:end], sort=False) or changed[0]
                if end < len(rows):
                    self.tree.after(1, step, end, time.monotonic())
                    return
                if changed[0] and self._sort[0]:
                    self._apply_sort()
            except tk.TclError:
                return                  # the table is gone meanwhile (window closed)
            if done is not None:
                done()
        step(0, time.monotonic())

    def keep_only(self, iids):
        """rows whose iid is not in iids go (a table put in by chunks: keep_only, then add_rows, TW-P147-8)"""
        tree = self.tree
        wanted = {str(iid) for iid in iids}
        for iid in tree.get_children(''):
            if iid not in wanted:
                tree.delete(iid)
                self._values.pop(iid, None)

    def add_rows(self, rows: list[tuple], sort: bool = True):
        """rows: (iid, values, tags) added or changed, the others stay"""
        tree = self.tree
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
        if sort and changed and self._sort[0]:
            self._apply_sort()
        return changed

    def selected(self) -> str:
        sel = self.tree.selection()
        return sel[0] if sel else ''

    def context_menu(self, items: list[tuple]):
        """Right-click menu on the rows. items: (label, callback(iid)) - see row_menu()."""
        return self.row_menu([('action', label, callback) for label, callback in items])

    def call_entries(self, window, column: str, show_node: bool = True) -> list:
        """PRIO 67 stage 2: row menu entries for a call column ('ALIAS:CALL' is cut to the call): show the
        node in Netz › Netzübersicht, only this node in the frame monitor, the station monitor. They only show
        or filter; greyed out on an empty cell."""
        from gui.gui_classes.row_menu_model import call_from_shown, is_empty

        def call_of(iid):
            return call_from_shown(self.tree.set(iid, column)).upper()

        def has_call(values):
            return not is_empty(values.get(column)) and bool(call_from_shown(values.get(column)))
        entries = [('action', 'rt_rm_show_node', lambda iid: window.show_node(call_of(iid)), has_call)] \
            if show_node else []
        return entries + [
            ('action', 'rt_rm_monitor_node', lambda iid: window.monitor_node(call_of(iid)), has_call),
            ('action', 'sm_menu', lambda iid: window.station_monitor(call_of(iid)), has_call)]

    def heading_tips(self, tips: dict) -> HeadingTooltip:
        """Tooltips on column headings. tips: column key -> text (or function returning it)."""
        return HeadingTooltip(self.tree, tips)

    def row_menu(self, entries: list):
        """RM4 right-click menu (gui/gui_classes/row_menu_model.py): opening it does not change the
        selection; choosing an action selects the row under the mouse first and then calls
        callback(iid), so actions written for the selection (the buttons) act on that row.
        entries: ('copy', key, column[, transform]), ('copy_rows', key), ('sep',),
        ('action', key, callback(iid)[, enabled(values)]), ('cascade', key, entries or entries()); keys rt_*/rm_*
        are translated."""
        from gui.gui_classes.guiCL_row_menu import RowMenu
        from gui.gui_classes.row_menu_model import sub_entries
        get = self._getTabStr

        def tr(key):
            return get(key) if key.startswith(('rt_', 'rm_', 'sm_', 'cm_')) else key     # cm_: PRIO 149 call menu

        def wrap(ent):
            if ent[0] == 'cascade':                 # PRIO 165: its actions act on the row like the others
                return 'cascade', ent[1], lambda subs=ent[2]: [wrap(e) for e in sub_entries(subs)]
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

    def set_sort(self, key, reverse: bool = False):
        """Sort by column key (stays when rows change, like a click on the heading)."""
        self._sort = (key, bool(reverse))
        self._apply_sort()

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


class HeadingTooltip(Tooltip):
    """Tooltip for single column headings of a Treeview: shown while the mouse rests on a heading that has
    a text in tips (column key -> text or function), placed below that heading. Keyboard focus shows nothing."""

    def __init__(self, tree: ttk.Treeview, tips: dict):
        self._tips = dict(tips)
        self._col = ''
        super().__init__(tree, self._col_text, focus=False)
        tree.bind('<Motion>', self._on_motion, add='+')

    def _col_text(self):
        text = self._tips.get(self._col, '')
        return text() if callable(text) else text

    def _column_at(self, x: int, y: int) -> str:
        tree = self._widget
        try:
            if tree.identify_region(x, y) != 'heading':
                return ''
            col = tree.identify_column(x)               # '#1' ... in display order
            names = tree['displaycolumns']
            if not names or names[0] == '#all':
                names = tree['columns']
            idx = int(col.lstrip('#')) - 1
            return names[idx] if 0 <= idx < len(names) else ''
        except (tk.TclError, ValueError):
            return ''

    def _on_motion(self, event):
        col = self._column_at(event.x, event.y)
        if col == self._col:
            return
        self._col = col
        self._hide()
        if col in self._tips:
            self._schedule()

    def _schedule(self, _event=None, delay=None):
        if self._col in self._tips:
            super()._schedule(_event, delay)

    def _show(self):
        self._after = None
        text = self.text
        tree = self._widget
        if self._tip is not None or not text:
            return
        try:
            if not tree.winfo_viewable():
                return
            x = tree.winfo_pointerx()
            bbox_y = tree.winfo_rooty()
            tip = tk.Toplevel(tree)
            tip.wm_overrideredirect(True)
            tip.withdraw()
            fg, bg = tip_colors(tree)
            tip.configure(background=fg)
            self._label = tk.Label(tip, text=text, wraplength=self._wrap, justify=tk.LEFT, foreground=fg,
                                   background=bg, font='TkDefaultFont', padx=6, pady=4)
            self._label.pack(padx=1, pady=1)
            tip.update_idletasks()
            head_h = 24                                 # ttk heading row; the tip must not cover it
            x, y = tip_position(x - 12, bbox_y, head_h, tip.winfo_reqwidth(), tip.winfo_reqheight(),
                                tree.winfo_screenwidth(), tree.winfo_screenheight())
            tip.wm_geometry(f'+{x}+{y}')
            tip.deiconify()
            self._tip = tip
        except tk.TclError:
            self._tip = self._label = None

    def _hide(self, _event=None):
        if _event is not None and getattr(_event, 'type', None) == tk.EventType.Leave:
            self._col = ''
        super()._hide(_event)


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
