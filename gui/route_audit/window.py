"""
    PoPT - route audit window (PRIO 73 R1, planung/ROUTEN_AUDIT/PLAN.md §4).

    Period bar with port/search filter and CSV export, navigation (overview + one entry per route provider
    of the statistics hub), tiles, route table, chain of the chosen route and its connects. Built from the
    statistics window's parts (KpiTiles, SortableTree). Data only through hub.cached() - the hub is the
    FacadeHub over stats.* (R64 S2); the callbacks put the results into a queue that the window empties in the
    Tk thread (after(), which also polls the FacadeHub for pending requests).
    The window shows and compares, it changes nothing. Sub tabs per provider table: 'routes' plus each further
    table of the provider (R3); the neighbour table of the live findings (core/statistics/route_findings: dead,
    flapping, echo) gets a finding column and the tiles count dead/flap/echo neighbours and routes with
    unknown hops (display only, N107 open).
"""
import logging
import queue
import threading
import tkinter as tk
from datetime import datetime
from tkinter import filedialog, ttk

from cfg.log_helpers import Throttle, log_throttled
from cfg.logger_config import logger
import core.statistics.csv_export as csv_export
import core.statistics.route_findings as rf
from core.statistics.route_const import ROUTE_COLUMNS
from core.statistics.types import Kpi, Table
from gui.guiMain import ui_access
from gui.guiMain.ui_access import core_call_result, core_call_then_try
from gui.bbs_gui.bbs_settings.settings_draft import can_take, open_bbs_settings_draft
from gui.gui_classes.guiCL_tooltip import CellTip, Tooltip
from gui.guiToplevelBase import PoPTToplevel
from gui.plots.statistic.panels import KpiTiles
from gui.plots.statistic.window import get_facade_hub
from gui.route_audit.model import (NEIGHBOUR_EXPORT, OVERVIEW, PERIODS, ROUTES_TAB, STAB_VIEW, SUGGESTIONS,
                                   RouteAuditModel, export_neighbour_rows, export_rows, hops_states, neighbour_view,
                                   path_text, port_filter, route_hops, stab_cell, stab_tip)
from gui.routing.common import SortableTree, palette
from gui.netmap.open import NET_AREAS, frame_class
import fnc.date_fmt as date_fmt  # PRIO 184 (rest d): the date format of the GUI
from gui.netmap import model as model_netmap
from gui.netmap.chain_panel import ChainPanel
from gui.route_audit import chains as cc
from gui.route_audit import take_over

POLL_MS = 100
EXPORT = object()                   # inbox marker: result of a CSV export (not a hub generation)
REFRESH_MS = 60000
ROWS_SHOWN = 2000                   # most rows a Tk table of this window gets (newest first; bug hunt many stations)
ROWS_CHUNK = 250                    # TW-P147-8: rows put into the Tk table per Tk round (2000 at once: 300 ms)
CHUNK_GAP_MS = 30                   # ... the pause between two chunks: clicks and redraws get their turn
REFRESH_LOG = Throttle(900.0)       # a lasting refresh fault: one log line per 15 min, not one per refresh
TIME_FMT = '%d.%m.%Y %H:%M'
COL = {c: i for i, c in enumerate(ROUTE_COLUMNS)}
CC_AREA = 'ax25_routes'     # A16: the area with the connect chain panel (core/statistics/ax25_routes_provider.id)
NOTE_WRAP = 480             # px: the note above the suggestions (its own line; long languages wrap)
RESOLVED = 'resolved'        # a row of the suggestions marked resolved (KOORDINATION>BBS-296)
HIDE_DAYS = 30              # a hidden suggestion comes back after this (core/route_audit/engine.HIDE_DAYS)
EXPORT_HEADS = ('ra_c_target', 'ra_c_path', 'ra_c_port', 'ra_c_last', 'ra_c_heard', 'ra_c_connects', 'ra_c_ok',
                'ra_c_quality', 'ra_c_hops')
# neighbour table of the live findings: (column, title key, width, anchor)
NBR_COLS = (('nbr', 'ra_lb_c_nbr', 90, tk.W), ('finding', 'ra_lb_c_finding', 150, tk.W),
            ('port', 'ra_c_port', 80, tk.W),
            ('tries', 'ra_lb_c_tries', 60, tk.E), ('tries_failed', 'ra_lb_c_failed', 70, tk.E),
            ('ups', 'ra_lb_c_ups', 45, tk.E), ('downs', 'ra_lb_c_downs', 45, tk.E),
            ('flaps', 'ra_lb_c_flaps', 50, tk.E), ('echo', 'ra_lb_c_echo', 55, tk.E),
            ('pingpong', 'ra_lb_c_pingpong', 70, tk.E), ('p11', 'ra_lb_c_p11', 45, tk.E),
            # PRIO 96 9.3: stability, four columns (model.STAB_VIEW), the single values in the cell tooltip
            ('susp', 'ra_lb_c_susp', 55, tk.E), ('ref_flood', 'ra_lb_c_ref_flood', 75, tk.E),
            ('held', 'ra_lb_c_held_ns', 70, tk.E), ('demoted_h', 'ra_lb_c_demoted_h', 55, tk.E),
            ('last', 'ra_c_last', 115, tk.W))
STAB_COLS = frozenset(c for c, _keys in STAB_VIEW)
FINDING_TAG = {'dead': 'down', 'dead_maybe': 'wait', 'flap': 'wait', 'echo': 'wait'}
RISK_TAG = {'high': 'down', 'medium': 'wait', 'low': ''}
# state keys of the BBS route tables (core/statistics/bbs_routes_provider) -> palette tags
STATE_TAG = {'ra_bs_dead': ('down',), 'ra_bs_loop': ('down',), 'ra_bs_costly': ('wait',)}
SUG_COLS = (('risk', 'ra_s_c_risk', 70, tk.W), ('kind', 'ra_s_c_kind', 70, tk.W), ('rule', 'ra_s_c_rule', 45, tk.W),
            ('title', 'ra_s_c_title', 470, tk.W), ('since', 'ra_s_c_since', 115, tk.W))
LOCAL_KPIS = (('dead', 'ra_k_lb_dead'), ('flap', 'ra_k_lb_flap'), ('echo', 'ra_k_lb_echo'),
              ('hops_unknown', 'ra_k_lb_hops'))


_TAKE_THROTTLE = Throttle(300)
# Security-364 KANN: the hint text of a draft only from this list - the key comes with the suggestion over the
# facade, the window never shows an arbitrary text key of it
UNDO_HINT_KEYS = frozenset(('ra_s_b_undo', 'ra_s_ax_undo', 'ra_s_nr_undo'))     # R83 B13: AX.25, NET/ROM


def _time(ts) -> str:
    return date_fmt.strftime(TIME_FMT, ts) if ts else '–'


class RouteAuditWindow(PoPTToplevel):
    def __init__(self, root_win, hub=None, manager_attr: str = ''):
        # R64 S2 (KOORDINATION): the statistics hub over the facade stats.* (FacadeHub), as the statistics window;
        # before: the core's live StatisticsHub over the main window's handler
        # GCV-34 (KOORDINATION>GUI-2-186): stats.* is local_only - a remote operator / viewer gets no hub (nothing
        # asked that is refused for sure, no tiles of an older state) and the note line of GCV-31; admin as before
        from gui.guiMain.ui_access import login_offers
        self._role_locked = hub is None and login_offers('stats.providers') is False
        self._hub = hub if hub is not None else (None if self._role_locked else get_facade_hub(root_win))
        super().__init__(root_win, size=(1100, 720), manager_attr=manager_attr)
        self.title(self._getTabStr('ra_win_title'))
        self._gen = 0
        self._pending = 0
        self._inbox = queue.SimpleQueue()   # (gen, req, result) of the hub; (EXPORT, path, error) of the CSV thread
        self._export_note = ''              # result of the last CSV export, kept in the status line
        self._after_ids = []
        self._poll_id = None
        self._traces = []                   # (variable, trace id), removed in destroy_win
        self._kpis = {}                     # provider id -> [Kpi]
        self._rows = []                     # route table rows of the open area
        self._tables = {}                   # table id -> Table of the open area (sub tabs, findings)
        self._other_rows = []               # rows of the sub tab shown (export)
        self._other_id = ''                 # table id the sub tab tree is built for
        self._sug = None                    # last result of hub 'suggestions' (R6)
        self._kpis_area = None              # area the tiles in _kpis belong to (kept over a refresh)
        self._detail_for = ''               # route id the detail shows
        self._cc_for = ''                   # A16: route id the connect chain panel is for
        self._cc_facts = {}                 # ... its facts (route_detail) and net.route answer
        self._cc_route = None
        self._cc_note = ''                  # ... a refusal of net.route (remote operator: 'only admin')
        self._cc_tickets = []               # open net.route / net.station queries of the panel
        self._sug_rows = []                 # [(Suggestion, hidden)] as listed
        self._net_frames = {}               # PRIO 101 N177.4: area id -> frame of gui/netmap, built when first chosen
        self._net_area = ''                 # the network frame shown ('' = the audit body)
        self.model = RouteAuditModel(self._hub) if self._hub is not None else None
        self._build()
        if self.model is None:
            if self._role_locked:
                from gui.guiMain.unread_note import role_refused
                role_refused(self, self._getTabStr('ra_win_title'))
            else:
                self._status.configure(text=self._getTabStr('ra_not_available'))
            return
        self.model.subscribe(self._model_changed)
        self._fill_nav()
        self._show_tab()                    # the overview (start area): its hint, not the empty route table
        self._reload()
        self._schedule_refresh()
        self._poll()

    # ================================================================ layout
    def _build(self):
        s = self._getTabStr
        root = self.content = ttk.Frame(self)
        root.pack(fill=tk.BOTH, expand=True)
        bar = ttk.Frame(root)
        bar.pack(fill=tk.X, padx=4, pady=4)
        self._period_btn = {}
        for name in PERIODS:
            btn = ttk.Button(bar, text=s(f'stat_win_p_{name}'), width=5, command=lambda n=name: self._set_period(n))
            btn.pack(side=tk.LEFT)
            self._period_btn[name] = btn
        self._range_lbl = ttk.Label(bar, text='', width=34, anchor=tk.CENTER)
        self._range_lbl.pack(side=tk.LEFT, padx=4)
        ttk.Button(bar, text=s('stat_win_reload'), command=self._reload).pack(side=tk.LEFT)
        port_lbl = ttk.Label(bar, text=s('ra_port'))
        port_lbl.pack(side=tk.LEFT, padx=(12, 2))
        self._port_var = tk.StringVar(bar)
        port_entry = ttk.Entry(bar, textvariable=self._port_var, width=8)
        port_entry.pack(side=tk.LEFT)
        # R71 user find: a value that is no port sets no filter and is marked (symbol + tooltip, never colour only)
        self._port_warn = ttk.Label(bar, text='', width=2)
        self._port_warn.pack(side=tk.LEFT)
        self._port_why = ''
        Tooltip(self._port_warn, lambda: self._port_why)
        self._ports = None                                  # {port id: name}, read once (_known_ports)
        ttk.Label(bar, text=s('stat_audit_search')).pack(side=tk.LEFT, padx=(8, 2))
        self._search_var = tk.StringVar(bar)
        self._search_entry = ttk.Entry(bar, textvariable=self._search_var, width=14)
        self._search_entry.pack(side=tk.LEFT)
        # PRIO 143 (user 28.12.): this port and search filter the audit tables only - a network frame (Lagebild,
        # NET/ROM, FWD) has its own filters. While one is shown they are greyed, the tooltip says why
        self._audit_filters = list(self._period_btn.values()) + [port_entry, self._search_entry]
        for widget in (port_lbl, port_entry):
            Tooltip(widget, lambda: s('ra_port_net_tip') if self._net_area else '')
        for var in (self._port_var, self._search_var):      # removed in destroy_win (B-0369)
            self._traces.append((var, var.trace_add('write', lambda *_a: self._filter_changed())))

        pane = ttk.PanedWindow(root, orient=tk.HORIZONTAL)
        pane.pack(fill=tk.BOTH, expand=True, padx=4)
        nav_frame = ttk.Frame(pane)
        self._nav = ttk.Treeview(nav_frame, show='tree', selectmode='browse')
        self._nav.pack(fill=tk.BOTH, expand=True)
        self._nav.bind('<<TreeviewSelect>>', self._nav_selected)
        self._nav.tag_configure('off', foreground=palette(self).get('off') or 'grey')
        pane.add(nav_frame, weight=1)
        outer = ttk.Frame(pane)
        pane.add(outer, weight=6)
        # PRIO 101 N177.4: the network frames (Lagebild, NET/ROM-Netz, FWD-Routen) take the place of the audit body
        self._net_box = ttk.Frame(outer)
        body = self._audit_box = ttk.Frame(outer)
        body.pack(fill=tk.BOTH, expand=True)

        self._tiles = KpiTiles(body, s)
        self._tiles.pack(fill=tk.X)
        # sub tabs left, export right: the export sits here and not in the top bar, which was too wide at 1280 px
        # with 10 % wider fonts (FR +37 px, GUI-2>STATISTIK-1)
        tab_row = ttk.Frame(body)
        tab_row.pack(fill=tk.X, pady=(4, 0))
        self._calls_var = tk.BooleanVar(tab_row, value=False)
        ttk.Button(tab_row, text=s('stat_audit_export'), command=self._export).pack(side=tk.RIGHT)
        ttk.Checkbutton(tab_row, text=s('ra_export_calls'), variable=self._calls_var).pack(side=tk.RIGHT, padx=4)
        self._tab_bar = ttk.Frame(tab_row)
        self._tab_bar.pack(side=tk.LEFT, fill=tk.X, expand=True)
        self._tab_var = tk.StringVar(self._tab_bar, value=ROUTES_TAB)
        self._routes_box = ttk.Frame(body)
        self._routes_box.pack(fill=tk.BOTH, expand=True)
        cols = [('target', s('ra_c_target'), 110), ('path', s('ra_c_path'), 230), ('port', s('ra_c_port'), 90),
                ('last', s('ra_c_last'), 115), ('heard', s('ra_c_heard'), 115),
                ('connects', s('ra_c_connects'), 70, tk.E), ('ok', s('ra_c_ok'), 50, tk.E),
                ('quality', s('ra_c_quality') + ' %', 70, tk.E), ('hops', s('ra_c_hops'), 50, tk.E)]
        self._table = SortableTree(self._routes_box, cols, height=12, translate=False)
        self._table.pack(fill=tk.BOTH, expand=True, pady=(4, 0))
        self._table.row_menu([('action', 'rm_show_lagebild', self._show_in_lagebild, self._lagebild_ok), ('sep',)] +
                             self._call_entries(self._table, 'target') + [('sep',), ('copy_rows', 'rm_copy_rows')])
        self._table.tree.bind('<<TreeviewSelect>>', self._route_selected, add='+')
        self._chain = ttk.Frame(self._routes_box)
        self._chain.pack(fill=tk.X, pady=4)
        # PRIO 144 A16 (R83, sketch F1): the connect events and the panel "Connect chain" side by side, no extra
        # height; the panel only in the AX.25 area (its chains are AX.25 ways)
        detail_row = ttk.Frame(self._routes_box)
        detail_row.pack(fill=tk.BOTH, expand=False)
        self._detail = SortableTree(detail_row, [('time', s('stat_win_ev_time'), 130),
                                                 ('text', s('stat_win_ev_text'), 300)],
                                    height=6, translate=False)
        self._detail.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        self._cc = ChainPanel(detail_row, s('ra_cc_title'),
                              [('link', s('ra_cc_c_link'), 90), ('cert', s('nm_c_cert'), 75),
                               ('reason', s('nm_c_reason'), 230)],
                              s('nm_nr_copy'), s('ra_cc_connect'), root_win=self._root_win,
                              check_text=s('ra_cc_check'), on_check=self._cc_check, height=2, box_width=24)
        # height 2 (R83 fit, classic +10 %): combobox, 2 links and the buttons as high as the 6 events beside it
        Tooltip(self._cc.label, lambda: s('nm_nr_by_hand'))         # nothing is sent (sketch: as NET/ROM)
        # R71 user find: the overview has only tiles (kpis of every area, no routes): a hint instead of the empty
        # route table and event list
        self._overview_box = ttk.Frame(body)
        # wraplength from the start: an unwrapped line would ask the window for its whole width (fit test)
        self._overview_hint = ttk.Label(self._overview_box, text=s('ra_overview_hint'), anchor=tk.W, justify=tk.LEFT,
                                        wraplength=500)
        self._overview_hint.pack(fill=tk.X, pady=(8, 0))
        self._overview_box.bind('<Configure>', lambda e: self._overview_hint.configure(
            wraplength=max(200, e.width - 8)), add='+')
        self._other_box = ttk.Frame(body)               # packed instead of _routes_box on another sub tab
        self._note = ttk.Label(self._other_box, text='', anchor=tk.W, justify=tk.LEFT)
        self._note.pack(fill=tk.X, pady=(4, 0))
        self._other = None                              # SortableTree, built per table
        self._build_suggestions(body)
        self._status = ttk.Label(root, text='', anchor=tk.W)
        # packed at the bottom before the pane: the pane gives up height, the status line stays in the window
        self._status.pack(side=tk.BOTTOM, fill=tk.X, padx=6, pady=(2, 4), before=pane)

    def _build_suggestions(self, body):
        """ area 'suggestions' (R6): list, reason/benefit/risk of the chosen one, hide; packed instead of the
        route boxes. 'Take over …' (R7): a suggestion with a BBS draft opens the BBS settings prefilled; saving
        stays with the sysop (gui/bbs_gui/bbs_settings/settings_draft.py). """
        s = self._getTabStr
        box = self._sug_box = ttk.Frame(body)
        top = ttk.Frame(box)
        top.pack(fill=tk.X, pady=(4, 0))
        # BBS-296: the note on its own line, the two filter check boxes below it on the right (fit, +10 %: beside
        # the note they squeezed it to nothing in German / classic at 1280)
        ttk.Label(top, text=s('ra_s_note'), anchor=tk.W, justify=tk.LEFT,
                  wraplength=NOTE_WRAP).pack(side=tk.TOP, fill=tk.X)
        opts = ttk.Frame(box)
        opts.pack(fill=tk.X)
        self._hidden_var = tk.BooleanVar(opts, value=False)
        self._resolved_var = tk.BooleanVar(opts, value=False)     # KOORDINATION>BBS-296
        ttk.Checkbutton(opts, text=s('ra_s_show_resolved'), variable=self._resolved_var,
                        command=lambda: self.model.set_show_resolved(self._resolved_var.get())).pack(side=tk.RIGHT)
        ttk.Checkbutton(opts, text=s('ra_s_show_hidden'), variable=self._hidden_var,
                        command=lambda: self.model.set_show_hidden(self._hidden_var.get())).pack(side=tk.RIGHT,
                                                                                                 padx=(0, 8))
        # height: rows asked for (it grows with the window) - 10, the filter row above took one line (BBS-296 fit)
        self._sug_tree = SortableTree(box, [(c, s(k), w, a) for c, k, w, a in SUG_COLS], height=10,
                                      translate=False)
        self._sug_tree.pack(fill=tk.BOTH, expand=True, pady=(4, 0))
        # R83 B13 (PLAN 5.3): take over (a draft in the owner's window), the owner's window, hide, copy the reason
        self._sug_tree.row_menu([
            ('action', 'rm_ra_take', self._take_row, lambda v: self._row_take_ok(v.get('#iid'))),
            ('action', 'rm_ra_owner', self._owner_row, lambda v: self._row_jump_ok(v.get('#iid'))),
            ('action', 'rm_ra_hide', lambda _iid: self._hide_suggestion(), lambda v: self._hide_ok(v.get('#iid'))),
            ('action', 'rm_ra_resolve', lambda _iid: self._resolve_suggestion()),
            ('action', 'rm_ra_copy_reason', self._copy_reason_row),
            ('sep',),
            ('copy_rows', 'rm_copy_rows')])
        self._sug_tree.tree.bind('<<TreeviewSelect>>', self._sug_selected, add='+')
        info = ttk.Frame(box)
        info.pack(fill=tk.X, pady=4)
        self._sug_info = {}
        for row, key in enumerate(('ra_s_reason', 'ra_s_benefit', 'ra_s_c_risk')):
            ttk.Label(info, text=s(key) + ':', anchor=tk.NW).grid(row=row, column=0, sticky=tk.NW, padx=(0, 6))
            lbl = ttk.Label(info, text='', anchor=tk.W, justify=tk.LEFT, wraplength=760)
            lbl.grid(row=row, column=1, sticky=tk.W)
            self._sug_info[key] = lbl
        info.columnconfigure(1, weight=1)
        btns = ttk.Frame(box)
        btns.pack(fill=tk.X)
        self._hide_btn = ttk.Button(btns, text=s('ra_s_hide'), command=self._hide_suggestion, state=tk.DISABLED)
        self._hide_btn.pack(side=tk.LEFT)
        self._resolve_btn = ttk.Button(btns, text=s('ra_s_resolve'), command=self._resolve_suggestion,
                                       state=tk.DISABLED)
        self._resolve_btn.pack(side=tk.LEFT, padx=(8, 0))
        Tooltip(self._resolve_btn, lambda: s('ra_s_resolve_tip'))
        # R7: greyed without a draft, without the role admin or when the BBS side cannot take it (can_take);
        # the tooltip says why, the undo hint of the draft stands beside it
        self._take_btn = ttk.Button(btns, text=s('ra_s_take'), command=self._take, state=tk.DISABLED)
        self._take_btn.pack(side=tk.LEFT, padx=(8, 0))
        self._take_why = ''
        Tooltip(self._take_btn, lambda: self._take_why)
        self._take_btn.bind('<Return>', lambda _e: self._take_btn.invoke())   # keyboard: Tab + Enter (or space)
        self._report_btn = ttk.Button(btns, text=s('ra_rp_button'), command=self._report)
        self._report_btn.pack(side=tk.LEFT, padx=(8, 0))
        ttk.Button(btns, text=s('ra_th_button'), command=self._thresholds).pack(side=tk.RIGHT)   # L4 expert group
        self._take_hint = ttk.Label(box, text='', anchor=tk.W, justify=tk.LEFT, wraplength=760)
        self._take_hint.pack(fill=tk.X, pady=(2, 0))

    def _fill_nav(self):
        s = self._getTabStr
        for iid in self._nav.get_children(''):
            self._nav.delete(iid)
        self._reasons = {}
        for area in self.model.nav():
            tags = () if area['available'] else ('off',)
            self._nav.insert('', tk.END, iid=area['id'], text=s(area['title_key']), tags=tags)
            if not area['available']:
                self._reasons[area['id']] = area['reason']
        self._area_titles = {a['id']: s(a['title_key']) for a in self.model.nav()}
        for area, key, _cls in NET_AREAS:
            self._nav.insert('', tk.END, iid=area, text=s(key))
            self._area_titles[area] = s(key)
        self._nav.selection_set(OVERVIEW)

    # ================================================================ events of the controls
    def _call_entries(self, table, column: str) -> list:
        """ PRIO 149 stage 2: connect (New connection prefilled, nothing sent) and the user DB at the row's call;
        the route is this window itself """
        from gui.gui_classes import call_menu
        return call_menu.tree_entries(self, lambda iid: table.tree.set(iid, column), column, ('connect', 'userdb'))

    def _call(self, fnc, *args):
        try:
            fnc(*args)
        except ValueError as ex:
            logger.warning(f'Route audit: {ex}')

    def _set_period(self, name):
        if self.model is not None:
            self._call(self.model.set_period, name)

    def _known_ports(self) -> dict:
        """ {port id: name} of the configuration (the CfgMirror, also with a remote core); {} if unreadable """
        if self._ports is None:
            try:
                from gui.guiMain.ui_access import mirror_of
                cfgs = mirror_of(self._root_win).get_port_CFGs() or {}
                self._ports = {int(pid): str((cfg or {}).get('parm_PortName', '') or '')
                               for pid, cfg in cfgs.items() if str(pid).lstrip('-').isdigit()}
            except Exception as ex:     # noqa: BLE001 - no port list: only a number is taken
                logger.warning(f'Route audit: port list not readable: {ex!r}')
                self._ports = {}
        return self._ports

    def _filter_changed(self):
        text = self._port_var.get().strip()
        port, ok = port_filter(text, self._known_ports() if text else None)
        self._port_why = '' if ok else self._getTabStr('ra_port_bad').format(text)
        try:
            self._port_warn.configure(text='' if ok else '▲')
        except tk.TclError:
            return                                      # the window is going
        if self.model is not None:
            self.model.set_filter(port, self._search_var.get().strip())

    def show_area(self, area: str, search: str = '') -> bool:
        """ R66 (for DEV-BBS 'show in the route audit', PRIO 87 R4): opens an area of the audit, the search text
            visible in the search field and filtered over its trace (model.set_filter, like typing it).
            A network frame (PRIO 101, NET_AREAS): search is a call it marks (frame.mark, e.g. a BBS partner in
            net_fwd), '' marks nothing.
            False: no model or the area is not there / not available (nothing changes then). """
        if any(area == a for a, _k, _c in NET_AREAS):
            try:
                if self._nav.exists(area):
                    self._nav.selection_set(area)
                    self._nav.see(area)
                self._show_net(area)
                frame = self._net_frames.get(area)
                if frame is not None and hasattr(frame, 'mark'):
                    frame.mark(str(search or ''))
            except tk.TclError:
                return False                            # the window is going
            return True
        if self.model is None or not self.model.select(area):
            return False
        try:
            if self._nav.exists(area):
                self._nav.selection_set(area)
                self._nav.see(area)
            self._search_var.set(str(search or ''))     # the trace filters
            self._search_entry.icursor(tk.END)
        except tk.TclError:
            return False                                # the window is going
        return True

    def _nav_selected(self, _event=None):
        sel = self._nav.selection()
        if sel and any(sel[0] == a for a, _k, _c in NET_AREAS):
            self._show_net(sel[0])
            return
        self._show_net('')
        if not sel or self.model is None:
            return
        if sel[0] in self._reasons:
            self._status.configure(text=self._getTabStr('ra_not_available') + ' · ' +
                                   self._getTabStr(self._reasons[sel[0]] or 'stat_not_available'))
            return
        self.model.select(sel[0])

    def _show_net(self, area: str):
        """ PRIO 101: one network frame instead of the audit body ('' = back to the audit body) """
        if area == self._net_area:
            return
        self._net_area = area
        for widget in getattr(self, '_audit_filters', ()):
            widget.state(['disabled'] if area else ['!disabled'])
        for frame in self._net_frames.values():
            frame.pack_forget()
        if not area:
            self._net_box.pack_forget()
            self._audit_box.pack(fill=tk.BOTH, expand=True)
            return
        frame = self._net_frames.get(area)
        if frame is None:
            frame = self._net_frames[area] = frame_class(area)(self._net_box, self._root_win)
            if hasattr(frame, 'set_findings'):       # FWD frame (R71 C4): the BBS findings, a jump to them
                frame.on_findings = lambda: self.show_area(SUGGESTIONS)
                frame.set_findings(*self._bbs_findings())
        self._audit_box.pack_forget()
        self._net_box.pack(fill=tk.BOTH, expand=True)
        frame.pack(fill=tk.BOTH, expand=True)
        frame.start()

    def _bbs_findings(self) -> tuple:
        """ R71 C4 (DEV-BBS BBS>GUI-2-28): the open suggestions of kind 'bbs' - (n, {box: n} by params['box']);
            hidden ones do not count """
        n, by_box = 0, {}
        for sug in (self._sug or {}).get('open') or ():
            if getattr(sug, 'kind', '') != 'bbs':
                continue
            n += 1
            box = str((getattr(sug, 'params', None) or {}).get('box') or '').upper()
            if box:
                by_box[box] = by_box.get(box, 0) + 1
        return n, by_box

    def _show_in_lagebild(self, iid):
        """ PRIO 101 R71 B1: the target of a route in the Lagebild frame of this window (its surroundings) """
        from gui.gui_classes.row_menu_model import call_from_shown
        from gui.netmap.open import NET_LAGEBILD
        call = call_from_shown(self._table.tree.set(iid, 'target')).upper()
        if call:
            self.show_area(NET_LAGEBILD, search=call)

    @staticmethod
    def _lagebild_ok(_values) -> bool:
        from gui.netmap.open import lagebild_available
        return lagebild_available()

    def _route_selected(self, _event=None):
        sel = self._table.tree.selection()
        if self.model is None or not sel:
            return
        try:
            row = self._rows[int(sel[0])]
        except (ValueError, IndexError):
            return
        self.model.select_route(row[COL['id']])

    def _model_changed(self, what):
        if what == 'suggestion':
            self._show_suggestion()
            return
        if what == 'area':
            # only a new area empties: a refresh ('range', every REFRESH_MS) keeps what is shown until the
            # answers are there - a missing answer never empties a view (user find 24.12.)
            self._clear_detail()
            self._tables = {}
        if what == 'area':
            self._fill_tabs()
        if what in ('area', 'tab'):
            self._show_tab()
        self._reload()

    # ================================================================ sub tabs (R3)
    def _fill_tabs(self):
        for child in self._tab_bar.winfo_children():
            child.destroy()
        tabs = self.model.tabs() if self.model is not None else []
        self._tab_var.set(self.model.tab if self.model is not None else ROUTES_TAB)
        if len(tabs) < 2:
            return
        for tab_id, key in tabs:
            ttk.Radiobutton(self._tab_bar, text=self._getTabStr(key), value=tab_id, variable=self._tab_var,
                            style='Toolbutton', command=lambda t=tab_id: self.model.select_tab(t)
                            ).pack(side=tk.LEFT, padx=(0, 2))

    def _show_tab(self):
        if self.model is not None and self.model.area == SUGGESTIONS:
            self._routes_box.pack_forget()
            self._other_box.pack_forget()
            self._overview_box.pack_forget()
            self._sug_box.pack(fill=tk.BOTH, expand=True)
            return
        self._sug_box.pack_forget()
        if self.model is not None and self.model.area == OVERVIEW:
            self._routes_box.pack_forget()
            self._other_box.pack_forget()
            self._overview_box.pack(fill=tk.BOTH, expand=True)
            return
        self._overview_box.pack_forget()
        on_routes = self.model is None or self.model.tab == ROUTES_TAB
        if on_routes:
            self._other_box.pack_forget()
            self._routes_box.pack(fill=tk.BOTH, expand=True)
            self._cc_place()
            return
        self._routes_box.pack_forget()
        self._other_box.pack(fill=tk.BOTH, expand=True)
        self._build_other(self.model.tab)
        self._show_other()

    def _build_other(self, table_id):
        if self._other is not None and self._other_id == table_id:
            return
        s = self._getTabStr
        if self._other is not None:
            self._other.destroy()
        if table_id == rf.NEIGHBOUR_TABLE:
            cols = [(c, s(k), w, a) for c, k, w, a in NBR_COLS]
            self._note.configure(text=s('ra_lb_note'))
        else:
            tdef = next((t for t in self.model.tables() if t['id'] == table_id), {})
            cols = [(c['id'], s(c.get('title_key', c['id'])), 110,
                     tk.E if c.get('unit') in ('count', 'percent') else tk.W) for c in tdef.get('columns', [])]
            self._note.configure(text='')
        self._other = SortableTree(self._other_box, cols or [('value', '', 200)], height=14, translate=False)
        self._other.pack(fill=tk.BOTH, expand=True, pady=(4, 0))
        self._other.row_menu([('copy_rows', 'rm_copy_rows')])
        if table_id == rf.NEIGHBOUR_TABLE:          # PRIO 96 9.3: the single values behind 'Susp.'
            self._other_tip = CellTip(self._other.tree, self._nbr_tip)
        self._other_id = table_id

    # ================================================================ data
    def _reload(self):
        if self.model is None:
            return
        self._gen += 1
        gen = self._gen
        m = self.model
        self._range_lbl.configure(text=self._getTabStr('stat_win_from_to').format(_time(m.start), _time(m.end)))
        for name, btn in self._period_btn.items():
            btn.state(['pressed'] if name == m.period_name else ['!pressed'])
        requests = m.requests()
        self._pending = len(requests)
        if self._kpis_area != m.area:
            self._kpis = {}
            self._kpis_area = m.area
        if m.area in (OVERVIEW, SUGGESTIONS):
            self._rows = []
            self._table.set_rows([])
        inbox = self._inbox
        for req in requests:
            def done(result, req=req):
                inbox.put((gen, req, result))
            hit = self._hub.cached(req.kind, req.provider_id, callback=done, **req.args)
            if hit is not None:
                self._on_result(gen, req, hit)
        self._update_status()

    def _poll(self):
        self._poll_id = None
        poll = getattr(self._hub, 'poll', None)
        if callable(poll):
            poll()                          # FacadeHub: asks again for the requests still pending
        while True:
            try:
                gen, req, result = self._inbox.get_nowait()
            except queue.Empty:
                break
            if gen is EXPORT:
                self._on_export(req, result)
                continue
            self._on_result(gen, req, result)
        self._poll_id = self.after(POLL_MS, self._poll)

    def _schedule_refresh(self):
        def tick():
            self._after_ids = [a for a in self._after_ids if a != after_id]
            try:
                self.model.refresh()
            except Exception as ex:
                log_throttled(logger, logging.WARNING, ('route-audit-refresh', type(ex).__name__),
                              f'Route audit: refresh failed: {ex!r}', throttle=REFRESH_LOG)
            self._schedule_refresh()
        after_id = self.after(REFRESH_MS, tick)
        self._after_ids.append(after_id)

    def _on_result(self, gen, req, result):
        if gen != self._gen or not self.winfo_exists():
            return
        self._pending = max(0, self._pending - 1)
        try:
            self._show(req, result)
        except Exception as ex:             # odd data must never break the window
            logger.warning(f'Route audit: {req.kind} not shown: {ex!r}')
        self._update_status()

    def _update_status(self):
        s = self._getTabStr
        if self._pending:
            text = s('stat_win_loading')
        elif self.model is not None and self.model.area == SUGGESTIONS:
            text = f"{s('ra_k_suggestions')}: {len((self._sug or {}).get('open') or [])}"
        elif self.model is not None and self.model.area == OVERVIEW:
            text = ''                                   # no routes here (the hint says where they are)
        else:
            total = max(len(self._rows), getattr(self, '_rows_total', 0) or 0)   # a net client got the newest
            shown = min(ROWS_SHOWN, len(self._rows))
            text = (s('ra_status_cut').format(shown, total) if total > shown
                    else s('ra_status').format(total))
        if self._export_note:
            text = f'{text}  –  {self._export_note}'
        self._status.configure(text=text)

    def _on_export(self, path: str, error: str):
        """ Tk thread: result of the CSV thread into the status line (stays until the next export) """
        s = self._getTabStr
        self._export_note = (s('ra_csv_failed').format(path=path, error=error) if error
                             else s('ra_csv_saved').format(path=path))
        try:
            self._update_status()
        except tk.TclError:                 # window closed meanwhile
            pass

    # ================================================================ drawing
    def _show(self, req, result):
        """ result None: the provider had no answer (hub busy, snapshot not ready, provider failed) - the view
            keeps what it shows; only a real answer (an empty one too) replaces it """
        if req.kind == 'kpis':
            if result is not None or req.provider_id not in self._kpis:
                self._kpis[req.provider_id] = list(result or [])    # [(provider id, Kpi)]
            self._show_tiles()
        elif req.kind == 'routes':
            if result is not None or not self._rows:
                self._show_routes(result)
            self._show_tiles()
        elif req.kind == 'route_detail':
            rid = req.args.get('route_id', '')
            if result is not None or rid != self._detail_for:
                self._show_detail(result)
                self._detail_for = rid if result is not None else ''
        elif req.kind == 'table':
            table_id = req.args.get('table_id')
            if result is not None or table_id not in self._tables:
                self._tables[table_id] = result
            self._show_tiles()
            self._show_other()
        elif req.kind == 'suggestions':
            if isinstance(result, dict) or self._sug is None:
                self._sug = result if isinstance(result, dict) else None
            self._show_tiles()
            self._show_suggestions()
            for frame in self._net_frames.values():
                if hasattr(frame, 'set_findings'):
                    frame.set_findings(*self._bbs_findings())

    def _show_tiles(self):
        tiles = [pair for pairs in self._kpis.values() for pair in pairs]
        m = self.model
        counted = m is not None and m.counted_hops()        # BBS: a plain count, no 'hops unknown' tile
        known = not counted and any(h is not None for h, _a in route_hops(self._rows))
        if m is not None and m.area != OVERVIEW and (m.has_findings() or known):
            nbr = getattr(self._tables.get(rf.NEIGHBOUR_TABLE), 'rows', None) or []
            counts = rf.summary(nbr, hops_states(self._rows, counted), m.hours())
            for key, title in LOCAL_KPIS:
                if key != 'hops_unknown' and not m.has_findings():
                    continue
                tiles.append((m.area, Kpi(f'lb_{key}', title, counts[key],
                                          severity='warn' if counts[key] else 'ok', public=False)))
        if m is not None and m.area in (OVERVIEW, SUGGESTIONS) and self._sug is not None:
            n = len(self._sug.get('open') or [])
            tiles.append((SUGGESTIONS, Kpi('suggestions', 'ra_k_suggestions', n, severity='warn' if n else 'ok',
                                           public=False)))
        self._tiles.set_data(tiles, None, self._area_titles)

    # ---------------------------------------------------------------- suggestions (R6)
    def _sug_text(self, key, params) -> str:
        try:
            return self._getTabStr(key).format(**(params or {}))
        except (KeyError, IndexError, ValueError):
            return self._getTabStr(key)

    def _show_suggestions(self):
        s = self._getTabStr
        res = self._sug or {}
        # (suggestion, hidden): False open, True hidden, RESOLVED resolved (truthy: no report, no take-over)
        pairs = [(sug, False) for sug in res.get('open') or []] + [(sug, True) for sug in res.get('hidden') or []] \
            + [(sug, RESOLVED) for sug in res.get('resolved') or []]
        if self._nav.exists(SUGGESTIONS):
            self._nav.item(SUGGESTIONS, text=f"{s('ra_suggestions')} ({len(res.get('open') or [])})")
        if self.model is None or self.model.area != SUGGESTIONS:
            return
        self._sug_rows = pairs
        rows = []
        for idx, (sug, hidden) in enumerate(pairs):
            title = self._sug_text(sug.title_key, sug.params)
            if hidden:
                title += ' ' + s('ra_s_resolved_mark' if hidden == RESOLVED else 'ra_s_hidden_mark')
            rows.append((idx, [s(f'ra_s_risk_{sug.risk}'), s(f'ra_kind_{sug.kind}'), sug.rule, title,
                               _time(sug.since)], ('off',) if hidden else
                         ((RISK_TAG[sug.risk],) if RISK_TAG.get(sug.risk) else ())))
        self._sug_tree.set_rows(rows)
        if not pairs:
            self._sug_info['ra_s_reason'].configure(text=s('ra_s_none'))
        self._show_suggestion()

    def _chosen_suggestion(self):
        sid = self.model.suggestion_id if self.model is not None else ''
        return next(((sug, hidden) for sug, hidden in self._sug_rows if sug.id == sid), (None, False))

    def _show_suggestion(self):
        s = self._getTabStr
        sug, hidden = self._chosen_suggestion()
        if sug is None:
            for key, lbl in self._sug_info.items():
                if key != 'ra_s_reason' or self._sug_rows:
                    lbl.configure(text='')
            self._hide_btn.configure(state=tk.DISABLED, text=s('ra_s_hide'))
            self._resolve_btn.configure(state=tk.DISABLED, text=s('ra_s_resolve'))
            self._update_take(None)
            return
        self._sug_info['ra_s_reason'].configure(text=self._sug_text(sug.reason_key, sug.reason_params))
        # the benefit may name the same things as the reason (BBS: the alternative partner, PRIO 87)
        self._sug_info['ra_s_benefit'].configure(text=self._sug_text(sug.benefit_key, sug.reason_params))
        self._sug_info['ra_s_c_risk'].configure(text=s(f'ra_s_risk_{sug.risk}'))
        self._hide_btn.configure(state=tk.DISABLED if hidden == RESOLVED else tk.NORMAL,
                                 text=s('ra_s_unhide') if hidden is True else s('ra_s_hide'))
        self._resolve_btn.configure(state=tk.NORMAL,
                                    text=s('ra_s_unresolve') if hidden == RESOLVED else s('ra_s_resolve'))
        self._update_take(sug)

    # ---------------------------------------------------------------- take over (R7)
    def _is_admin(self) -> bool:
        """ the UI client of the main window has the role admin (sysop), as the Tools menu (R65) """
        client = getattr(self._root_win, 'ui_client', None)
        return getattr(client, 'role', '') == 'admin'

    def _role(self) -> str:
        return str(getattr(getattr(self._root_win, 'ui_client', None), 'role', '') or '')

    @staticmethod
    def _apply_of(sug):
        return take_over.apply_of(sug)

    def take_state(self, sug) -> tuple:
        """ (ok, reason key) of 'take over' for this suggestion; reason '' or a text key. R83 B13: AX.25 (connect
        dialog, role operator) and NET/ROM (routing window, admin, local only) besides BBS (admin) """
        apply = self._apply_of(sug)
        ok, reason = take_over.state(apply, self._role(), ui_access.remote(self))
        if not ok or apply['owner'] != 'bbs':
            return ok, reason
        try:
            return can_take(self._root_win, apply)
        except Exception:               # noqa: BLE001  the BBS side failing greys the button, never the window
            log_throttled(logger, logging.WARNING, 'route_audit_can_take', 'Route audit: can_take failed',
                          throttle=_TAKE_THROTTLE, exc_info=True)
            return False, 'bbs_draft_bad'

    def _update_take(self, sug):
        s = self._getTabStr
        ok, reason = self.take_state(sug) if sug is not None else (False, '')
        self._take_btn.configure(state=tk.NORMAL if ok else tk.DISABLED)
        self._take_why = '' if ok or not reason else s(reason)
        apply = self._apply_of(sug)
        hint = apply.get('undo_hint_key') if apply else ''
        if hint not in UNDO_HINT_KEYS:
            hint = ''                   # unknown key: no hint rather than a foreign text
        self._take_hint.configure(text=s(hint) if hint else '')

    def _take(self):
        """ the owner's window with the draft; checked again (role, config may have changed). Nothing is applied
        here: BBS settings prefilled, the connect dialog prefilled, the routing window on the way to lock """
        s = self._getTabStr
        sug, _hidden = self._chosen_suggestion()
        ok, reason = self.take_state(sug)
        if ok:
            apply = self._apply_of(sug)
            try:
                ok, reason = {'bbs': lambda a: open_bbs_settings_draft(self._root_win, a),
                              'connect': self._open_connect_draft,
                              'routing': self._open_lock_draft}[apply['owner']](apply)
            except Exception:           # noqa: BLE001
                logger.exception(f"Route audit: take over ({apply.get('owner')}) failed")
                ok, reason = False, 'ra_s_take_failed'
        if reason:
            self._status.configure(text=s(reason))
        self._update_take(sug)

    def _manager(self):
        main = ui_access.main_of(self._root_win) or self._root_win
        return getattr(main, 'toplevel_manager', None)

    def _open_connect_draft(self, apply) -> tuple:
        """ A1/A2: the connect dialog with target, port and way; connecting or saving the favourite is the user's """
        from gui.netmap.open import connect_dialog
        args = apply['args']
        if not connect_dialog(self._root_win, take_over.connect_text(args), take_over.connect_port(args)):
            return False, 'ra_s_take_failed'
        return True, ''

    def _open_lock_draft(self, apply) -> tuple:
        """ N1/N3: the routing window, tab Check, the way chosen and the hint to press "Lock" there """
        manager = self._manager()
        if manager is None or not hasattr(manager, 'open_RoutingTab_win'):
            return False, 'ra_s_take_failed'
        args = apply['args']
        manager.open_RoutingTab_win('network', 'check', select=take_over.routing_select(args))
        win = getattr(manager, 'routingTab_win', None)
        if hasattr(win, 'set_status'):
            s = self._getTabStr
            key = 'ra_s_nr_draft' if args.get('nbr') else 'ra_s_nr_draft_dest'
            win.set_status(s(key).format(dest=args.get('dest', ''), nbr=args.get('nbr', ''),
                                         btn=s('rt_btn_block')))
        return True, ''

    # ---------------------------------------------------------------- the suggestion's row menu (R83 B13)
    def _row_sug(self, iid):
        try:
            return self._sug_rows[int(iid)][0]
        except (TypeError, ValueError, IndexError):
            return None

    def _row_take_ok(self, iid) -> bool:
        sug = self._row_sug(iid)
        return sug is not None and sug.risk in ('low', 'medium') and self.take_state(sug)[0]

    def _take_row(self, iid):
        """ the row is selected by the menu first (RM4): its suggestion is the chosen one """
        self._sug_selected()
        if self._row_sug(iid) is not None:
            self._take()

    def _row_jump_ok(self, iid) -> bool:
        return take_over.jump_of(self._row_sug(iid)) is not None

    def _owner_row(self, iid):
        """ "go to the owner's window" (Suggestion.target): the window only, nothing prefilled beyond the key """
        jump = take_over.jump_of(self._row_sug(iid))
        manager = self._manager()
        if jump is None or manager is None:
            return
        kind, key = jump
        try:
            if kind == 'connect':
                from gui.netmap.open import connect_dialog
                connect_dialog(self._root_win, key)
            elif kind == 'mh':
                manager.open_MH_win()
            elif kind == 'routing':
                manager.open_RoutingTab_win('network', 'check', select=key)
            elif kind == 'bbs_fwd':
                manager.open_settings_window('pms_all_sett')
            elif kind == 'aprs_settings':
                manager.open_settings_window('aprs_sett')
            elif kind == 'aprs':
                manager.open_window('aprs_mon')
        except Exception:               # noqa: BLE001  a menu entry never takes the window down
            logger.exception(f'Route audit: owner window {kind} failed')

    def _copy_reason_row(self, iid):
        sug = self._row_sug(iid)
        if sug is None:
            return
        text = self._sug_text(sug.reason_key, sug.reason_params)
        try:
            self.clipboard_clear()
            self.clipboard_append(text)
        except tk.TclError:
            pass                        # no clipboard (closing window): nothing to copy into

    def _sug_selected(self, _event=None):
        sel = self._sug_tree.tree.selection()
        if self.model is None or not sel:
            return
        try:
            sug, _hidden = self._sug_rows[int(sel[0])]
        except (ValueError, IndexError):
            return
        self.model.select_suggestion(sug.id)

    def _thresholds(self):
        """ L4: thresholds of the rules (route_audit_cfg); saved values apply to the running engine at once """
        from gui.route_audit.thresholds_dlg import ThresholdsDialog
        dlg = getattr(self, '_th_dlg', None)
        if dlg is not None and dlg.winfo_exists():
            dlg.lift()
            return dlg

        def saved(_stored):
            """ R67: the core took the thresholds (routing.audit_set, sent by the dialog): new suggestions """
            if self.model is not None:
                self.model.suggestions_changed()
        self._th_dlg = ThresholdsDialog(self, self._getTabStr, on_saved=saved)
        return self._th_dlg

    def _report(self):
        """ PRIO 89: report of the open BBS suggestions to the sysops of the boxes involved (preview, confirm) """
        from gui.route_audit.report_dlg import ReportDialog
        dlg = getattr(self, '_report_dlg', None)
        if dlg is not None and dlg.winfo_exists():
            dlg.lift()
            return dlg
        sug, hidden = self._chosen_suggestion()
        chosen = sug.id if sug is not None and not hidden and sug.kind == 'bbs' else ''
        self._report_dlg = ReportDialog(self, self._getTabStr, chosen)     # R67: settings from the core
        return self._report_dlg

    def _hide_ok(self, iid) -> bool:
        """ the row menu: a resolved suggestion is not hidden (take the mark back first) """
        try:
            return self._sug_rows[int(iid)][1] != RESOLVED
        except (TypeError, ValueError, IndexError):
            return False

    def _resolve_suggestion(self):
        """ KOORDINATION>BBS-296: mark the chosen suggestion resolved or take the mark back """
        sug, hidden = self._chosen_suggestion()
        if sug is None or self._hub is None:
            return False
        back = hidden == RESOLVED

        def done(ok, error=''):
            if not ok:
                logger.warning(f'Route audit: suggestion {sug.id} not {"taken back" if back else "resolved"}: {error}')
            if self.model is not None:
                self.model.select_suggestion('')
                self.model.suggestions_changed()
        job, why = core_call_then_try(self, 'routeaudit.unresolve' if back else 'routeaudit.resolve', done, id=sug.id)
        if not job:
            done(False, why or 'no connection to the core')
        return bool(job)

    def _hide_suggestion(self):
        sug, hidden = self._chosen_suggestion()
        if sug is None or self._hub is None or hidden == RESOLVED:
            return
        def done(ok, error=''):
            if not ok:
                logger.warning(f'Route audit: suggestion {sug.id} not {"shown" if hidden else "hidden"}: {error}')
            if self.model is not None:
                self.model.select_suggestion('')
                self.model.suggestions_changed()
        name, args = ('routeaudit.unhide', {}) if hidden else ('routeaudit.hide', {'days': HIDE_DAYS})
        job, why = core_call_then_try(self, name, done, id=sug.id, **args)
        if not job:
            done(False, why or 'no connection to the core')

    def _nbr_tip(self, iid: str, column: str) -> str:
        try:
            row = self._other_rows[int(iid)][0]
        except (ValueError, IndexError, TypeError):
            return ''
        return stab_tip(row, column, self._getTabStr)

    def _show_other(self):
        m = self.model
        if m is None or m.tab == ROUTES_TAB or self._other is None:
            return
        table = self._tables.get(m.tab)
        raw = list(getattr(table, 'rows', None) or [])
        s = self._getTabStr
        rows = []
        if m.tab == rf.NEIGHBOUR_TABLE:
            view = neighbour_view(raw, m.hours())
            self._other_rows = view
            for idx, (row, found) in enumerate(view):
                text = ', '.join(s(f'ra_lb_f_{f}') for f in found) or '–'
                cells = []
                for col, _k, _w, _a in NBR_COLS:
                    if col == 'finding':
                        cells.append(text)
                    elif col == 'last':
                        cells.append(_time(row.get('last')))
                    elif col in STAB_COLS:
                        cells.append(stab_cell(row, col))
                    else:
                        value = row.get(col)
                        cells.append('–' if value is None else value)
                rows.append((idx, cells, (FINDING_TAG[found[0]],) if found else ()))
        else:
            self._other_rows = raw
            tdef = next((t for t in m.tables() if t['id'] == m.tab), {})
            units = [c.get('unit', '') for c in tdef.get('columns', [])]
            for idx, row in enumerate(raw):
                cells, tag = [], ()
                for col, value in enumerate(row):
                    unit = units[col] if col < len(units) else ''
                    if value is None:
                        cells.append('–')
                    elif isinstance(value, bool):       # R83 (user): yes / no, translated - not 'True'
                        cells.append(s('stat_win_yes' if value else 'stat_win_no'))
                    elif unit == 'key':                 # a text key (BBS route state, PRIO 87)
                        cells.append(s(str(value)))
                        tag = STATE_TAG.get(value, tag)
                    elif unit == 'time':
                        cells.append(_time(value))
                    elif isinstance(value, (list, tuple)):
                        cells.append(' > '.join(str(v) for v in value))
                    elif unit == 'percent' and isinstance(value, (int, float)):
                        cells.append(f'{value:.0f}')
                    else:
                        cells.append(value)
                rows.append((idx, cells, tag))
        self._other.set_rows(rows[:ROWS_SHOWN])

    def _show_routes(self, table):
        s = self._getTabStr
        self._rows = list(getattr(table, 'rows', None) or [])
        total = getattr(table, 'rows_total', None)
        self._rows_total = total if isinstance(total, int) else 0
        direct = s('ra_direct')
        rows = []
        # rows come newest first: the Tk table gets at most ROWS_SHOWN (60 000 stations were 237 000 routes - the
        # window hung minutes inserting them); export and the hop states still see every route
        shown = list(zip(self._rows, route_hops(self._rows)))[:ROWS_SHOWN]
        counted = self.model is not None and self.model.counted_hops()      # BBS: the plain count of boxes
        for idx, (row, (hops, assumed)) in enumerate(shown):
            quality = row[COL['quality']]
            tag = ()
            if row[COL['connects']] and quality is not None:
                tag = ('down',) if quality < 30 else (('wait',) if quality < 70 else ())
            rows.append((idx, [row[COL['target']], path_text(row[COL['path']], direct), row[COL['port']],
                               _time(row[COL['last']]), _time(row[COL['heard']]),
                               '–' if row[COL['connects']] is None else row[COL['connects']],
                               '–' if row[COL['ok']] is None else row[COL['ok']],
                               '–' if quality is None else f'{quality:.0f}',
                               rf.hops_text(hops, assumed=assumed, counted=counted)], tag))
        self._feed_rows(rows)

    def _feed_rows(self, rows):
        """ TW-P147-8: the first ROWS_CHUNK rows at once (rows no longer there go first), the rest a chunk per
            Tk round - a big table never holds the Tk thread for long; a newer table stops an older feed """
        self._feed_gen = getattr(self, '_feed_gen', 0) + 1
        self._table.keep_only(iid for iid, _v, _t in rows)
        self._table.add_rows(rows[:ROWS_CHUNK], sort=len(rows) <= ROWS_CHUNK)
        if len(rows) > ROWS_CHUNK:
            self._feed_next(self._feed_gen, rows, ROWS_CHUNK)

    def _feed_next(self, gen, rows, start):
        def step():
            if gen != getattr(self, '_feed_gen', 0):
                return                              # a newer table came meanwhile
            try:
                end = start + ROWS_CHUNK
                self._table.add_rows(rows[start:end], sort=end >= len(rows))
                if end < len(rows):
                    self._feed_next(gen, rows, end)
            except tk.TclError:                     # window closed meanwhile
                pass
        self.after(CHUNK_GAP_MS, step)

    # ================================================================ A16 connect chain (PRIO 144)
    def _cc_area(self) -> bool:
        return self.model is not None and self.model.area == CC_AREA

    def _cc_place(self):
        if self._cc_area():
            self._cc.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=(6, 0))
        else:
            self._cc.pack_forget()

    def _cc_refused(self, error) -> str:
        """ F3 (KOORDINATION 28.12.): net.route / net.station are local_only - locally and for a remote admin
        (N172); the core refuses a remote operator: the hint 'only admin' instead of the core's text """
        if ui_access.LOCAL_ONLY in str(error or ''):
            return self._getTabStr('ra_cc_only_admin')
        return self._getTabStr('nm_refused').format(error=error or '-')

    def _cc_cancel(self):
        for ticket in self._cc_tickets:
            ui_access.core_query_cancel(self, ticket)
        self._cc_tickets = []

    def _cc_period(self) -> str:
        name = getattr(self.model, 'period_name', '') if self.model is not None else ''
        return self._getTabStr(f'stat_win_p_{name}') if name else '-'

    def _cc_show(self, rid: str, facts):
        """ a route chosen (its detail came): the history chain at once, the ways of net.route when they come """
        if not self._cc_area():
            return
        same = rid == self._cc_for
        if not same:
            self._cc_cancel()
            self._cc_route, self._cc_note = None, ''
        self._cc_for, self._cc_facts = rid, dict(facts or {})
        if not rid:
            self._cc.set_chains([], '')
            self._cc.set_check(False)
            return
        self._cc_fill(keep=same)          # a refresh (REFRESH_MS) keeps the chain chosen
        if not same:
            self._cc_ask_route()

    def _cc_fill(self, keep: bool = False):
        s = self._getTabStr
        index = self._cc.index
        hist = cc.history_chain(s, self._cc_for, self._cc_facts, self._cc_period(), self._cc_route)
        _port, _target, digis = cc.split_route_id(self._cc_for)
        chains = [hist] + cc.graph_chains(s, self._cc_route, digis)
        self._cc.set_chains(chains)
        if keep and 0 <= index < len(chains):
            self._cc.chain_box.current(index)
            self._cc.show(index)
        if self._cc_note:                   # a refusal of the core stays shown
            self._cc.set_note(self._cc_note)
        self._cc.set_check(not self._cc_note)

    def _cc_ask_route(self, then=None):
        rid = self._cc_for
        _port, target, _digis = cc.split_route_id(rid)
        if not target:
            return

        def done(ok, error, value):
            if not self._cc_alive() or rid != self._cc_for:
                return
            if ok:
                from core.ui_port.plain import thaw
                self._cc_route, self._cc_note = model_netmap.parse_route(thaw(value), target), ''
                self._cc_fill(keep=True)
            else:
                self._cc_note = self._cc_refused(error)
                self._cc.set_note(self._cc_note)
                self._cc.set_check(ui_access.LOCAL_ONLY not in str(error or ''))
                if ui_access.LOCAL_ONLY in str(error or ''):
                    return
            if then is not None:
                then()
        ticket = ui_access.core_query_async(self, 'net.route', done, dest=target, mode='all',
                                            max_hops=cc.MAX_HOPS)
        if ticket:
            self._cc_tickets.append(ticket)
        elif then is not None:
            then()

    def _cc_check(self):
        """ F2: "check way" sends nothing - it asks net.route again and net.station for each link of the chain
        shown; their last heard time goes into the reasons """
        chain, index, rid = self._cc.current, self._cc.index, self._cc_for
        if chain is None:
            return
        self._cc.set_check(False)
        self._cc.set_note(self._getTabStr('nm_waiting'))
        stations = {}
        calls = [c for c in chain.calls if c]

        def station_done(call):
            def done(ok, _error, value):
                if not self._cc_alive() or rid != self._cc_for:
                    return
                from core.ui_port.plain import thaw
                stations[call] = thaw(value) if ok and value is not None else None
                if len(stations) == len(calls):
                    self._cc_checked(index, stations)
            return done

        def ask_stations():
            if not self._cc_alive() or rid != self._cc_for:
                return
            if not calls:
                self._cc.set_check(True)
                return
            for call in calls:
                ticket = ui_access.core_query_async(self, 'net.station', station_done(call), call=call)
                if ticket:
                    self._cc_tickets.append(ticket)
                else:
                    stations[call] = None
            if len(stations) == len(calls):
                self._cc_checked(index, stations)
        self._cc_ask_route(then=ask_stations)

    def _cc_checked(self, index: int, stations: dict):
        chain = self._cc.chains[index] if 0 <= index < len(self._cc.chains) else None
        if chain is not None:
            self._cc.chain_box.current(index)
            self._cc.show(index)
            self._cc.replace(index, cc.checked(self._getTabStr, chain, stations))
        self._cc.set_check(True)

    def _cc_alive(self) -> bool:
        try:
            return bool(self.winfo_exists())
        except tk.TclError:
            return False

    def _clear_detail(self):
        self._detail_for = ''
        for child in self._chain.winfo_children():
            child.destroy()
        self._detail.set_rows([])

    def _show_detail(self, detail):
        self._clear_detail()
        if self.model is not None:
            self._cc_show(self.model.route_id if detail else '', (detail or {}).get('facts'))
        if not detail:
            return
        s = self._getTabStr
        chain = list(detail.get('chain') or [])
        for idx, hop in enumerate(chain):
            if idx:
                ttk.Label(self._chain, text=' ─ ').pack(side=tk.LEFT)
            text = s('ra_me') if hop == '*' else hop
            ttk.Label(self._chain, text=text, relief=tk.RIDGE, padding=(6, 2)).pack(side=tk.LEFT)
        state = next((st for row, st in zip(self._rows, hops_states(self._rows, self.model.counted_hops()))
                      if row[COL['id']] == self.model.route_id), '')
        if state:
            ttk.Label(self._chain, text=s(f'ra_lb_hops_{state}'), anchor=tk.W).pack(side=tk.LEFT, padx=(12, 0))
        rows = []
        for idx, (when, key, params) in enumerate(reversed(detail.get('rows') or [])):
            params = dict(params or {})
            if 'state' in params:
                params['state'] = s(params['state'])
            try:
                text = s(key).format(**params)
            except (KeyError, IndexError, ValueError):
                text = s(key)
            if isinstance(params.get('more'), int) and params['more'] > 0:     # NET/ROM: changes in between
                text += ' ' + s('ra_d_nr_more').format(more=params['more'])
            rows.append((idx, [_time(when), text], ()))
        self._detail.set_rows(rows)

    # ================================================================ export
    def _export(self):
        """ the route table as CSV (calls only with the tick, hosts never in plain text); own thread """
        s = self._getTabStr

        def stamp(ts):
            return datetime.fromtimestamp(ts).strftime('%Y-%m-%d %H:%M:%S') if ts else ''
        if self.model is not None and self.model.tab == rf.NEIGHBOUR_TABLE:
            data = Table(rf.NEIGHBOUR_TABLE, export_neighbour_rows(
                self._other_rows, self._calls_var.get(), lambda f: s(f'ra_lb_f_{f}')))
            for row in data.rows:
                row[-1] = stamp(row[-1])
            keys = {c: k for c, k, _w, _a in NBR_COLS}      # the CSV keeps its columns (NEIGHBOUR_EXPORT)
            name, heads = 'popt_route_neighbours.csv', [keys[c] for c in NEIGHBOUR_EXPORT]
        elif self.model is not None and (self.model.tab != ROUTES_TAB or self.model.area == SUGGESTIONS):
            return                          # other provider tables, suggestions: no export (calls not masked)
        else:
            data = Table('routes', export_rows(self._rows, self._calls_var.get(), s('ra_direct'),
                                               counted=self.model is not None and self.model.counted_hops()))
            for row in data.rows:
                row[3], row[4] = stamp(row[3]), stamp(row[4])
            name, heads = 'popt_routes.csv', EXPORT_HEADS
        path = filedialog.asksaveasfilename(parent=self, defaultextension='.csv', initialfile=name,
                                            filetypes=[('CSV', '*.csv')])
        if not path:
            return
        labels = {'__columns__': [s(c) for c in heads]}
        inbox = self._inbox

        def job():
            error = ''
            try:
                with open(path, 'w', newline='', encoding='utf-8') as file:
                    csv_export.write(file, data, labels=labels)
            except Exception as ex:   # noqa: BLE001 - report, the window stays usable
                logger.error(f'Route audit: CSV export failed: {ex!r}')
                error = getattr(ex, 'strerror', None) or str(ex) or type(ex).__name__
            inbox.put((EXPORT, path, error))  # thread-safe; _poll shows it in the Tk thread
        threading.Thread(target=job, name='RouteAuditCSV', daemon=True).start()

    # ================================================================ close
    def destroy_win(self):
        for after_id in self._after_ids:
            try:
                self.after_cancel(after_id)
            except tk.TclError:   # window or binding already gone on close
                pass
        self._after_ids = []
        if self._poll_id is not None:
            try:
                self.after_cancel(self._poll_id)
            except tk.TclError:   # window or binding already gone on close
                pass
            self._poll_id = None
        self._gen += 1
        self._cc_cancel()
        for var, trace_id in self._traces:
            try:
                var.trace_remove('write', trace_id)
            except tk.TclError:   # window or binding already gone on close
                pass
        self._traces = []
        super().destroy_win()
