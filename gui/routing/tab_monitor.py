"""Area 'Diagnostics' (ROADMAP 6.5.3): frame monitor of the interlinks with filters and a
decoded/hex detail view, the routing change log, and all engine counters.

The trace ring buffer of the engine is collected every 0.5 s (also while the tab is not
visible, so nothing is missed); frames are only decoded while the monitor is visible."""
import tkinter as tk
from collections import deque
from tkinter import ttk

from cfg.popt_config import POPT_CFG
from core.routing.frame_text import PROTOCOLS, classify, describe, hexdump  # noqa: F401
from fnc.str_fnc import get_strTab
from gui.gui_classes.guiCL_bind import trace_owned
from gui.routing.common import SortableTree, LogText, fmt_clock, fmt_age

MAX_ROWS = 2000


class MonitorTab(ttk.Frame):
    parts = ('changes',)
    COLUMNS = [('time', 'rt_col_time', 70, tk.CENTER), ('dir', 'rt_col_direction', 55, tk.CENTER),
               ('link', 'Link', 85), ('port', 'rt_col_port', 40, tk.CENTER),
               ('proto', 'rt_col_protocol', 60, tk.CENTER), ('text', 'rt_col_content', 700)]

    def __init__(self, master, window):
        super().__init__(master)
        self._getTabStr = lambda str_k: get_strTab(str_k, POPT_CFG.get_guiCFG_language())
        self._win = window
        s = self._getTabStr
        bar = ttk.Frame(self)
        bar.pack(fill=tk.X, padx=4, pady=4)
        self._proto = ttk.Combobox(bar, state='readonly', width=9, values=[s(f'rt_proto_{p}') for p in PROTOCOLS])
        self._proto.current(0)
        ttk.Label(bar, text=s('rt_col_protocol') + ':').pack(side=tk.LEFT)
        self._proto.pack(side=tk.LEFT, padx=(2, 8))
        self._direction = ttk.Combobox(bar, state='readonly', width=6, values=('RX+TX', 'RX', 'TX'))
        self._direction.current(0)
        self._direction.pack(side=tk.LEFT, padx=(0, 8))
        ttk.Label(bar, text='Link/Node:').pack(side=tk.LEFT)
        self._filter = tk.StringVar(self)
        ttk.Entry(bar, textvariable=self._filter, width=10).pack(side=tk.LEFT, padx=(2, 8))
        self._pause = tk.BooleanVar(self, value=False)
        ttk.Checkbutton(bar, text=s('rt_pause'), variable=self._pause).pack(side=tk.LEFT)
        ttk.Button(bar, text=s('rt_btn_clear'), command=self._clear).pack(side=tk.RIGHT)
        for widget in (self._proto, self._direction):
            widget.bind('<<ComboboxSelected>>', lambda _e: self._refilter())
        trace_owned(self, self._filter, 'write', lambda *_a: self._refilter())
        pane = ttk.PanedWindow(self, orient=tk.VERTICAL)
        pane.pack(fill=tk.BOTH, expand=True, padx=4)
        self.table = SortableTree(pane, self.COLUMNS, height=16)
        self.table.tree.bind('<<TreeviewSelect>>', lambda _e: self._show_detail())
        self.table.row_menu(self.table.call_entries(window, 'link'))
        self._detail = LogText(pane, height=9)
        pane.add(self.table, weight=3)
        pane.add(self._detail, weight=1)
        self._seq = 0
        self._raw = deque(maxlen=MAX_ROWS)           # (seq, ts, direction, call, port, frame, proto)
        self._shown_upto = 0
        self._lines = {}                             # seq -> decoded line

    def filter_node(self, call: str):
        """Only the frames of this link / node (right-click 'only this node in the monitor')"""
        self._filter.set(str(call or '').strip().upper())

    def _clear(self):
        self._raw.clear()
        self._lines.clear()
        self.table.tree.delete(*self.table.tree.get_children(''))
        self.table._values.clear()
        self._detail.clear()

    @property
    def seq(self) -> int:
        """ sequence number of the last frame taken (routing.frames since=) """
        return self._seq

    def collect(self, fetch, decode: bool):
        """Called by the window every 0.5 s (Tk thread): fetch(since) -> new frames (stream routing.frames)."""
        self.feed(fetch(self._seq), decode)

    def feed(self, trace, decode: bool):
        """ new frames [(seq, ts, dir, call, port, frame)] (Tk thread; PRIO 98: the answer of a query_async) """
        if trace:
            self._seq = trace[-1][0]
            for seq, ts, direction, call, port, frame in trace:
                self._raw.append((seq, ts, direction, call, port, frame, classify(direction, frame)))
        if decode and not self._pause.get():
            self._show_new()

    def _match(self, item) -> bool:
        _seq, _ts, direction, call, _port, frame, proto = item
        wanted = PROTOCOLS[max(0, self._proto.current())]
        if wanted != 'all' and proto != wanted:
            return False
        dir_sel = self._direction.get()
        if dir_sel != 'RX+TX' and not direction.startswith(dir_sel):
            return False
        flt = self._filter.get().strip().upper()
        if flt and flt not in call and flt not in self._line(item).upper():
            return False
        return True

    def _line(self, item) -> str:
        seq = item[0]
        if seq not in self._lines:
            self._lines[seq] = describe(item[2], item[5])
            if len(self._lines) > MAX_ROWS * 2:
                oldest = self._raw[0][0] if self._raw else seq
                self._lines = {k: v for k, v in self._lines.items() if k >= oldest}
        return self._lines[seq]

    def _row(self, item):
        seq, ts, direction, call, port, _frame, proto = item
        tag = 'up' if direction.startswith('RX') else 'static'
        name = self._getTabStr(f'rt_proto_{proto}') if proto in PROTOCOLS else proto
        return str(seq), (fmt_clock(ts), direction, call, f'P{port}', name, self._line(item)), (tag,)

    def _show_new(self):
        tree = self.table.tree
        new = [item for item in self._raw if item[0] > self._shown_upto]
        if not new:
            return
        self._shown_upto = new[-1][0]
        at_end = tree.yview()[1] > 0.98
        for item in new[-400:]:
            if self._match(item):
                iid, values, tags = self._row(item)
                tree.insert('', tk.END, iid=iid, values=values, tags=tags)
        children = tree.get_children('')
        if len(children) > MAX_ROWS:
            tree.delete(*children[:len(children) - MAX_ROWS])
        if at_end and tree.get_children(''):
            tree.see(tree.get_children('')[-1])

    def _refilter(self):
        tree = self.table.tree
        tree.delete(*tree.get_children(''))
        for item in list(self._raw)[-MAX_ROWS:]:
            if self._match(item):
                iid, values, tags = self._row(item)
                tree.insert('', tk.END, iid=iid, values=values, tags=tags)
        self._shown_upto = self._raw[-1][0] if self._raw else 0

    def _show_detail(self):
        iid = self.table.selected()
        item = next((i for i in self._raw if str(i[0]) == iid), None)
        if item is None:
            if not iid:                 # deselected (GUI-50): no old frame stays in the detail
                self._detail.clear()
            return
        seq, ts, direction, call, port, frame, proto = item
        self._detail.set_text(f"#{seq} {fmt_clock(ts)} {direction} {call} P{port} {proto} "
                              f"{len(frame)} Byte\n{self._line(item)}\n\n{hexdump(frame)}")

    def update_snapshot(self, snap):
        pass


class ChangeLogTab(ttk.Frame):
    """Routing table changes, link events, config loads, NRR results (RoutingDB.changes)."""
    parts = ('changes',)

    def __init__(self, master, window):
        super().__init__(master)
        self._getTabStr = lambda str_k: get_strTab(str_k, POPT_CFG.get_guiCFG_language())
        bar = ttk.Frame(self)
        bar.pack(fill=tk.X, padx=4, pady=4)
        ttk.Label(bar, text=self._getTabStr('rt_filter') + ':').pack(side=tk.LEFT)
        self._filter = tk.StringVar(self)
        ttk.Entry(bar, textvariable=self._filter, width=14).pack(side=tk.LEFT, padx=4)
        trace_owned(self, self._filter, 'write', lambda *_a: setattr(self, 'dirty', True))
        self.log = LogText(self, height=20, max_lines=1000)
        self.log.pack(fill=tk.BOTH, expand=True, padx=4)
        self.dirty = False

    def update_snapshot(self, snap):
        flt = self._filter.get().strip().upper()
        lines = [f'{fmt_clock(ts)} {kind:<6} {text}' for ts, kind, text in snap.get('changes', [])
                 if not flt or flt in text.upper() or flt in kind.upper()]
        self.log.set_text('\n'.join(lines))
        self.log.text.see(tk.END)


class CountersTab(ttk.Frame):
    """Engine counters, bridge statistics and per-link statistics."""
    parts = ('status', 'peers')

    def __init__(self, master, window):
        super().__init__(master)
        self._getTabStr = lambda str_k: get_strTab(str_k, POPT_CFG.get_guiCFG_language())
        cols = [('name', 'rt_col_counter', 220), ('value', 'rt_col_value', 100, tk.E)]
        pane = ttk.PanedWindow(self, orient=tk.HORIZONTAL)
        pane.pack(fill=tk.BOTH, expand=True, padx=4, pady=4)
        left = ttk.Frame(pane)
        ttk.Label(left, text=self._getTabStr('rt_diag_engine_counters')).pack(anchor='w')
        self.engine = SortableTree(left, cols, height=18)
        self.engine.pack(fill=tk.BOTH, expand=True)
        right = ttk.Frame(pane)
        ttk.Label(right, text=self._getTabStr('rt_diag_bridge')).pack(anchor='w')
        self.bridge = SortableTree(right, cols, height=6)
        self.bridge.pack(fill=tk.BOTH, expand=True)
        ttk.Label(right, text=self._getTabStr('rt_diag_runtime')).pack(anchor='w', pady=(6, 0))
        self.runtime = SortableTree(right, cols, height=8)
        self.runtime.pack(fill=tk.BOTH, expand=True)
        pane.add(left, weight=1)
        pane.add(right, weight=1)

    def update_snapshot(self, snap):
        status = snap.get('status', {})
        self.engine.set_rows([(k, (k, v), ()) for k, v in sorted(status.get('counters', {}).items())])
        self.bridge.set_rows([(k, (k, v), ()) for k, v in sorted(status.get('bridge', {}).get('stats', {}).items())])
        params = status.get('params', {})
        self.runtime.set_rows([(k, (k, v), ()) for k, v in (
            ('status', status.get('status', '')), ('tic10', status.get('tic10', 0)),
            ('nodes', status.get('num_nodes', 0)), ('links', status.get('num_peers', 0)),
            ('circuits', status.get('num_circuits', 0)), ('last change', fmt_age(status.get('last_change', 0))),
        )] + [(f'param {k}', (f'param {k}', v), ()) for k, v in sorted(params.items())])
