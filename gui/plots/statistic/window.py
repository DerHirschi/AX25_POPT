"""
    PoPT - central statistics window (DEV-Statistik S4, sketch berichte/SKIZZE_STATISTIK_ZENTRALE.md).

    Frame: period bar (presets, earlier/later, back, reload, resolution, comparison), navigation
    (areas and views from the statistics hub, unavailable areas greyed with reason), panel area and
    status line; panels in panels.py. State lives in the Tk-free StatViewModel (model.py). Data only through the hub:
    hub.cached() runs the requests in the hub thread; the callbacks only put the results into a queue
    that the window empties in the Tk thread (after() timer), so no Tk call ever leaves the Tk thread.
    Fern-S2 order 8 (KOORDINATION>GUI-2-62): the hub is a FacadeHub (facade_hub.py) over the S2 facade (stats.*,
    DEV-Statistik); it hands pending results to the same callbacks from the window's poll.
"""
import gc
import os
import queue
import threading
import time
import tkinter as tk
from datetime import datetime
from tkinter import filedialog, messagebox, ttk

from cfg.logger_config import logger
import core.statistics.audit as audit
import core.statistics.csv_export as csv_export
from gui.gui_classes.guiCL_bind import bind_class_owned
from gui.guiToplevelBase import PoPTToplevel
from gui.gui_classes import call_menu
from gui.gui_classes.guiCL_row_menu import call_from_shown, open_station_monitor
from gui.gui_classes.guiCL_tooltip import Tooltip
from gui.guiMain.mon_filter_model import only_call_config
from gui.plots.statistic.model import (AUDIT, COMPARE_MODES, ENTITY_PANEL, FIXED_AREAS, OVERVIEW, PERIOD_NAMES,
                                       RESOLUTIONS, StatViewModel)
from gui.plots.statistic.entity_picker import EntityPicker, summary
from gui.plots.statistic.panels import AuditPanel, ChartPanel, EventsPanel, KpiTiles, TablePanel
from gui.routing.common import palette, theme_background
import fnc.date_fmt as date_fmt  # PRIO 184 (rest d): the date format of the GUI

REFRESH_MS = 30000          # preset periods follow the clock
PENDING_MAX_S = 600.0       # a load still running holds the refresh back at most this long (a lost answer)
POLL_MS = 100               # results from the hub thread
LOADING_IID = '__loading__'  # GUI-2-112: navigation row of a provider whose description is on the way
DEFAULT_ENTITIES = 5        # more entities than this and none chosen: the provider's first ones are preselected
ICONIC_POLL_MS = 1000       # minimised: results wait in the queue, poll only checks the state
RESET_RELOAD_MS = 500       # after stats.port_reset: reload once the core tasker ran the job
TIME_FMT = '%d.%m.%Y %H:%M'
RANGE_FMT = '%d.%m.%y %H:%M'     # period bar: two-digit year, the bar fits classic on DejaVu (GUI-2, R43)
RANGE_WIDTH = 33                 # characters of the period label (longest: '{} bis {}' with RANGE_FMT)
AUDIT_COLORS = {'alarm': 'down', 'warn': 'wait', 'info': 'static'}     # palette names of the severities


def get_facade_hub(root_win):
    """ the statistics hub as the window sees it: FacadeHub over the S2 facade (Fern-S2 order 8, stats.*),
    None without a UiClient """
    from gui.plots.statistic.facade_hub import FacadeHub
    getter = getattr(root_win, 'get_ui_client', None)
    ui = getter() if callable(getter) else None
    return FacadeHub(ui, owner=root_win) if ui is not None else None


class ScrollArea(ttk.Frame):
    """ vertical scrolling for the panel grid: the inner frame takes the canvas width and at least its height
    (rows with weight share extra room); the bar shows only when the panels need more height. Mouse wheel
    anywhere over the area scrolls it, except over tables (they scroll themselves). """

    def __init__(self, master):
        super().__init__(master)
        self.canvas = tk.Canvas(self, highlightthickness=0, borderwidth=0,
                                background=theme_background(self) or None)
        self.bar = ttk.Scrollbar(self, orient=tk.VERTICAL, command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=self.bar.set)
        self.canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        self.inner = ttk.Frame(self.canvas)
        self._item = self.canvas.create_window(0, 0, window=self.inner, anchor=tk.NW)
        self._bar_shown = False
        self.canvas.bind('<Configure>', self._fit, add='+')
        self.inner.bind('<Configure>', self._fit, add='+')
        self._tag = f'StatScroll{id(self)}'      # own bind tag: no bind_all, other windows keep their wheel
        for seq in ('<MouseWheel>', '<Button-4>', '<Button-5>'):
            # the Tcl command goes with this frame (B-0369; plain bind_class left one per view change behind)
            bind_class_owned(self, self._tag, seq, self._scrolled)
        self.tag_wheel(self.canvas)

    def needs_scroll(self) -> bool:
        return self.inner.winfo_reqheight() > self.canvas.winfo_height() > 1

    def _fit(self, _event=None):
        width, height = self.canvas.winfo_width(), self.canvas.winfo_height()
        need = self.inner.winfo_reqheight()
        full = max(need, height)
        self.canvas.itemconfigure(self._item, width=width, height=full)
        self.canvas.configure(scrollregion=(0, 0, width, full))
        show = need > height > 1
        if show != self._bar_shown:
            self._bar_shown = show
            if show:
                self.bar.pack(side=tk.RIGHT, fill=tk.Y, before=self.canvas)
            else:
                self.bar.pack_forget()
                self.canvas.yview_moveto(0)

    def tag_wheel(self, widget=None):
        """ the wheel scrolls the area over widget and everything below it (call after adding panels);
        tables (Treeview) scroll themselves """
        widget = widget or self.inner
        try:
            if widget.winfo_class() != 'Treeview' and self._tag not in widget.bindtags():
                widget.bindtags(widget.bindtags() + (self._tag,))
            for child in widget.winfo_children():
                self.tag_wheel(child)
        except tk.TclError:   # window or binding already gone on close
            pass

    def _scrolled(self, event):
        if not self._bar_shown:
            return
        if getattr(event, 'num', None) == 4 or getattr(event, 'delta', 0) > 0:
            self.canvas.yview_scroll(-1, 'units')
        else:
            self.canvas.yview_scroll(1, 'units')


def stats_role_locked() -> bool:
    """ GCV-31: True when the remote login does not offer the statistics (stats.cached) - locally False """
    from gui.guiMain.ui_access import login_offers
    return login_offers('stats.cached') is False


class StatWindow(PoPTToplevel):
    def __init__(self, root_win, hub=None, manager_attr: str = ''):
        """ hub: StatisticsHub (default: the core's); manager_attr: slot in the ToplevelManager """
        # GCV-31: the remote login's role may not read stats.* (local for operator / viewer; the user 31.12.: only a
        # note) - no hub, so nothing is asked that is refused for sure, and the window says why
        self._role_locked = hub is None and stats_role_locked()
        self._hub = hub if hub is not None else (None if self._role_locked else get_facade_hub(root_win))
        super().__init__(root_win, size=(1100, 720), manager_attr=manager_attr)
        self.title(self._getTabStr('stat_win_title'))
        self._gen = 0                       # request generation: older results are dropped
        self._results = {}                  # (panel, compare) -> result
        self._note = ''                     # status hint kept until the next navigation (area not available)
        self._entity_list = []              # [Entity] of the open view (provider order)
        self._ent_bar = None
        self._picker = None                 # open EntityPicker (R48)
        self._ent_defaulted = set()         # views whose default selection was set once
        self._pending = 0
        self._reload_t = 0.0
        self._after_ids = []
        self._inbox = queue.SimpleQueue()   # (gen, request, result) from the hub thread
        self._export_inbox = queue.SimpleQueue()    # (ok, path or error) from the CSV export thread
        self._poll_id = None
        self._traces = []                   # (variable, trace id), removed in destroy_win (B-0369)
        self._missed_refresh = False
        self._refresh_error = None      # last refresh error (logged once)
        self.model = StatViewModel(self._hub) if self._hub is not None else None
        from gui.plots.statistic.load_diag import LoadDiag
        self._diag = LoadDiag()             # GUI-2-112: load and drawing times in the log
        self._build()
        self.bind('<Map>', self._on_map, add='+')
        if self.model is None:
            self._status.configure(text=self._getTabStr('stat_win_not_available').format(
                self._getTabStr('stat_not_available')))
            if self._role_locked:
                from gui.guiMain.unread_note import role_refused
                role_refused(self, self._getTabStr('stat_win_title'))
            return
        self.model.subscribe(self._model_changed)
        self._fill_nav()
        self._sync_bar()
        self._reload()
        self._schedule_refresh()
        self._poll()

    # ================================================================ layout
    def _build(self):
        s = self._getTabStr
        menubar = tk.Menu(self, tearoff=False)
        data_menu = tk.Menu(menubar, tearoff=False)
        data_menu.add_command(label=s('stat_ret_menu'), command=self._retention)      # S2b: night job compaction
        data_menu.add_separator()
        data_menu.add_command(label=s('del_all'), command=self._reset_port_stat)
        menubar.add_cascade(label=s('stat_menu_data'), menu=data_menu, underline=0)
        self.config(menu=menubar)
        # one ttk frame over the whole window: the paddings below show the theme background, not the
        # unthemed tk.Toplevel one (white stripes under awdark, KOORDINATION>STATISTIK-22)
        root = self.content = ttk.Frame(self)
        root.pack(fill=tk.BOTH, expand=True)
        bar = ttk.Frame(root)
        bar.pack(fill=tk.X, padx=4, pady=(4, 0))
        self._period_btn = {}
        for name in PERIOD_NAMES:
            btn = ttk.Button(bar, text=s(f'stat_win_p_{name}'), width=5,
                             command=lambda n=name: self._call('set_period', n))
            btn.pack(side=tk.LEFT)
            self._period_btn[name] = btn
        self._earlier_btn = ttk.Button(bar, text='◀', width=3, command=lambda: self._call('shift', -1))
        self._earlier_btn.pack(side=tk.LEFT, padx=(8, 0))
        self._earlier_tip = Tooltip(self._earlier_btn, s('stat_win_earlier'))     # symbol only (gap audit K)
        self._range_lbl = ttk.Label(bar, text='', width=RANGE_WIDTH, anchor=tk.CENTER)
        self._range_lbl.pack(side=tk.LEFT)
        self._later_btn = ttk.Button(bar, text='▶', width=3, command=lambda: self._call('shift', 1))
        self._later_btn.pack(side=tk.LEFT)
        self._later_tip = Tooltip(self._later_btn, s('stat_win_later'))
        self._back_btn = ttk.Button(bar, text=s('stat_win_back'), command=lambda: self._call('back'))
        self._back_btn.pack(side=tk.LEFT, padx=(8, 0))
        ttk.Button(bar, text=s('stat_win_reload'), command=self._reload).pack(side=tk.LEFT, padx=(4, 0))

        bar2 = ttk.Frame(root)
        bar2.pack(fill=tk.X, padx=4, pady=(2, 4))
        ttk.Label(bar2, text=s('stat_win_resolution')).pack(side=tk.LEFT)
        self._res_var = tk.StringVar(self, value='auto')
        for res in RESOLUTIONS:
            ttk.Radiobutton(bar2, text=s(f'stat_win_r_{res}'), value=res, variable=self._res_var,
                            command=lambda: self._call('set_resolution', self._res_var.get())).pack(
                side=tk.LEFT, padx=2)
        ttk.Label(bar2, text=s('stat_win_compare')).pack(side=tk.LEFT, padx=(16, 2))
        self._cmp_names = [s(f'stat_win_c_{m or "off"}') for m in COMPARE_MODES]
        self._cmp = ttk.Combobox(bar2, values=self._cmp_names, width=16, state='readonly')
        self._cmp.current(0)
        self._cmp.pack(side=tk.LEFT)
        self._cmp.bind('<<ComboboxSelected>>',
                       lambda _e: self._call('set_compare', COMPARE_MODES[self._cmp.current()]))

        pane = ttk.PanedWindow(root, orient=tk.HORIZONTAL)
        pane.pack(fill=tk.BOTH, expand=True, padx=4)
        nav_frame = ttk.Frame(pane)
        self._nav = ttk.Treeview(nav_frame, show='tree', selectmode='browse')
        self._nav.pack(fill=tk.BOTH, expand=True)
        self._nav.bind('<<TreeviewSelect>>', self._nav_selected)
        off = palette(self).get('off') or palette(self).get('down') or 'grey'
        self._nav.tag_configure('off', foreground=off)
        pane.add(nav_frame, weight=1)
        self.body = ttk.Frame(pane)
        pane.add(self.body, weight=5)

        self._status = ttk.Label(root, text='', anchor=tk.W)
        # packed at the bottom before the pane: the pane gives up height, the status line stays in the window
        self._status.pack(side=tk.BOTTOM, fill=tk.X, padx=6, pady=(2, 4), before=pane)

    def _reset_port_stat(self):
        """ menu Data > delete all: the port statistics (as in the former port statistics window), command
        stats.port_reset (admin); refused: the reason in the status line """
        getter = getattr(self._root_win, 'get_ui_client', None)
        ui = getter() if callable(getter) else None
        if ui is None:
            return
        if messagebox.askokcancel(title=self._getTabStr('msg_box_delete_data'),
                                  message=self._getTabStr('msg_box_delete_data_msg'), parent=self):
            try:
                ui.call('stats.port_reset')
            except Exception as ex:     # noqa: BLE001 - CommandRefused (no admin), core gone
                logger.warning(f'Statistics window: port reset: {ex}')
                self._note = str(ex)
                self._update_status()
                return
            self.after(RESET_RELOAD_MS, self._reload)       # the job runs in the core tasker

    def _call(self, name: str, *args):
        """ the model's method name(*args); without a model (no statistics source, e.g. a remote viewer) nothing -
        R83-2 D7: by name, so a button never reads self.model.<x> before this check """
        if self.model is None:
            return
        try:
            getattr(self.model, name)(*args)
        except ValueError as ex:
            logger.warning(f'Statistics window: {ex}')

    # ================================================================ navigation
    def _fill_nav(self, keep: bool = False):
        """ keep: rebuilt because descriptions came (GUI-2-112) - the selection stays where it was """
        s = self._getTabStr
        nav = self._nav
        sel = nav.selection() if keep else ()
        for iid in nav.get_children(''):
            nav.delete(iid)
        self._reasons = {}
        areas = self.model.nav()
        self._nav_loading = any(a.get('loading') for a in areas) or len(areas) <= len(FIXED_AREAS)
        self._nav_answers = self._hub_answers()
        for area in areas:
            if area['available'] and area['id'] not in FIXED_AREAS and not area['views'] and not area.get('loading'):
                continue        # a provider without views (e.g. only overview KPIs): no empty node (APRS>STATISTIK-5)
            tags = () if area['available'] else ('off',)
            nav.insert('', tk.END, iid=area['id'], text=s(area['title_key']), open=True, tags=tags)
            if not area['available']:
                self._reasons[area['id']] = area['reason']
            if area.get('loading'):
                # GUI-2-112: its views follow when the description is there (the remote GUI never waits for it)
                nav.insert(area['id'], tk.END, iid=f"{area['id']}:{LOADING_IID}", text=s('stat_win_loading'),
                           tags=('off',))
            for view in area['views']:
                nav.insert(area['id'], tk.END, iid=f"{area['id']}:{view['id']}", text=s(view['title_key']))
        self._diag.nav(sum(1 for a in areas if a.get('loading')) + (len(areas) <= len(FIXED_AREAS)))
        if sel and nav.exists(sel[0]):
            nav.selection_set(sel[0])
        elif not sel:
            nav.selection_set(OVERVIEW)
        else:
            area = sel[0].partition(':')[0]
            nav.selection_set(area if nav.exists(area) else OVERVIEW)

    def _hub_answers(self) -> int:
        fnc = getattr(self._hub, 'answers', None)
        return fnc() if callable(fnc) else 0

    def _nav_follow(self):
        """ GUI-2-112 (Tk thread, from the poll): descriptions came while the navigation waits for some - rebuilt
        once per poll at most, the selection kept """
        if not getattr(self, '_nav_loading', False) or self._hub_answers() == getattr(self, '_nav_answers', 0):
            return
        self._fill_nav(keep=True)
        self._sync_nav()

    def _nav_selected(self, _event=None):
        sel = self._nav.selection()
        if not sel:
            return
        area, _sep, view_id = sel[0].partition(':')
        if view_id == LOADING_IID:
            return              # GUI-2-112: the 'loading' row of a provider whose views follow
        if area == self.model.area and (view_id == self.model.view_id or area in FIXED_AREAS):
            return              # GUI-2-112: the navigation was rebuilt (descriptions came) - the same view, no reload
        if area in self._reasons:
            # kept until the next navigation: a late hub result must not overwrite it (_update_status)
            self._note = self._getTabStr('stat_win_not_available').format(
                self._getTabStr(self._reasons[area] or 'stat_not_available'))
            self._update_status()
            return
        self._note = ''
        if not self.model.select(area, view_id) or (area not in FIXED_AREAS and not view_id):
            self._sync_nav()                    # area row: show its first view as selected

    # ================================================================ period bar
    def _sync_bar(self):
        m = self.model
        self._range_lbl.configure(text=self._getTabStr('stat_win_from_to').format(
            date_fmt.strftime(RANGE_FMT, m.start), date_fmt.strftime(RANGE_FMT, m.end)))
        for name, btn in self._period_btn.items():
            btn.state(['pressed'] if name == m.period_name else ['!pressed'])
        self._back_btn.state(['!disabled'] if m.can_back else ['disabled'])
        self._res_var.set(m.resolution)
        self._cmp.current(COMPARE_MODES.index(m.compare))

    def _model_changed(self, what):
        if what == 'filter':                # audit filters: same data, other rows
            self._show_audit()
            return
        if what == 'view':
            self._note = ''
            self._sync_nav()
        self._sync_bar()
        self._reload()

    def _sync_nav(self):
        """ tree selection follows the model (view chosen in code, zoom history) """
        current = self.model.area if self.model.area in FIXED_AREAS else f'{self.model.area}:{self.model.view_id}'
        if self._nav.exists(current) and self._nav.selection() != (current,):
            self._nav.selection_set(current)
            self._nav.see(current)

    def _iconic(self) -> bool:
        try:
            return self.state() == 'iconic'
        except tk.TclError:
            return False

    def _on_map(self, _event=None):
        """ restored from minimised: catch up with a refresh skipped meanwhile """
        if self._missed_refresh and self.model is not None:
            self._missed_refresh = False
            if self.model.period_name:
                self.model.refresh()

    def _schedule_refresh(self):
        def tick():
            self._after_ids = [a for a in self._after_ids if a != after_id]
            try:
                if self._iconic():
                    self._missed_refresh = True     # minimised: no queries, see _on_map
                elif self.model.period_name and not self._loading():
                    self.model.refresh()        # -> 'range' change -> reload
            except Exception as ex:
                # PRIO 28 (DEV-GUI review round 2): an error must not end the refresh silently
                if repr(ex) != self._refresh_error:
                    self._refresh_error = repr(ex)
                    logger.error(f"Statistics window: refresh failed: {ex!r}")
            finally:
                self._schedule_refresh()
        after_id = self.after(REFRESH_MS, tick)
        self._after_ids.append(after_id)

    # ================================================================ data
    def _loading(self) -> bool:
        """ the last load still waits for answers: the refresh waits too. Refreshing then dropped the answers
        (new generation) and queued the whole view again - a view slower than REFRESH_MS (20 ports x 30 days on
        a Pi) never showed and the hub queue grew. """
        return bool(self._pending) and time.monotonic() - self._reload_t < PENDING_MAX_S

    def _reload(self):
        if self.model is None:
            return
        self._reload_t = time.monotonic()
        self._gen += 1
        gen = self._gen
        self._results = {}
        requests = self.model.requests()
        if not self.model.compare:
            self._kpi_cmp = None
            for widget in getattr(self, '_widgets', {}).values():
                if isinstance(widget, ChartPanel):
                    widget.compare = None
        self._pending = len(requests)
        self._diag.started(self._diag_view(), len(requests))
        self.show_requests(requests)
        inbox = self._inbox                 # the hub thread holds only the queue, never the window:
        for req in requests:                # a window freed there would run Tk code outside the Tk thread
            def done(result, req=req):
                inbox.put((gen, req, result))
            hit = self._hub.cached(req.kind, req.provider_id, callback=done, **req.args)
            if hit is not None:                 # buffered result now, a refresh may follow
                self._on_result(gen, req, hit)
        self._update_status()

    def _poll(self):
        """ Tk thread: take the results the hub thread queued (runs while the window is open) """
        self._poll_id = None
        if self._iconic():
            self._poll_id = self.after(ICONIC_POLL_MS, self._poll)
            return
        poll = getattr(self._hub, 'poll', None)
        if callable(poll):
            poll()                          # FacadeHub: asks again for the requests still pending
        self._nav_follow()
        while True:
            try:
                gen, req, result = self._inbox.get_nowait()
            except queue.Empty:
                break
            self._on_result(gen, req, result)
        self._export_results()
        self._poll_id = self.after(POLL_MS, self._poll)

    def _export_results(self):
        """ Tk thread: the outcome of a CSV export in the status line (CLEANUP>STATISTIK-12: a failed write
        was only in the log) """
        while True:
            try:
                ok, what = self._export_inbox.get_nowait()
            except queue.Empty:
                return
            self._note = self._getTabStr('stat_export_done' if ok else 'stat_export_failed').format(what)
            self._update_status()

    def _on_result(self, gen, req, result):
        if gen != self._gen or not self.winfo_exists():
            return
        key = (req.panel, req.kind, req.compare)
        first = key not in self._results
        if first:
            self._pending = max(0, self._pending - 1)
        self._results[key] = result
        t0 = time.monotonic()
        self.show_result(req, result)
        if first:
            self._diag.result(self._diag_view(), time.monotonic() - t0)
        self._update_status()

    def _diag_view(self) -> str:
        return f'{self.model.area}/{self.model.view_id}' if self.model.view_id else str(self.model.area)

    def _update_status(self):
        s = self._getTabStr
        text = s('stat_win_loading') if self._pending else s('stat_win_ready').format(len(self._results))
        note = getattr(self, '_note', '')
        self._status.configure(text=f'{note}  ·  {text}' if note else text)

    # ================================================================ panel area
    def show_requests(self, requests):
        """ new view: rebuild the panel area (a new range keeps the panels, results replace the data) """
        layout = (self.model.area, self.model.view_id)
        if layout == getattr(self, '_layout', None) and self.body.winfo_children():
            return
        self._layout = layout
        self._dispose_panels()
        for child in self.body.winfo_children():
            child.destroy()
        gc.collect()                        # chart cycles (Tk images) freed here in the Tk thread
        self._kpi_cur = self._kpi_cmp = None
        tr = self._getTabStr
        self._area_titles = {a['id']: tr(a['title_key']) for a in self.model.nav()}
        if self.model.area == OVERVIEW:
            ttk.Label(self.body, text=tr('stat_win_kpis')).pack(anchor=tk.W, padx=6, pady=(4, 0))
            # all areas: tiles as far as they fit beside the events list, else as a list (no main scroll, GUI-2 R42)
            self._tiles = KpiTiles(self.body, tr, max_h=self._overview_tiles_room)
            self._tiles.pack(fill=tk.X, padx=4)
            ttk.Label(self.body, text=tr('stat_win_events')).pack(anchor=tk.W, padx=6, pady=(8, 0))
            self._events = EventsPanel(self.body, tr, height=5)     # grows with the window, no main scroll
            self._events.pack(fill=tk.BOTH, expand=True, padx=4, pady=(0, 4))
            return
        if self.model.area == AUDIT:
            self._build_audit()
            return
        panels = self.model.panels()
        if not panels:
            ttk.Label(self.body, text=tr('stat_win_no_view')).pack(padx=8, pady=8)
            return
        self._close_picker()                # another view: its own entities
        self._entity_list, self._ent_bar = [], None
        if self.model.entity_type():
            self._ent_bar = ttk.Frame(self.body)
            self._ent_bar.pack(fill=tk.X, padx=4, pady=(2, 0))
        desc = self.model.describe(self.model.area)
        metrics = {m['id']: m for m in desc.get('metrics', [])}
        tables = {t['id']: t for t in desc.get('tables', [])}
        ttk.Label(self.body, text=tr('stat_win_zoom_hint')).pack(side=tk.BOTTOM, anchor=tk.E, padx=6)
        self._scroll = ScrollArea(self.body)        # many panels: each keeps its height, the area scrolls
        self._scroll.pack(fill=tk.BOTH, expand=True)
        grid = self._scroll.inner
        row = col = 0
        weights = {}                                # row -> weight (charts 2, tables 1, tiles 0)
        lone = None                                 # chart alone in the left column of the current row

        def widen():                                # a chart without a neighbour takes the whole row
            if lone is not None:
                lone.grid_configure(columnspan=2)

        for idx, panel in enumerate(panels):
            refs = panel.get('refs') or []
            if panel.get('type') == 'kpi':
                if col:
                    widen()
                    row, col = row + 1, 0
                widget = KpiTiles(grid, tr)
                widget.refs = list(refs)            # the view shows only these KPIs of its provider
                widget.grid(row=row, column=0, columnspan=2, sticky='nsew', padx=3, pady=3)
                weights[row] = 0
                row += 1
            elif panel.get('type') == 'table' and refs and refs[0] in tables:
                if col:
                    widen()
                    row, col = row + 1, 0
                on_row = (self._entity_row_clicked if tables[refs[0]].get('entity_type')
                          and tables[refs[0]].get('entity_type') == self.model.entity_type() else None)
                widget = TablePanel(grid, tables[refs[0]], tr, call_actions=self._call_actions(), on_row=on_row)
                widget.grid(row=row, column=0, columnspan=2, sticky='nsew', padx=3, pady=3)
                weights[row] = 1
                row += 1
            else:
                widget = ChartPanel(grid, panel, metrics, tr, on_zoom=self._zoom, tables=tables)
                widget.grid(row=row, column=col, sticky='nsew', padx=3, pady=3)
                weights[row] = 2
                lone = widget if col == 0 else None
                col += 1
                if col == 2:
                    row, col = row + 1, 0
            self._widgets[idx] = widget
        if col:
            widen()
        for r, weight in weights.items():
            grid.rowconfigure(r, weight=weight)
        grid.columnconfigure(0, weight=1, uniform='col')
        grid.columnconfigure(1, weight=1, uniform='col')
        self._scroll.tag_wheel()

    def _dispose_panels(self):
        """ free the figures of the chart panels (view change, close) """
        for widget in getattr(self, '_widgets', {}).values():
            if isinstance(widget, ChartPanel):
                widget.dispose()
        self._widgets = {}

    def _zoom(self, start, end):
        self._call('zoom', start, end)

    def show_result(self, req, result):
        """ one answer of the hub into its panel; a panel that fails on odd data stays empty, the window lives """
        try:
            self._show_result(req, result)
        except Exception as ex:
            logger.warning(f'Statistics window: {req.kind} for panel {req.panel} not shown: {ex!r}')

    def _show_result(self, req, result):
        if self.model.area == AUDIT:
            if req.kind == 'audit':
                self._audit_data = result or {}
                self._show_audit()
            return
        if self.model.area == OVERVIEW:
            if req.kind == 'kpis':
                if req.compare:
                    self._kpi_cmp = result or []
                else:
                    self._kpi_cur = result or []
                self._tiles.set_data(self._kpi_cur or [], self._kpi_cmp if self.model.compare else None,
                                     self._area_titles)
            elif req.kind == 'events':
                self._events.set_data(result or [], self._area_titles)
            return
        if req.kind == 'entities' and req.panel == ENTITY_PANEL:
            self._show_entities(list(result or []))
            return
        widget = self._widgets.get(req.panel)
        if widget is None:
            return
        if req.kind == 'events':
            if isinstance(widget, ChartPanel):
                widget.events = list(result or [])
                widget.set_data(keep=True)
            return
        if isinstance(widget, KpiTiles):
            refs = getattr(widget, 'refs', None)
            pick = [(pid, k) for pid, k in (result or []) if not refs or k.id in refs]
            if req.compare:
                widget.compare = pick
            else:
                widget.current = pick
            widget.set_data(getattr(widget, 'current', []), widget.compare if self.model.compare else None,
                            self._area_titles)
            return
        if isinstance(widget, ChartPanel):
            if req.compare:
                widget.compare = result
                widget.set_data(keep=True)
            else:
                widget.result = result
                widget.set_data(keep=True)
        else:
            widget.set_data(result)

    # ================================================================ audit area (PRIO 71)
    def _overview_tiles_room(self) -> int:
        """ px left for the KPI tiles: the panel minus the other overview widgets at their requested height
        (labels, events list with its 5 rows) """
        used = 0
        for child in self.body.winfo_children():
            if child is self._tiles:
                continue
            pad = child.pack_info().get('pady', 0) if child.winfo_manager() == 'pack' else 0
            parts = [int(float(p)) for p in str(pad).strip('()').replace(',', ' ').split()] or [0]
            used += child.winfo_reqheight() + (sum(parts) if len(parts) > 1 else 2 * parts[0])
        return self.body.winfo_height() - used - 8

    def _build_audit(self):
        """ filter bar, tiles, events per hour by severity, event list """
        tr = self._getTabStr
        m = self.model
        self._audit_data = None
        bar = ttk.Frame(self.body)
        bar.pack(fill=tk.X, padx=4, pady=(4, 2))
        ttk.Label(bar, text=tr('stat_audit_severity')).pack(side=tk.LEFT, padx=(2, 4))
        self._sev_vars = {}
        for sev in audit.AUDIT_SEVERITIES:
            var = tk.BooleanVar(bar, value=sev in m.ev_severities)
            ttk.Checkbutton(bar, text=tr(f'stat_audit_sev_{sev}'), variable=var,
                            command=self._audit_sev_toggled).pack(side=tk.LEFT, padx=2)
            self._sev_vars[sev] = var
        self._area_btn = ttk.Menubutton(bar, text=tr('stat_audit_areas'))
        self._area_menu = tk.Menu(self._area_btn, tearoff=False)
        self._area_btn.configure(menu=self._area_menu)
        self._area_btn.pack(side=tk.LEFT, padx=(12, 0))
        self._area_vars = {}
        ttk.Label(bar, text=tr('stat_audit_search')).pack(side=tk.LEFT, padx=(12, 4))
        self._search_var = tk.StringVar(bar, value=m.ev_text)
        ttk.Entry(bar, textvariable=self._search_var, width=24).pack(side=tk.LEFT)
        bar = ttk.Frame(self.body)                  # second row: kind, export, data coverage
        bar.pack(fill=tk.X, padx=4, pady=(0, 2))
        ttk.Label(bar, text=tr('stat_audit_kind')).pack(side=tk.LEFT, padx=(2, 4))
        self._kind_box = ttk.Combobox(bar, values=[tr('stat_audit_all_kinds')], width=18, state='readonly')
        self._kind_box.current(0)
        self._kind_box.pack(side=tk.LEFT)
        self._kind_box.bind('<<ComboboxSelected>>', self._audit_kind_chosen)
        self._kind_ids = ['']
        ttk.Button(bar, text=tr('stat_audit_export'), command=self._audit_export).pack(side=tk.LEFT, padx=(12, 0))
        # B9: the running export into a file (stat_audit_export) - was not switchable anywhere
        ttk.Button(bar, text=tr('stat_aexp_button'), command=self._audit_file_export).pack(side=tk.LEFT, padx=(6, 0))
        self._since_lbl = ttk.Label(bar, text='', anchor=tk.E)     # 'data only from …' (e.g. logs since start)
        self._since_lbl.pack(side=tk.RIGHT, padx=4)
        # removed in destroy_win: a trace holds the window in a Tcl cycle Python never collects (B-0369)
        self._drop_search_traces()          # R46: one per visit of the audit view piled up until the window closed
        self._traces.append((self._search_var, self._search_var.trace_add(
            'write', lambda *_a: self._call('set_event_filter', None, ..., self._search_var.get()))))
        self._audit_tiles = KpiTiles(self.body, tr)
        self._audit_tiles.pack(fill=tk.X, padx=4)
        metrics = {sev: {'id': sev, 'title_key': f'stat_audit_sev_{sev}', 'unit': 'count', 'kind': 'counter'}
                   for sev in audit.AUDIT_SEVERITIES}
        panel = {'type': 'stacked', 'refs': list(audit.AUDIT_SEVERITIES), 'title_key': 'stat_audit_chart',
                 'options': {'colors': dict(AUDIT_COLORS)}}
        self._audit_chart = ChartPanel(self.body, panel, metrics, tr, on_zoom=self._zoom)
        self._audit_chart.pack(fill=tk.X, padx=4, pady=2)
        self._widgets[0] = self._audit_chart        # disposed with the panels
        self._audit_chosen = []
        self._audit_list = AuditPanel(self.body, tr, on_open=self._audit_open)
        self._audit_list.pack(fill=tk.BOTH, expand=True, padx=4, pady=(0, 4))

    def _drop_search_traces(self):
        """ the search trace of an earlier audit view (its entry is gone with the view) """
        keep = []
        for var, trace_id in self._traces:
            if getattr(var, '_popt_audit_search', False):
                try:
                    var.trace_remove('write', trace_id)
                except tk.TclError:   # variable already gone
                    pass
            else:
                keep.append((var, trace_id))
        self._traces = keep
        self._search_var._popt_audit_search = True

    def _audit_sev_toggled(self):
        self._call('set_event_filter', [s for s, v in self._sev_vars.items() if v.get()])

    def _audit_area_toggled(self):
        ids = [pid for pid, var in self._area_vars.items() if var.get()]
        all_or_none = not ids or len(ids) == len(self._area_vars)
        self._call('set_event_filter', None, None if all_or_none else ids)

    def _fill_area_menu(self, events):
        """ one entry per area with events (and every chosen one), 'all' first """
        tr = self._getTabStr
        m = self.model
        ids = audit.areas(events)
        ids += sorted(a for a in (m.ev_areas or ()) if a not in ids)
        if ids == list(self._area_vars):
            for pid, var in self._area_vars.items():
                var.set(m.ev_areas is None or pid in m.ev_areas)
            return
        menu = self._area_menu
        menu.delete(0, tk.END)
        menu.add_command(label=tr('stat_audit_all_areas'),
                         command=lambda: self._call('set_event_filter', None, None))
        menu.add_separator()
        self._area_vars = {}
        for pid in ids:
            var = tk.BooleanVar(menu, value=m.ev_areas is None or pid in m.ev_areas)
            menu.add_checkbutton(label=self._area_titles.get(pid, pid), variable=var,
                                 command=self._audit_area_toggled)
            self._area_vars[pid] = var

    def _fill_kinds(self, events):
        """ kind filter: kinds of the chosen areas (a chosen kind stays even without events) """
        m = self.model
        ids = [''] + audit.kinds(events, m.ev_areas)
        if m.ev_kind and m.ev_kind not in ids:
            ids.append(m.ev_kind)
        if ids != self._kind_ids:
            self._kind_ids = ids
            self._kind_box.configure(values=[self._getTabStr('stat_audit_all_kinds')] + ids[1:])
        self._kind_box.current(ids.index(m.ev_kind))

    def _audit_kind_chosen(self, _event=None):
        idx = self._kind_box.current()
        if 0 <= idx < len(self._kind_ids):
            self._call('set_event_filter', None, ..., None, self._kind_ids[idx])

    def _call_actions(self) -> list:
        """ PRIO 67 stage 2: row menu on call columns - monitor filter 'only this call' and the station monitor
        (filter / show only, nothing sends, disconnects or deletes); none without the main window """
        root = self._root_win
        out = []
        if hasattr(root, 'set_mon_filter') and getattr(root, 'mon_filter', None) is not None:
            out.append(('rm_filter_call', self._filter_only_call))
        if getattr(root, 'toplevel_manager', None) is not None:
            out.append(('sm_menu', lambda call: open_station_monitor(root, call)))
            out.append((call_menu.KEYS['userdb'], lambda call: call_menu.show_userdb(root, call)))     # PRIO 149
        return out

    def _filter_only_call(self, call: str):
        call = call_from_shown(str(call or '').strip().rstrip('*')).upper()
        if call:
            self._root_win.set_mon_filter(only_call_config(self._root_win.mon_filter.to_config(), call))

    def _audit_open(self, pid, ev):
        """ double click / row menu: the window of the area (Security Center, routing, file transfer),
        else the area in this window """
        manager = getattr(self._root_win, 'toplevel_manager', None)
        jumps = {'security': ('open_security_win', ('bans' if ev.kind == 'ban' else 'events',)),
                 'routing': ('open_RoutingTab_win', ()),
                 'filetransfer': ('open_ft_manager', ())}
        name, args = jumps.get(pid, ('', ()))
        opener = getattr(manager, name, None) if name else None
        try:
            if callable(opener):
                opener(*args)
                return
        except Exception as ex:
            logger.warning(f'Statistics window: {name} failed: {ex!r}')
            return
        area = next((a for a in self.model.nav() if a['id'] == pid), None)
        if area and area['available'] and area['views']:
            self._call('select', pid)

    def _retention(self):
        """ retention of the port statistic (S2b, POPT_CFG 'stat_compaction') """
        from gui.plots.statistic.retention_dlg import RetentionDialog
        dlg = getattr(self, '_ret_dlg', None)
        if dlg is not None and dlg.winfo_exists():
            dlg.lift()
            return dlg
        self._ret_dlg = RetentionDialog(self, self._getTabStr)     # R67: the core's config (cfg.get / cfg.set)
        return self._ret_dlg

    def _audit_file_export(self):
        """ settings of the running audit export (B9); saving restarts the export through the hub """
        from cfg.constant import CFG_logging_path
        from core.statistics.audit_export_rules import FILE_NAME
        from gui.plots.statistic.audit_export_dlg import AuditExportDialog
        dlg = getattr(self, '_aexp_dlg', None)
        if dlg is not None and dlg.winfo_exists():
            dlg.lift()
            return dlg
        self._aexp_dlg = AuditExportDialog(self, self._getTabStr, self._hub,      # R67: the core's config
                                           path=os.path.join(CFG_logging_path, FILE_NAME))
        return self._aexp_dlg

    def _audit_export(self):
        """ the filtered list (all rows, not only the shown ones) as CSV; written in a thread of its own """
        tr = self._getTabStr
        table = audit.to_table(self._audit_chosen, tr, self._area_titles)
        path = filedialog.asksaveasfilename(parent=self, defaultextension='.csv', initialfile='popt_events.csv',
                                            filetypes=[('CSV', '*.csv')])
        if not path:
            return
        labels = {'__columns__': [tr(c) for c in audit.EXPORT_COLUMNS]}

        inbox = self._export_inbox

        def job():
            try:
                with open(path, 'w', newline='', encoding='utf-8') as file:
                    csv_export.write(file, table, labels=labels)
            except Exception as ex:   # noqa: BLE001 - report, the window stays usable
                logger.error(f'Statistics window: CSV export of the events failed: {ex!r}')
                inbox.put((False, getattr(ex, 'strerror', None) or type(ex).__name__))
                return
            inbox.put((True, os.path.basename(path)))
        threading.Thread(target=job, name='StatEventsCSV', daemon=True).start()

    def _show_audit(self):
        """ draw the audit area from the last hub result with the model's filters (Tk thread, no locks) """
        m = self.model
        if m is None or m.area != AUDIT or not hasattr(self, '_audit_list'):
            return
        data = getattr(self, '_audit_data', None)
        if data is None:
            return
        tr = self._getTabStr
        events = data.get('events') or []
        for sev, var in self._sev_vars.items():
            var.set(sev in m.ev_severities)
        self._fill_area_menu(events)
        self._fill_kinds(events)
        chosen = audit.filter_events(events, m.ev_severities, m.ev_areas, m.ev_text, tr, self._area_titles,
                                     m.ev_kind)
        self._audit_chosen = chosen
        titles = dict(self._area_titles)
        titles[''] = tr('stat_area_audit')
        self._audit_tiles.set_data(audit.tiles(events, data.get('notices'), m.ev_areas), None, titles)
        self._audit_chart.set_data(audit.per_bucket(chosen, m.start, m.end, m.ev_severities))
        self._audit_list.set_data(chosen, self._area_titles, total=len(events))
        since = data.get('since') or {}
        parts = [f"{self._area_titles.get(pid, pid)} {date_fmt.strftime(TIME_FMT, ts)}"
                 for pid, ts in sorted(since.items(), key=lambda kv: kv[1])]
        self._since_lbl.configure(text=tr('stat_audit_since').format(', '.join(parts)) if parts else '')

    # ================================================================ entity selection
    def _selected_entities(self) -> list:
        """ selected entity ids in the provider's order (all when nothing is chosen) """
        sel = self.model.entities()
        return [e.id for e in self._entity_list if sel is None or e.id in sel]

    def _show_entities(self, entities):
        self._entity_list = entities
        layout = (self.model.area, self.model.view_id)
        if (self.model.entities() is None and len(entities) > DEFAULT_ENTITIES
                and layout not in self._ent_defaulted):
            self._ent_defaulted.add(layout)
            self._call('set_entities', [e.id for e in entities[:DEFAULT_ENTITIES]])
        self._fill_entity_bar()
        labels = {e.id: e.label for e in entities}
        order = self._selected_entities() if self.model.entities() is not None else None
        for widget in self._widgets.values():
            if isinstance(widget, ChartPanel):
                widget.entity_labels = labels
                widget.entity_order = order
                if widget.result is not None:
                    widget.set_data(keep=True)
            elif isinstance(widget, TablePanel) and widget._on_row is not None:
                chosen = set(self._selected_entities())     # bold rows: in the charts (ids and labels)
                widget.set_chosen(chosen | {e.label for e in entities if e.id in chosen})

    def _fill_entity_bar(self):
        """ one short row whatever the number of entities (R48: about 20 links ran out of the window): the
        button opens the picker (list with search, it scrolls), the chosen labels follow as a short text """
        bar = self._ent_bar
        if bar is None:
            return
        for child in bar.winfo_children():
            child.destroy()
        s = self._getTabStr
        chosen = self._selected_entities()
        ttk.Label(bar, text=s('stat_win_entities')).pack(side=tk.LEFT, padx=(2, 6))
        self._ent_btn = ttk.Button(bar, text=s('stat_win_pick_btn').format(len(chosen), len(self._entity_list)),
                                   command=self._open_picker)
        self._ent_btn.pack(side=tk.LEFT)
        ttk.Button(bar, text=s('stat_win_all_entities'),
                   command=lambda: self._call('set_entities', None)).pack(side=tk.LEFT, padx=(6, 0))
        labels = {e.id: e.label for e in self._entity_list}
        self._ent_summary = ttk.Label(bar, text=summary([labels[eid] for eid in chosen]), anchor=tk.W)
        self._ent_summary.pack(side=tk.LEFT, padx=(8, 0), fill=tk.X, expand=True)
        if self._picker is not None and self._picker.winfo_exists():
            self._picker.set_entities([(e.id, e.label) for e in self._entity_list], set(chosen))

    def _open_picker(self):
        if self._picker is not None and self._picker.winfo_exists():
            self._picker.lift()
            return
        entities = [(e.id, e.label) for e in self._entity_list]
        self._picker = EntityPicker(self, entities, set(self._selected_entities()), self._getTabStr,
                                    self._apply_entities, top_n=DEFAULT_ENTITIES)
        self._picker.show_below(self._ent_btn)

    def _apply_entities(self, ids):
        """ picker or table click: all chosen means no filter (as the 'All' button) """
        if not ids or len(ids) == len(self._entity_list):
            self._call('set_entities', None)
        else:
            self._call('set_entities', ids)

    def _close_picker(self):
        if self._picker is not None:
            try:
                self._picker.close()
            except tk.TclError:     # already gone with the window
                pass
            self._picker = None

    def _entity_row_clicked(self, key):
        """ a row of the entity table: the entity into the charts or out of them """
        key = str(key)
        ent = next((e for e in self._entity_list if e.id == key), None) or next(
            (e for e in self._entity_list if e.label == key), None)
        if ent is None:
            return
        chosen = self._selected_entities()
        ids = [eid for eid in chosen if eid != ent.id] if ent.id in chosen else chosen + [ent.id]
        if ids:
            self._apply_entities(ids)

    # ================================================================ close
    def stats_ready(self, kind: str, provider: str = ''):
        """ event stats_ready (TkUiCollector routes it to every open window with this method): the hub asks its open
        requests again and renews the kept providers and descriptions (S3.4b point 3) """
        on_ready = getattr(self._hub, 'on_ready', None)
        if callable(on_ready):
            on_ready(kind, provider)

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
        self._gen += 1                      # late hub results are dropped
        self._pending = 0
        self._reload_t = 0.0
        close = getattr(self._hub, 'close', None)
        if callable(close):
            close()                         # S3.4b point 3: nothing kept, a late answer is dropped
        for var, trace_id in self._traces:
            try:
                var.trace_remove('write', trace_id)
            except tk.TclError:   # window or binding already gone on close
                pass
        self._traces = []
        self._close_picker()
        self._dispose_panels()
        super().destroy_win()
        # matplotlib canvases hold Tk images in reference cycles; collect them here in the Tk thread,
        # a later collection in another thread would delete Tk images from there
        gc.collect()
