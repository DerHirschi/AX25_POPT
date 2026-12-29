"""SystemSchemaFrame (DEV-GUI SY2): system schema canvas + connection list + selection panel.

A building block (sketch §8): own window (gui/schema/window.py), later a tab of the security window and,
compact, the side frame. Read-only: no sending, disconnecting or blocking from here (user N23/8); the only
action is the existing RM1 monitor filter "only this call" (N23/6).

source: callable returning the inputs dict of gui/schema/model.py; None = demo mode with simulated data.
SY4 tab of the security window: SystemSchemaFrame(book, gui_root, theme='window', win=security_window)
- real sources, the window's security snapshot via update_snapshot(snap), its own 2 s tick while the tab is
  visible, a click on a security circle opens win.open_events(service).
The frame works only while it is visible, every TICK seconds (N23/4).
"""
import time
import tkinter as tk
from tkinter import ttk
from typing import Callable, Optional

from cfg.popt_config import POPT_CFG
from fnc.str_fnc import get_strTab
from gui.gui_classes.guiCL_tables import bind_deselect
from gui.guiMain.mon_filter_model import only_call_config
from gui.guiMain.ui_access import gui_cfg_merge
from gui.schema import model as m
from gui.schema.canvas import SchemaCanvas
from gui.schema.demo import demo_inputs
from gui.schema.sources import facade_source

TICK = 2.0
# GUI-2-126 (PRIO 176 flake): the router box has no data on the first tick (the routing worker publishes its
# snapshot only after the first read asked for it, at most 1/s) - while it has none, the next tick comes after
# QUICK_S, at most QUICK_MAX times: the picture is right within a second, not a whole TICK later
QUICK_S = 0.5
QUICK_MAX = 6
TABLE_CFG_KEY = 'gui_schema_table'      # R50: connection table shown (gui_main_parm, kept over restarts)
CONN_COLUMNS = (('call', 'sy_col_call', 96), ('port', 'Port', 40), ('kind', 'sy_col_kind', 44),
                ('time', 'sy_col_time', 66))


def fmt_duration(sec) -> str:
    if not isinstance(sec, (int, float)):
        return ''
    sec = int(sec)
    return f'{sec // 3600:02d}:{sec % 3600 // 60:02d}:{sec % 60:02d}'


def conn_detail(conn: m.SchemaConn, view: m.SchemaView, tr) -> str:
    """Text of the selection panel for a connection (Tk-free)."""
    dec = m.decimal_sep(tr)
    names = [view.nodes[n].title for n in conn.path if n in view.nodes]
    lines = [f'{conn.call}   ({conn.kind}, Port {conn.port if conn.port is not None else "–"})',
             f"{tr('sy_path')}:"]
    # one hop per line: a box title never breaks in the middle
    lines += [f"  {'→ ' if i else ''}{name}" for i, name in enumerate(names)] or ['  –']
    lines.append(f"{tr('sy_since')} {fmt_duration(conn.since)}")
    lines.append(f"▲ {m.fmt_bytes(conn.tx, dec)}   ▼ {m.fmt_bytes(conn.rx, dec)}"
                 + (f"   RTT{m.NBSP}{conn.rtt:.1f}".replace('.', dec) + f"{m.NBSP}s"
                    if isinstance(conn.rtt, (int, float)) else ''))
    lines.append(f"{tr('sy_warnings')}: {'; '.join(conn.warnings) if conn.warnings else tr('sy_none')}")
    return '\n'.join(lines)


def pick_detail(kind: str, ident: str, view: m.SchemaView, tr) -> str:
    """Text of the selection panel for a clicked box or line (Tk-free)."""
    if kind == 'node':
        node = view.nodes.get(ident)
        if node is None:
            return ''
        mark = m.STATE_MARK.get(node.state, '')
        from gui.schema.detail_win import DETAILS
        hint = [tr('sy_d_hint')] if ident in DETAILS else []       # PRIO 49: right-click -> detail schema
        return '\n'.join([f'{node.title} {mark}'.strip(), tr(f'sy_state_{node.state}')] + node.lines + node.notes
                         + hint)
    a, _, b = ident.partition('|')
    e = view.edge(a, b)
    if e is None:
        return ''
    na, nb = view.nodes.get(a), view.nodes.get(b)
    lines = [f"{na.title if na else a} ↔ {nb.title if nb else b}   {e.proto}".rstrip(),
             f"{tr(f'sy_state_{e.state}')}   {m.fmt_rate(e.rate, m.decimal_sep(tr)) if e.rate else ''}".rstrip()]
    if e.sec_level or e.sec_text:
        lines.append(f"Security: {e.sec_text or e.sec_level}")
    return '\n'.join(lines)


class SystemSchemaFrame(ttk.Frame):
    def __init__(self, master, gui_root, source: Optional[Callable[..., dict]] = None, style: str = 'dark',
                 compact: bool = False, theme: Optional[str] = None, win=None):
        super().__init__(master)
        self._gui_root = gui_root
        self._win = win
        self._sec_snap: Optional[dict] = None
        if theme is not None:          # 'dark' | 'theme' | 'window' (ttk colours of the host window)
            style = 'dark' if theme == 'dark' else 'theme'
        if source is None and (win is not None or (compact and hasattr(gui_root, 'get_ui_client'))):
            source = facade_source(gui_root)      # R67: no POPT_CFG (security.cfg of the core); SY7: side tab reads live too; S2: schema.state
        self._source = source
        self._demo = source is None
        self._tr = lambda k: get_strTab(k, POPT_CFG.get_guiCFG_language())
        self._view: Optional[m.SchemaView] = None
        self._next = 0.0
        # GUI-2-126: only the window of its own - the side tab of the main window keeps its beat (in a remote GUI each
        # tick is a query over the line: quick ticks there delayed the next window's queries)
        self._quick = 0 if compact else QUICK_MAX
        self._step = 0
        self._demo_t0 = time.time()
        self._selected = ''          # uid of the chosen connection
        self._mon_prev = None        # monitor filter before 'monitor: only this station' (GUI-50)
        self._mon_set = None         # the filter the schema set; restored only while it is still this one
        self._conn_sig = None
        self._style_var = tk.BooleanVar(self, value=(style != 'dark'))
        tr = self._tr

        self.canvas = SchemaCanvas(self, tr, style=style, on_pick=self._on_pick, demo=self._demo,
                                   on_open=self._on_open, on_menu=self._on_menu,
                                   on_toggle=None if compact else self.toggle_table)
        self._closed = False
        self._loop_id = None
        if win is not None:          # tab: no manager tasker, own loop
            self.bind('<Destroy>', self._on_destroy, add='+')
            self._loop_id = self.after(200, self._tab_loop)
        self._compact = compact
        if compact:                 # SY7: only the boxes; a click opens the full window
            self.canvas.pack(fill='both', expand=True)
            self._tree = None
            self._detail_var = tk.StringVar(self, value='')
            self._hint_var = tk.StringVar(self, value='')
            return
        right = ttk.Frame(self)
        self._right = right
        right.pack(side='right', fill='y', padx=4, pady=4)
        self.canvas.pack(side='left', fill='both', expand=True)
        # R50 (user): the table can be hidden, the schema then takes the full width; F11 or the header switch
        self.after_idle(lambda: self.winfo_exists() and self.winfo_toplevel().bind(
            '<F11>', lambda _e: self.toggle_table(), add='+'))

        ttk.Label(right, text=tr('sy_conns')).pack(anchor='w')
        tree_f = ttk.Frame(right)
        tree_f.pack(fill='both', expand=True)
        self._tree = ttk.Treeview(tree_f, columns=[c[0] for c in CONN_COLUMNS], show='headings', height=12,
                                  selectmode='browse')
        for key, label, width in CONN_COLUMNS:
            self._tree.heading(key, text=tr(label) if label.startswith('sy_') else label)
            self._tree.column(key, width=width, stretch=False, anchor='w')
        bar = ttk.Scrollbar(tree_f, orient='vertical', command=self._tree.yview)
        self._tree.configure(yscrollcommand=bar.set)
        self._tree.pack(side='left', fill='both', expand=True)
        bar.pack(side='left', fill='y')
        self._tree.bind('<<TreeviewSelect>>', self._on_select)
        bind_deselect(self._tree)   # click on the chosen row, below the rows or Esc (GUI-50)

        self._detail_var = tk.StringVar(self, value=tr('sy_select_hint'))
        ttk.Label(right, textvariable=self._detail_var, justify='left', wraplength=250,
                  font='TkFixedFont').pack(fill='x', pady=6)
        self._mon_btn = ttk.Button(right, text=tr('sy_monitor_btn'), command=self._monitor_only,
                                   state='disabled')
        self._mon_btn.pack(fill='x')
        self._hint_var = tk.StringVar(self, value=tr('sy_demo') if self._demo else '')
        ttk.Label(right, textvariable=self._hint_var, justify='left', wraplength=250).pack(fill='x', pady=4)
        ttk.Checkbutton(right, text=tr('sy_theme_follow'), variable=self._style_var,
                        command=self._on_style).pack(anchor='w', pady=4)
        if POPT_CFG.get_guiPARM_main_param_by_key(TABLE_CFG_KEY) is False:
            self.show_table(False)

    # ---------------------------------------------------------------- table on/off (R50)
    def table_shown(self) -> bool:
        return getattr(self, '_right', None) is not None and bool(self._right.winfo_manager())

    def show_table(self, shown: bool, save: bool = False):
        if getattr(self, '_right', None) is None:
            return
        if shown and not self.table_shown():
            self._right.pack(side='right', fill='y', padx=4, pady=4, before=self.canvas)
        elif not shown and self.table_shown():
            self._right.pack_forget()
        self.canvas.set_table_shown(shown)
        if save:
            gui_cfg_merge(self._gui_root, 'gui_main_parm', {TABLE_CFG_KEY: bool(shown)})   # S2: GUI area

    def toggle_table(self):
        self.show_table(not self.table_shown(), save=True)

    # ---------------------------------------------------------------- tick
    def tasker(self) -> bool:
        now = time.time()
        if now < self._next:
            return False
        self._next = now + TICK
        try:
            if not self.winfo_viewable():
                return False
        except tk.TclError:
            return False
        self.tick(now)
        return True

    def tick(self, now: Optional[float] = None):
        now = time.time() if now is None else now
        if self._demo:
            self._step += 1
            inputs = demo_inputs(self._demo_t0 + TICK * self._step, self._step)   # demo clock in 2 s steps
        else:
            inputs = self._source() if self._sec_snap is None else self._source(sec_snap=self._sec_snap)
            if inputs is None:              # S2: schema.state refused / core gone - keep the last picture
                if self._view is not None:
                    return
                inputs = {}
        if self._quick and not self._demo:
            if inputs.get('router') is None:
                self._quick -= 1
                self._next = now + QUICK_S      # settling: the routing snapshot follows its first read
            else:
                self._quick = 0
        self._view = m.build_view(inputs, self._view, self._tr)
        self._fill_conns()
        conn = self._conn()
        self.canvas.show(self._view, conn.path if conn else [])
        if conn is not None:
            self._detail_var.set(conn_detail(conn, self._view, self._tr))

    # ---------------------------------------------------------------- tab of the security window (SY4)
    def update_snapshot(self, snap: dict):
        """The security window gives its snapshot (only for the visible tab, only a new one)."""
        self._sec_snap = snap if isinstance(snap, dict) else None

    def _tab_loop(self):
        self._loop_id = None
        if self._closed:
            return
        try:
            self.tasker()               # draws every TICK s, only while visible
        except tk.TclError:
            self._closed = True
        finally:                        # any other error must not end the loop silently (GUI-47)
            if not self._closed:
                try:
                    self._loop_id = self.after(500, self._tab_loop)
                except tk.TclError:
                    self._closed = True

    def _on_destroy(self, event):
        if event.widget is not self:
            return
        self._closed = True
        if self._loop_id is not None:
            try:
                self.after_cancel(self._loop_id)
            except tk.TclError:
                pass
            self._loop_id = None

    @property
    def view(self) -> Optional[m.SchemaView]:
        return self._view

    # ---------------------------------------------------------------- connections
    def _conn(self) -> Optional[m.SchemaConn]:
        if self._view is None or not self._selected:
            return None
        return next((c for c in self._view.conns if c.uid == self._selected), None)

    def _fill_conns(self):
        if self._tree is None or self._view is None:
            return
        tree = self._tree
        sel = tree.selection()
        if sel:                         # GUI-59: the user's last click wins, even if its event is still queued
            self._selected = sel[0]
        rows, seen = [], set()
        for c in self._view.conns:
            if c.uid in seen:           # one row per uid (a second insert with the same iid would fail)
                continue
            seen.add(c.uid)
            rows.append((c.uid, (c.call, '' if c.port is None else c.port, c.kind, fmt_duration(c.since))))
        sig = tuple(rows)
        if sig == self._conn_sig:
            return
        self._conn_sig = sig
        # rows updated in place, never all deleted: a rebuild between a click and its <<TreeviewSelect>>
        # lost the click (the old row was selected again and its path stayed highlighted, GUI-59)
        for iid in tree.get_children():
            if iid not in seen:
                tree.delete(iid)
        for index, (iid, values) in enumerate(rows):
            if tree.exists(iid):
                tree.item(iid, values=values)
                if tree.index(iid) != index:
                    tree.move(iid, '', index)
            else:
                tree.insert('', index, iid=iid, values=values)
        if self._selected and not tree.exists(self._selected):    # the chosen connection has ended
            self._selected = ''
            self._selection_cleared()

    def _on_select(self, _event=None):
        sel = self._tree.selection()
        self._selected = sel[0] if sel else ''
        conn = self._conn()
        if conn is None or self._view is None:
            if not sel:
                self._selection_cleared()
            return
        self._detail_var.set(conn_detail(conn, self._view, self._tr))
        self._mon_btn.configure(state='disabled' if self._demo else 'normal')
        self.canvas.show(self._view, conn.path)

    def _selection_cleared(self):
        """Nothing chosen any more: hint, no highlighted path, monitor filter as it was before (GUI-50)."""
        self._mon_btn.configure(state='disabled')
        self._detail_var.set(self._tr('sy_select_hint'))
        if self._view is not None:
            self.canvas.show(self._view, None)
        prev, self._mon_prev = self._mon_prev, None
        own, self._mon_set = self._mon_set, None
        root = self._gui_root
        if prev is None or not hasattr(root, 'set_mon_filter'):
            return
        current = getattr(getattr(root, 'mon_filter', None), 'to_config', lambda: None)()
        if current != own:              # the user changed the filter meanwhile: it is theirs now (GUI-56)
            self._hint_var.set('')
            return
        root.set_mon_filter(prev)
        self._hint_var.set(self._tr('sy_monitor_reset'))

    def _on_pick(self, kind: str, ident: str):
        if getattr(self, '_compact', False):
            self._open_full()
            return
        if self._view is None:
            return
        if kind == 'sec':
            a, _, b = ident.partition('|')
            edge = self._view.edge(a, b)
            if edge is not None and edge.sec_service and hasattr(self._win, 'open_events'):
                self._win.open_events(edge.sec_service)       # events of this service in the host window
                return
            kind = 'edge'
        self._detail_var.set(pick_detail(kind, ident, self._view, self._tr))

    def _on_open(self, node_id: str):
        """Double-click on a box. PRIO 10 (P10-4): router -> routing window, tab Destinations sorted by locks;
        PRIO 47: converse -> converse window.
        The compact view opens the full window on the first click already."""
        if getattr(self, '_compact', False):
            return
        manager = getattr(self._gui_root, 'toplevel_manager', None)
        if node_id == 'router' and hasattr(manager, 'open_RoutingTab_win'):
            manager.open_RoutingTab_win('operation', 'nodes', sort='locks')
        elif node_id == 'converse' and hasattr(manager, 'open_converse_win'):
            manager.open_converse_win()                 # PRIO 47: converse window (DEV-Converse, R36)

    def menu_items(self, node_id: str) -> list:
        """PRIO 49: right-click menu of a box: [(text key, callback)]; empty = no menu (Tk-free)."""
        if getattr(self, '_compact', False):
            return []
        from gui.schema.detail_win import DETAILS
        manager = getattr(self._gui_root, 'toplevel_manager', None)
        if manager is None or node_id not in DETAILS:
            return []
        items = [('sy_d_open', lambda: manager.open_schema_detail(node_id))]
        if node_id == 'router':
            items.append(('sy_d_routing', lambda: self._on_open(node_id)))
        elif node_id == 'converse':
            items.append(('sy_d_converse_win', lambda: self._on_open(node_id)))
        return items

    def _on_menu(self, node_id: str, x_root: int, y_root: int):
        """PRIO 67: one object menu for all boxes (gui/gui_classes/guiCL_object_menu.py)"""
        if getattr(self, '_obj_menu', None) is None:
            from gui.gui_classes.guiCL_object_menu import ObjectMenu
            self._obj_menu = ObjectMenu(self, lambda nid: [('action', key, cb) for key, cb in self.menu_items(nid)],
                                        self._tr, bind=False)
        self._obj_menu.popup(node_id, x_root, y_root)

    def _open_full(self):
        """Compact view (side tab): open the system schema window or bring it to the front."""
        manager = getattr(self._gui_root, 'toplevel_manager', None)
        if manager is not None and hasattr(manager, 'open_window'):
            manager.open_window('system_schema')

    def _on_style(self):
        self.canvas.set_style('theme' if self._style_var.get() else 'dark')

    # ---------------------------------------------------------------- monitor (existing RM1 filter)
    def _monitor_only(self):
        conn = self._conn()
        root = self._gui_root
        if conn is None or self._demo or not hasattr(root, 'set_mon_filter'):
            return
        if self._mon_prev is None:                # the filter of the user, before the first station filter
            self._mon_prev = root.mon_filter.to_config()
        root.set_mon_filter(only_call_config(root.mon_filter.to_config(), conn.call))
        self._mon_set = root.mon_filter.to_config()
        self._hint_var.set(self._tr('sy_monitor_set'))
