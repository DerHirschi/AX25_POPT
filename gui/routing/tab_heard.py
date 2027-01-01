"""Tab 'Heard': L3 MHeard (TNN L3MHEARD), NODES broadcasts of stations that are no
configured link (ROADMAP 6.2), with 'add as link', and the stations autorouting refused
(reason, distance, source; core/routing/auto_route.py)."""
import tkinter as tk
from tkinter import ttk

from cfg.popt_config import POPT_CFG
from core.routing.config import getNew_link_cfg
from fnc.str_fnc import get_strTab
from gui.routing.auto_model import refused_rows, auto_info, MODE_TYPE
from gui.routing.common import SortableTree, fmt_age, fmt_bytes
from gui.gui_classes.row_menu_model import call_from_shown, is_empty
from gui.routing.link_dialog import LinkDialog

L3MH_COLUMNS = [
    ('call', 'Call', 110),
    ('port', 'rt_col_port', 50, tk.CENTER),
    ('last', 'rt_col_last_heard', 110, tk.CENTER),
    ('rx', 'RX', 90, tk.E),
    ('tx', 'TX', 90, tk.E),
]
HEARD_COLUMNS = [
    ('call', 'rt_col_alias_call', 140),
    ('port', 'rt_col_port', 50, tk.CENTER),
    ('digis', 'Digis', 110),
    ('count', 'rt_col_broadcasts', 80, tk.CENTER),
    ('entries', 'rt_col_entries', 70, tk.CENTER),
    ('first', 'rt_col_first_heard', 100, tk.CENTER),
    ('last', 'rt_col_last_heard', 100, tk.CENTER),
    ('error', 'rt_col_info', 200),
]
REFUSED_COLUMNS = [
    ('call', 'Call', 100),
    ('port', 'rt_col_port', 50, tk.CENTER),
    ('reason', 'rt_col_reason', 260),
    ('km', 'rt_col_distance', 80, tk.E),
    ('source', 'rt_col_source', 90, tk.CENTER),
    ('count', 'rt_col_count', 60, tk.CENTER),
    ('first', 'rt_col_first_heard', 100, tk.CENTER),
    ('last', 'rt_col_last_heard', 100, tk.CENTER),
]


class HeardTab(ttk.Frame):
    parts = ('l3heard', 'heard', 'peers', 'auto', 'nodes')     # nodes: 'check route' only for known destinations

    def __init__(self, master, window):
        super().__init__(master)
        self._getTabStr = lambda str_k: get_strTab(str_k, POPT_CFG.get_guiCFG_language())
        self._win = window
        s = self._getTabStr
        pane = ttk.PanedWindow(self, orient=tk.VERTICAL)
        pane.pack(fill=tk.BOTH, expand=True, padx=4, pady=4)
        top = ttk.LabelFrame(pane, text=s('rt_heard_l3mh'))
        self._l3mh_info = ttk.Label(top, text='')
        self._l3mh_info.pack(anchor='w', padx=4)
        self.l3mh = SortableTree(top, L3MH_COLUMNS, height=8)
        self.l3mh.pack(fill=tk.BOTH, expand=True)
        bottom = ttk.LabelFrame(pane, text=s('rt_heard_nodes'))
        bar = ttk.Frame(bottom)
        bar.pack(fill=tk.X)
        ttk.Label(bar, text=s('rt_heard_nodes_hint'), wraplength=700, justify=tk.LEFT).pack(side=tk.LEFT, padx=4)
        ttk.Button(bar, text=s('rt_btn_add_as_link'), command=self._add_link).pack(side=tk.RIGHT, padx=2, pady=2)
        self.heard = SortableTree(bottom, HEARD_COLUMNS, height=8)
        self.heard.pack(fill=tk.BOTH, expand=True)
        self.heard.tree.bind('<Double-1>', lambda _e: self._add_link())
        refused = ttk.LabelFrame(pane, text=s('rt_heard_auto_refused'))
        bar = ttk.Frame(refused)
        bar.pack(fill=tk.X)
        self._auto_info = ttk.Label(bar, text='')
        self._auto_info.pack(side=tk.LEFT, padx=4)
        ttk.Button(bar, text=s('rt_btn_add_as_link'), command=self._add_refused).pack(side=tk.RIGHT, padx=2, pady=2)
        self.refused = SortableTree(refused, REFUSED_COLUMNS, height=5)
        self.refused.pack(fill=tk.BOTH, expand=True)
        self.refused.tree.bind('<Double-1>', lambda _e: self._add_refused())
        self._build_menus(s, window)
        pane.add(top, weight=1)
        pane.add(bottom, weight=1)
        pane.add(refused, weight=1)
        self._snap = {}

    # ------------------------------------------------------------------ RM4 right-click menus
    def _build_menus(self, s, window):
        """L3-MHeard: the menu of Betrieb › Ziele (node_menu: check route, trace, L4 from an own station)
        plus copy and 'add as link' (dialog, like the double click below). Heard nodes / refused: copy and
        'add as link' (= double click). Actions that send exist already there (no new kinds)."""
        from gui.routing.node_menu import l4_row_entries
        l4 = l4_row_entries(window, s)      # PRIO 165: submenu of the own calls
        self.l3mh.row_menu([
            ('action', 'rt_btn_check_route', self._win.check_route, self._is_known_node),
            ('action', 'rt_btn_trace', lambda call: self._win.show('network', 'trace', select=call))] + l4 + [
            ('sep',), ('action', 'rt_btn_add_as_link', self._add_l3mh_link, lambda v: not is_empty(v.get('port'))),
            ('sep',)] + self._calls(window, self.l3mh) + [
            ('sep',), ('copy', 'rm_copy_call', 'call'), ('copy_rows', 'rm_copy_rows')])
        self.heard.row_menu([('action', 'rt_btn_add_as_link', lambda _iid: self._add_link()), ('sep',)] +
                            self._calls(window, self.heard) + [('sep',),
                             ('copy', 'rm_copy_call', 'call', call_from_shown), ('copy', 'rm_copy_via', 'digis'),
                             ('copy_rows', 'rm_copy_rows')])
        self.refused.row_menu([('action', 'rt_btn_add_as_link', lambda _iid: self._add_refused()), ('sep',)] +
                              self._calls(window, self.refused) + [('sep',),
                               ('copy', 'rm_copy_call', 'call', call_from_shown), ('copy_rows', 'rm_copy_rows')])

    @staticmethod
    def _calls(window, table) -> list:
        """ PRIO 149 stage 2: connect (New connection prefilled) and user DB on the call of the row """
        from gui.routing.node_menu import table_calls
        return table_calls(window, table, 'call', 'port')

    def _is_known_node(self, values) -> bool:
        return values.get('#iid') in {n.get('call') for n in self._snap.get('nodes', [])}

    def _add_l3mh_link(self, call: str):
        item = next((e for e in self._snap.get('l3heard', {}).get('entries', []) if e['call'] == call), None)
        if item is None or item.get('port_id') is None or not self._win.has_routing():
            return
        link = dict(getNew_link_cfg(), call=item['call'], port_id=item['port_id'], typ='N')
        LinkDialog(self, self._win.port_choices(), link, self._store, [], self._win.add_win_gc, new=True,
                   link_calls=[p['call'] for p in self._snap.get('peers', [])])

    def update_snapshot(self, snap: dict):
        self._snap = snap
        l3mh = snap.get('l3heard', {})
        self._l3mh_info.configure(text=self._getTabStr('rt_heard_l3mh_info').format(
            num=len(l3mh.get('entries', [])), max=l3mh.get('max', 0), since=fmt_age(l3mh.get('start', 0))))
        self.l3mh.set_rows([(e['call'], (
            e['call'], e['port_id'], fmt_age(e['last']), fmt_bytes(e['rx_bytes']), fmt_bytes(e['tx_bytes'])),
            ('up',)) for e in l3mh.get('entries', [])])
        links = {(p['call'], p['port_id']) for p in snap.get('peers', [])}
        rows = []
        for item in snap.get('heard_nodes', []):
            name = f"{item['alias']}:{item['call']}" if item.get('alias') else item['call']
            tag = 'off' if (item['call'], item['port_id']) in links else 'wait'
            rows.append((f"{item['call']}|{item['port_id']}", (
                name, item['port_id'], item.get('digis', ''), item['count'], item.get('entries', 0),
                fmt_age(item.get('first', 0)), fmt_age(item.get('last', 0)), item.get('error', '')), (tag,)))
        self.heard.set_rows(rows)
        auto = snap.get('auto') or {}
        self._auto_info.configure(text=auto_info(self._getTabStr, auto))
        self.refused.set_rows(refused_rows(self._getTabStr, auto, fmt_age))

    def _add_link(self):
        iid = self.heard.selected()
        item = next((h for h in self._snap.get('heard_nodes', [])
                     if f"{h['call']}|{h['port_id']}" == iid), None)
        if item is None or not self._win.has_routing():
            return
        link = dict(getNew_link_cfg(), call=item['call'], alias=item.get('alias', ''), port_id=item['port_id'],
                    typ='N', digis=item.get('digis', '').split()[:2])
        LinkDialog(self, self._win.port_choices(), link, self._store, [], self._win.add_win_gc, new=True,
                   link_calls=[p['call'] for p in self._snap.get('peers', [])])

    def _add_refused(self):
        """A refused station as configured link (the filter does not apply to configured links)."""
        iid = self.refused.selected()
        item = next((r for r in (self._snap.get('auto') or {}).get('refused', [])
                     if f"{r['call']}|{r['port_id']}" == iid), None)
        if item is None or item.get('reason') == 'own' or not self._win.has_routing():
            return              # the own call is never a link
        mode = ((self._snap.get('auto') or {}).get('cfg') or {}).get('ports', {}).get(item['port_id'], 4)
        link = dict(getNew_link_cfg(), call=item['call'], port_id=item['port_id'], typ=MODE_TYPE.get(mode, 'N'))
        LinkDialog(self, self._win.port_choices(), link, self._store, [], self._win.add_win_gc, new=True,
                   link_calls=[p['call'] for p in self._snap.get('peers', [])])

    def _store(self, orig, link):
        self._win.command('routing.link_put', done_text=self._getTabStr('rt_done_link_saved').format(call=link['call']),
                          link=dict(link), orig=None)
