"""
    PoPT - route audit window (PRIO 73 R1, planung/ROUTEN_AUDIT/PLAN.md §4).

    Period bar with port/search filter and CSV export, navigation (overview + one entry per route provider
    of the statistics hub), tiles, route table, chain of the chosen route and its connects. Built from the
    statistics window's parts (KpiTiles, SortableTree). Data only through hub.cached() in the hub thread;
    the callbacks put the results into a queue that the window empties in the Tk thread (after()).
    The window shows and compares, it changes nothing.
"""
import queue
import threading
import tkinter as tk
from datetime import datetime
from tkinter import filedialog, ttk

from cfg.logger_config import logger
from core.statistics import csv_export
from core.statistics.provider import ROUTE_COLUMNS
from core.statistics.types import Table
from gui.guiToplevelBase import PoPTToplevel
from gui.plots.statistic.panels import KpiTiles
from gui.plots.statistic.window import get_hub
from gui.route_audit.model import OVERVIEW, PERIODS, RouteAuditModel, export_rows, path_text
from gui.routing.common import SortableTree, palette

POLL_MS = 100
REFRESH_MS = 60000
TIME_FMT = '%d.%m.%Y %H:%M'
COL = {c: i for i, c in enumerate(ROUTE_COLUMNS)}
EXPORT_HEADS = ('ra_c_target', 'ra_c_path', 'ra_c_port', 'ra_c_last', 'ra_c_heard', 'ra_c_connects', 'ra_c_ok',
                'ra_c_quality')


def _time(ts) -> str:
    return datetime.fromtimestamp(ts).strftime(TIME_FMT) if ts else '–'


class RouteAuditWindow(PoPTToplevel):
    def __init__(self, root_win, hub=None, manager_attr: str = ''):
        self._hub = hub if hub is not None else get_hub(root_win)
        super().__init__(root_win, size=(1100, 720), manager_attr=manager_attr)
        self.title(self._getTabStr('ra_win_title'))
        self._gen = 0
        self._pending = 0
        self._inbox = queue.SimpleQueue()
        self._after_ids = []
        self._poll_id = None
        self._traces = []                   # (variable, trace id), removed in destroy_win
        self._kpis = {}                     # provider id -> [Kpi]
        self._rows = []                     # route table rows of the open area
        self.model = RouteAuditModel(self._hub) if self._hub is not None else None
        self._build()
        if self.model is None:
            self._status.configure(text=self._getTabStr('ra_not_available'))
            return
        self.model.subscribe(self._model_changed)
        self._fill_nav()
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
        ttk.Label(bar, text=s('ra_port')).pack(side=tk.LEFT, padx=(12, 2))
        self._port_var = tk.StringVar(bar)
        ttk.Entry(bar, textvariable=self._port_var, width=8).pack(side=tk.LEFT)
        ttk.Label(bar, text=s('stat_audit_search')).pack(side=tk.LEFT, padx=(8, 2))
        self._search_var = tk.StringVar(bar)
        ttk.Entry(bar, textvariable=self._search_var, width=14).pack(side=tk.LEFT)
        for var in (self._port_var, self._search_var):      # removed in destroy_win (B-0369)
            self._traces.append((var, var.trace_add('write', lambda *_a: self._filter_changed())))
        self._calls_var = tk.BooleanVar(bar, value=False)
        ttk.Button(bar, text=s('stat_audit_export'), command=self._export).pack(side=tk.RIGHT)
        ttk.Checkbutton(bar, text=s('ra_export_calls'), variable=self._calls_var).pack(side=tk.RIGHT, padx=4)

        pane = ttk.PanedWindow(root, orient=tk.HORIZONTAL)
        pane.pack(fill=tk.BOTH, expand=True, padx=4)
        nav_frame = ttk.Frame(pane)
        self._nav = ttk.Treeview(nav_frame, show='tree', selectmode='browse')
        self._nav.pack(fill=tk.BOTH, expand=True)
        self._nav.bind('<<TreeviewSelect>>', self._nav_selected)
        self._nav.tag_configure('off', foreground=palette(self).get('off') or 'grey')
        pane.add(nav_frame, weight=1)
        body = ttk.Frame(pane)
        pane.add(body, weight=6)

        self._tiles = KpiTiles(body, s)
        self._tiles.pack(fill=tk.X)
        cols = [('target', s('ra_c_target'), 110), ('path', s('ra_c_path'), 230), ('port', s('ra_c_port'), 90),
                ('last', s('ra_c_last'), 115), ('heard', s('ra_c_heard'), 115),
                ('connects', s('ra_c_connects'), 70, tk.E), ('ok', s('ra_c_ok'), 50, tk.E),
                ('quality', s('ra_c_quality') + ' %', 70, tk.E)]
        self._table = SortableTree(body, cols, height=12, translate=False)
        self._table.pack(fill=tk.BOTH, expand=True, pady=(4, 0))
        self._table.row_menu([('copy_rows', 'rm_copy_rows')])
        self._table.tree.bind('<<TreeviewSelect>>', self._route_selected, add='+')
        self._chain = ttk.Frame(body)
        self._chain.pack(fill=tk.X, pady=4)
        self._detail = SortableTree(body, [('time', s('stat_win_ev_time'), 130), ('text', s('stat_win_ev_text'), 400)],
                                    height=6, translate=False)
        self._detail.pack(fill=tk.BOTH, expand=False)
        self._status = ttk.Label(root, text='', anchor=tk.W)
        self._status.pack(fill=tk.X, padx=6, pady=(2, 4))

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
        self._nav.selection_set(OVERVIEW)

    # ================================================================ events of the controls
    def _call(self, fnc, *args):
        try:
            fnc(*args)
        except ValueError as ex:
            logger.warning(f'Route audit: {ex}')

    def _set_period(self, name):
        if self.model is not None:
            self._call(self.model.set_period, name)

    def _filter_changed(self):
        if self.model is not None:
            self.model.set_filter(self._port_var.get().strip(), self._search_var.get().strip())

    def _nav_selected(self, _event=None):
        sel = self._nav.selection()
        if not sel or self.model is None:
            return
        if sel[0] in self._reasons:
            self._status.configure(text=self._getTabStr('ra_not_available') + ' · ' +
                                   self._getTabStr(self._reasons[sel[0]] or 'stat_not_available'))
            return
        self.model.select(sel[0])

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
        if what in ('area', 'range'):
            self._clear_detail()
        self._reload()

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
        self._kpis = {}
        if m.area == OVERVIEW:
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
        while True:
            try:
                gen, req, result = self._inbox.get_nowait()
            except queue.Empty:
                break
            self._on_result(gen, req, result)
        self._poll_id = self.after(POLL_MS, self._poll)

    def _schedule_refresh(self):
        def tick():
            self._after_ids = [a for a in self._after_ids if a != after_id]
            try:
                self.model.refresh()
            except Exception as ex:
                logger.warning(f'Route audit: refresh failed: {ex!r}')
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
        self._status.configure(text=s('stat_win_loading') if self._pending else
                               s('ra_status').format(len(self._rows)))

    # ================================================================ drawing
    def _show(self, req, result):
        if req.kind == 'kpis':
            self._kpis[req.provider_id] = list(result or [])        # [(provider id, Kpi)]
            tiles = [pair for pairs in self._kpis.values() for pair in pairs]
            self._tiles.set_data(tiles, None, self._area_titles)
        elif req.kind == 'routes':
            self._show_routes(result)
        elif req.kind == 'route_detail':
            self._show_detail(result)

    def _show_routes(self, table):
        s = self._getTabStr
        self._rows = list(getattr(table, 'rows', None) or [])
        direct = s('ra_direct')
        rows = []
        for idx, row in enumerate(self._rows):
            quality = row[COL['quality']]
            tag = ()
            if row[COL['connects']] and quality is not None:
                tag = ('down',) if quality < 30 else (('wait',) if quality < 70 else ())
            rows.append((idx, [row[COL['target']], path_text(row[COL['path']], direct), row[COL['port']],
                               _time(row[COL['last']]), _time(row[COL['heard']]),
                               '–' if row[COL['connects']] is None else row[COL['connects']],
                               '–' if row[COL['ok']] is None else row[COL['ok']],
                               '–' if quality is None else f'{quality:.0f}'], tag))
        self._table.set_rows(rows)

    def _clear_detail(self):
        for child in self._chain.winfo_children():
            child.destroy()
        self._detail.set_rows([])

    def _show_detail(self, detail):
        self._clear_detail()
        if not detail:
            return
        s = self._getTabStr
        chain = list(detail.get('chain') or [])
        for idx, hop in enumerate(chain):
            if idx:
                ttk.Label(self._chain, text=' ─ ').pack(side=tk.LEFT)
            text = s('ra_me') if hop == '*' else hop
            ttk.Label(self._chain, text=text, relief=tk.RIDGE, padding=(6, 2)).pack(side=tk.LEFT)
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
        data = Table('routes', export_rows(self._rows, self._calls_var.get(), s('ra_direct')))
        for row in data.rows:
            row[3] = datetime.fromtimestamp(row[3]).strftime('%Y-%m-%d %H:%M:%S') if row[3] else ''
            row[4] = datetime.fromtimestamp(row[4]).strftime('%Y-%m-%d %H:%M:%S') if row[4] else ''
        path = filedialog.asksaveasfilename(parent=self, defaultextension='.csv', initialfile='popt_routes.csv',
                                            filetypes=[('CSV', '*.csv')])
        if not path:
            return
        labels = {'__columns__': [s(c) for c in EXPORT_HEADS]}

        def job():
            try:
                with open(path, 'w', newline='', encoding='utf-8') as file:
                    csv_export.write(file, data, labels=labels)
            except Exception as ex:   # noqa: BLE001 - report, the window stays usable
                logger.error(f'Route audit: CSV export failed: {ex!r}')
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
        for var, trace_id in self._traces:
            try:
                var.trace_remove('write', trace_id)
            except tk.TclError:   # window or binding already gone on close
                pass
        self._traces = []
        super().destroy_win()
