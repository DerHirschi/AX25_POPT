"""Tab 'Statistics' (Diagnostics, Phase 7; BERICHT_PHASE7.md 13): the hour records and events
of data/routing as diagrams, to find errors and changes that recur at certain hours.

Views: time line of one metric, hour-of-day profile (mean per hour 0-23, recurring hours
marked) and a day x hour heat map; below the events with a filter, the nodes that flapped most and the
availability of each link over the range (NETROM-84 K). The files are read in
the AdminRunner thread (never in the Tk thread) and only on request (first visit, 'Load')."""
import time
import tkinter as tk
from tkinter import ttk

from matplotlib.figure import Figure

from cfg.popt_config import POPT_CFG
import core.routing.history_stats as hs
from fnc.str_fnc import get_strTab
from gui import FigureCanvasTkAgg
from gui.plots.compact_toolbar import CompactToolbar
from gui.routing.common import SortableTree, palette, theme_background, is_dark, fmt_bytes
from gui.gui_classes.guiCL_wrap import follow_wrap
import fnc.date_fmt as date_fmt  # PRIO 184 (rest d): the date format of the GUI

RANGES = (1, 7, 30, 90)
VIEWS = ('timeline', 'profile', 'heatmap')
EVENT_COLUMNS = [('time', 'rt_col_time', 130, tk.CENTER), ('kind', 'rt_col_kind', 70, tk.CENTER),
                 ('link', 'rt_col_link', 90), ('text', 'rt_col_content', 600)]
# NETROM-84 K: history_stats.top_flapping / link_availability over the chosen range
FLAP_COLUMNS = [('node', 'rt_col_dest', 130), ('flaps', 'rt_col_flaps', 70, tk.CENTER),
                ('hours', 'rt_col_flap_hours', 120, tk.CENTER), ('link', 'rt_col_last_link', 110)]
AVAIL_COLUMNS = [('link', 'rt_col_link', 100), ('pct', 'rt_metric_link_up_pct', 130, tk.CENTER),
                 ('up', 'rt_col_up_min', 110, tk.CENTER), ('seen', 'rt_col_seen_min', 120, tk.CENTER),
                 ('rtt_mean', 'rt_metric_rtt_mean', 120, tk.CENTER), ('rtt_max', 'rt_metric_rtt_max', 110, tk.CENTER),
                 ('rtt_num', 'rt_col_rtt_num', 110, tk.CENTER)]
BYTE_METRICS = ('overhead_bytes', 'payload_bytes')
# R2 metrics: history_stats gives rtt_* in ms and link_up_pct in % already - only the unit is added
UNIT_METRICS = {'rtt_mean': 'ms', 'rtt_max': 'ms', 'link_up_pct': '%'}


class StatsTab(ttk.Frame):
    parts = ('status',)

    def __init__(self, master, window):
        super().__init__(master)
        self._getTabStr = lambda str_k: get_strTab(str_k, POPT_CFG.get_guiCFG_language())
        s = self._getTabStr
        self._win = window
        self._data = None
        self._hours = []
        self._loading = False
        self._loaded_once = False
        bar = ttk.Frame(self)
        bar.pack(fill=tk.X, padx=4, pady=4)
        ttk.Label(bar, text=s('rt_lbl_range')).pack(side=tk.LEFT)
        self._range_names = [s('rt_range_days').format(days=d) for d in RANGES]
        self._range = ttk.Combobox(bar, values=self._range_names, width=9, state='readonly')
        self._range.current(1)
        # R79 (measured by DEV-GUI-2): 4 px gaps, not 8 - the bar was 12 px too wide (UK, 10 % fonts, classic, vps)
        self._range.pack(side=tk.LEFT, padx=(2, 4))
        self._range.bind('<<ComboboxSelected>>', lambda _e: self.load())
        ttk.Label(bar, text=s('rt_lbl_metric')).pack(side=tk.LEFT)
        self._metric_names = [s(f'rt_metric_{m}') for m in hs.ALL_METRICS]
        self._metric = ttk.Combobox(bar, values=self._metric_names, width=24, state='readonly')
        self._metric.current(hs.ALL_METRICS.index('route_changes'))
        self._metric.pack(side=tk.LEFT, padx=(2, 4))
        self._metric.bind('<<ComboboxSelected>>', lambda _e: self._metric_changed())
        ttk.Label(bar, text=s('rt_col_link')).pack(side=tk.LEFT)
        self._link = ttk.Combobox(bar, values=[s('rt_all')], width=10, state='readonly')
        self._link.current(0)
        self._link.pack(side=tk.LEFT, padx=(2, 4))
        self._link.bind('<<ComboboxSelected>>', lambda _e: self._draw())
        self._view = tk.StringVar(self, value='timeline')
        for view in VIEWS:
            ttk.Radiobutton(bar, text=s(f'rt_view_{view}'), value=view, variable=self._view,
                            command=self._draw).pack(side=tk.LEFT, padx=2)
        ttk.Button(bar, text=s('rt_btn_load'), command=self.load).pack(side=tk.RIGHT)
        self._info = ttk.Label(self, text=s('rt_stats_hint'), justify=tk.LEFT)
        self._info.pack(fill=tk.X, padx=6)
        # wrap at the tab width: long hints (FR, wider fonts) must not widen the window (GUI-2>NETROM-6)
        follow_wrap(self._info, (self._info,), lambda w: max(200, w - 4), add=None)
        pane = ttk.PanedWindow(self, orient=tk.VERTICAL)
        pane.pack(fill=tk.BOTH, expand=True, padx=4, pady=4)
        chart = ttk.Frame(pane)
        self._fig = Figure(figsize=(8, 3), dpi=90)
        self._ax = self._fig.add_subplot(111)
        self._canvas = FigureCanvasTkAgg(self._fig, master=chart)
        self._canvas.get_tk_widget().pack(fill=tk.BOTH, expand=True)
        self._toolbar = CompactToolbar(self._canvas, chart, buttons=('home', 'back', 'pan', 'zoom', 'save'),
                                       save_name='routing')     # PRIO 24: small ttk toolbar
        # packed before the expanding canvas: a small window shrinks the plot, not the toolbar (NETROM>STATISTIK-10)
        self._toolbar.pack(side=tk.BOTTOM, anchor=tk.E, before=self._canvas.get_tk_widget())
        self._colorbar = None
        lower = ttk.Notebook(pane)
        events = ttk.Frame(lower)
        filt = ttk.Frame(events)
        filt.pack(fill=tk.X)
        ttk.Label(filt, text=self._getTabStr('rt_lbl_filter')).pack(side=tk.LEFT)
        self._filter = tk.StringVar(self)
        entry = ttk.Entry(filt, textvariable=self._filter, width=24)
        entry.pack(side=tk.LEFT, padx=4)
        entry.bind('<KeyRelease>', lambda _e: self._fill_events())
        self._events_info = ttk.Label(filt, text='')
        self._events_info.pack(side=tk.LEFT, padx=8)
        self.events = SortableTree(events, EVENT_COLUMNS, height=5)
        self.events.pack(fill=tk.BOTH, expand=True)
        self.events.row_menu(self.events.call_entries(window, 'link'))
        lower.add(events, text=s('rt_sub_events'))
        flaps = ttk.Frame(lower)
        self._flaps_info = ttk.Label(flaps, text='')
        self._flaps_info.pack(fill=tk.X)
        self.flaps = SortableTree(flaps, FLAP_COLUMNS, height=5)
        self.flaps.pack(fill=tk.BOTH, expand=True)
        self.flaps.row_menu(self.flaps.call_entries(window, 'node'))
        lower.add(flaps, text=s('rt_sub_flaps'))
        avail = ttk.Frame(lower)
        self.avail = SortableTree(avail, AVAIL_COLUMNS, height=5)
        self.avail.pack(fill=tk.BOTH, expand=True)
        self.avail.row_menu(self.avail.call_entries(window, 'link'))
        lower.add(avail, text=s('rt_sub_avail'))
        pane.add(chart, weight=3)
        pane.add(lower, weight=1)
        self._apply_theme()

    # ------------------------------------------------------------------ data
    def update_snapshot(self, snap):
        if not self._loaded_once:
            self._loaded_once = True
            self.load()

    def load(self):
        if not self._win.has_routing() or self._loading:
            return
        days = RANGES[max(0, self._range.current())]
        self._loading = True
        self._info.configure(text=self._getTabStr('rt_stats_loading'))

        def done(result, error):
            self._loading = False
            if error is not None or result is None:
                self._info.configure(text=f"{self._getTabStr('rt_action_failed')}: {error}")
                return
            self._data = result
            self._hours = hs.merge_hours(result['hours'])
            links = [self._getTabStr('rt_all')] + hs.links_in(self._hours)
            current = self._link.get()
            self._link.configure(values=links)
            self._link.set(current if current in links else links[0])
            self._draw()
            self._fill_events()
            self._fill_flaps()
            self._fill_avail()
        self._win.history(days, done)

    def _metric_changed(self):
        if self._selected_metric() not in hs.ALL_LINK_METRICS:
            self._link.current(0)
        self._draw()

    def _selected_metric(self) -> str:
        return hs.ALL_METRICS[max(0, self._metric.current())]

    def _selected_link(self) -> str:
        return '' if self._link.current() <= 0 else self._link.get()

    # ------------------------------------------------------------------ chart
    def _apply_theme(self):
        dark = is_dark(self)
        self._fg = '#d0d0d0' if dark else '#303030'
        self._grid = '#555555' if dark else '#cccccc'
        bg = str(theme_background(self) or '')
        try:
            # Tk colour (name or object) -> '#rrggbb' for matplotlib
            red, green, blue = (v // 256 for v in self.winfo_rgb(bg))
            self._bg = f'#{red:02x}{green:02x}{blue:02x}'
        except tk.TclError:
            self._bg = '#333333' if dark else '#ffffff'
        self._fig.set_facecolor(self._bg)
        self._colors = palette(self)

    def _style_axes(self, ax):
        ax.set_facecolor(self._bg)
        ax.tick_params(colors=self._fg, labelsize=8)
        for spine in ax.spines.values():
            spine.set_color(self._grid)
        ax.title.set_color(self._fg)
        ax.yaxis.label.set_color(self._fg)
        ax.xaxis.label.set_color(self._fg)

    def _draw(self):
        s = self._getTabStr
        metric = self._selected_metric()
        link = self._selected_link() if metric in hs.ALL_LINK_METRICS else ''
        if self._colorbar is not None:
            self._colorbar.remove()
            self._colorbar = None
        self._fig.clear()
        ax = self._ax = self._fig.add_subplot(111)
        self._style_axes(ax)
        hours = self._hours
        title = s(f'rt_metric_{metric}') + (f' – {link}' if link else '')
        if not hours:
            ax.text(0.5, 0.5, s('rt_stats_no_data'), color=self._fg, ha='center', va='center',
                    transform=ax.transAxes)
            ax.set_xticks([])
            ax.set_yticks([])
            self._canvas.draw_idle()
            return
        view = self._view.get()
        if view == 'timeline':
            points = hs.series(hours, metric, link)
            xs = [time.localtime(t) for t, _v in points]
            labels = [date_fmt.strftime('%d.%m. %H', lt) for lt in xs]
            ys = [v for _t, v in points]
            ax.bar(range(len(ys)), ys, width=0.85, color=self._colors['static'])
            step = max(1, len(labels) // 12)
            ax.set_xticks(range(0, len(labels), step))
            ax.set_xticklabels(labels[::step], rotation=0)
            ax.set_xlim(-0.5, max(0.5, len(ys) - 0.5))
        elif view == 'profile':
            profile = hs.hour_profile(hours, metric, link)
            recurring = set(hs.recurring_hours(hours, metric, link))
            ys = [p['mean'] or 0 for p in profile]
            colors = [self._colors['down'] if p['hour'] in recurring else self._colors['static'] for p in profile]
            ax.bar(range(24), ys, color=colors)
            ax.set_xticks(range(0, 24, 2))
            ax.set_xlabel(s('rt_stats_hour_of_day'))
            ax.set_ylabel(s('rt_stats_mean_per_hour'))
        else:
            days, matrix = hs.heatmap(hours, metric, link)
            # no numpy needed: imshow masks NaN in a plain list (PRIO 26 U5)
            data = [[float('nan') if v is None else float(v) for v in row] for row in matrix]
            image = ax.imshow(data, aspect='auto', cmap='magma' if is_dark(self) else 'YlOrRd',
                              interpolation='nearest')
            ax.set_xticks(range(0, 24, 2))
            step = max(1, len(days) // 10)
            ax.set_yticks(range(0, len(days), step))
            ax.set_yticklabels([d[5:] for d in days[::step]])
            ax.set_xlabel(s('rt_stats_hour_of_day'))
            self._colorbar = self._fig.colorbar(image, ax=ax)
            self._colorbar.ax.tick_params(colors=self._fg, labelsize=8)
        if metric in BYTE_METRICS and view != 'heatmap':
            ax.yaxis.set_major_formatter(lambda v, _pos: fmt_bytes(int(v)))
        elif metric in UNIT_METRICS and view != 'heatmap':
            unit = UNIT_METRICS[metric]
            ax.yaxis.set_major_formatter(lambda v, _pos: f'{v:g} {unit}')
        ax.set_title(title, fontsize=10)
        if view != 'heatmap':
            ax.grid(axis='y', color=self._grid, linewidth=0.5, alpha=0.6)
            ax.set_axisbelow(True)
        self._fig.tight_layout()
        self._canvas.draw_idle()
        self._update_info(metric, link)

    def _update_info(self, metric: str, link: str):
        s = self._getTabStr
        data = self._data or {}
        hours = self._hours
        recurring = hs.recurring_hours(hours, metric, link)
        text = s('rt_stats_info').format(
            hours=len(hours), since=date_fmt.strftime('%d.%m.%Y %H:%M', time.localtime(data.get('since', 0))),
            events=len(data.get('events', [])))
        if recurring:
            text += '   ' + s('rt_stats_recurring').format(hours=', '.join(f'{h:02d}' for h in recurring))
        self._info.configure(text=text)

    # ------------------------------------------------------------------ events
    def _fill_flaps(self):
        """Nodes that flapped most in the range (history_stats.top_flapping); the rest below the list."""
        rows = hs.top_flapping(self._hours)
        self.flaps.set_rows([(r['node'], (r['node'], r['flaps'], r['hours'], r['link'] or '–'), ()) for r in rows])
        rest = hs.rest_flaps(self._hours)
        self._flaps_info.configure(text=self._getTabStr('rt_flaps_rest').format(num=rest) if rest else '')

    def _fill_avail(self):
        """Up time and L3RTT of each link in the range (history_stats.link_availability)."""
        def num(value, fmt='{:.0f}'):
            return '–' if value is None else fmt.format(value)
        self.avail.set_rows([(r['link'], (r['link'], num(r['pct'], '{:.1f}'), r['up_min'], r['seen_min'],
                                          num(r['rtt_mean']), num(r['rtt_max']), r['rtt_num']), ())
                             for r in hs.link_availability(self._hours)])

    def _fill_events(self):
        events = (self._data or {}).get('events', [])
        needle = self._filter.get().strip().upper()
        rows = []
        for index, ev in enumerate(events):
            line = f"{ev.get('k', '')} {ev.get('l', '')} {ev.get('x', '')}".upper()
            if needle and needle not in line:
                continue
            rows.append((str(index), (date_fmt.strftime('%d.%m. %H:%M:%S', time.localtime(ev.get('t', 0))),
                                      ev.get('k', ''), ev.get('l', ''), ev.get('x', '')), ()))
        rows = rows[-2000:]
        self.events.set_rows(rows)
        self._events_info.configure(text=self._getTabStr('rt_stats_events').format(num=len(rows)))
