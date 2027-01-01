"""
    PoPT - statistics window: panels (DEV-Statistik S4c).

    ChartPanel   matplotlib Figure (no pyplot) for timeseries, stacked, bar, heatmap/profile, pie;
                 comparison period dashed; drag on a time chart zooms (model.zoom); compact toolbar
                 (gui/plots/compact_toolbar.py: back, pan, zoom, save; zoom kept over refreshes)
    TablePanel   sortable table (gui/routing/common.SortableTree) with row menu (copy rows)
    KpiTiles     dashboard tiles: value, unit, change against the comparison period
    EventsPanel  events of all providers
    AuditPanel   audit area list (PRIO 71): time, severity, area, event, entity; at most LIST_MAX rows
    Theme like gui/routing/tab_stats._apply_theme (DEV-GUI): background, text, grid and series colours.
"""
import math
import tkinter as tk
import tkinter.font as tkfont
import warnings
from datetime import datetime
from tkinter import ttk

from matplotlib import rcParams
from matplotlib.figure import Figure, SubplotParams
from matplotlib.ticker import MaxNLocator
from matplotlib.widgets import SpanSelector

from cfg.logger_config import logger
from core.statistics.audit import LIST_MAX, event_text, severity
from core.statistics.types import ROW_KEYS, TOTAL_KEY_SEP
from gui import FigureCanvasTkAgg
from gui.plots.compact_toolbar import CompactToolbar
from gui.plots.statistic import fmt
from gui.gui_classes.guiCL_tooltip import Tooltip
from gui.routing.common import SortableTree, is_dark, palette, theme_background
import fnc.date_fmt as date_fmt  # PRIO 184 (rest d): the date format of the GUI

TIME_SERIES = ('timeseries', 'stacked', 'bar')
PIE_TOP = 6
CALL_COLUMNS = ('call', 'target')       # table columns holding a station call (PRIO 67 stage 2 row menu)
SEVERITY_TAG = {'warn': ('wait',), 'alarm': ('down',)}     # palette tags of SortableTree
BAND_MAX_LINES = 2          # by_entity: min..max band only while at most this many lines are shown
MARKS_WITH_LINES = 12       # more event marks in one chart: triangles only
METRIC_STYLES = ('-', ':', '-.')   # by_entity with several metrics: colour = entity, line style = metric
LEGEND_NCOL = 4             # legend columns of a time chart at most (fewer when wider than the axes)
# GUI-2-150 (user 29.12., availability chart): a legend inside the plot covered the lines at 100 % - the normal case
# of an availability. Time and bar charts put it in the head now, between the title and the plot ('above').
LEGEND_ABOVE = 'above'
LEGEND_GAP_PX = 3           # between the plot's upper edge and the legend, and between legend and title
LEGEND_MAX_SHARE = 0.45     # a legend higher than this share of the figure goes back into the plot ('best')
SERIES_COLORS = ('static', 'up', 'wait', 'down', 'own', 'hidden', 'probation', 'off')


def raw_cell(value, unit):
    """ table cell: plain numbers (the table sorts by the first number), units in the header """
    if value is None:
        return '–'
    if unit == 'text' or isinstance(value, str):      # text, or '' / a label in a total row
        return str(value)
    try:
        if unit in ('count', 'bytes'):
            return str(int(value))
        if unit in ('percent', 'ms', 's', 'humidity'):
            return f'{float(value):.1f}'
        return fmt.fmt_value(value, unit)
    except (TypeError, ValueError, OverflowError):
        return str(value)


class _Themed:
    def _theme(self):
        dark = is_dark(self)
        self.fg = '#d0d0d0' if dark else '#303030'
        self.grid_color = '#555555' if dark else '#cccccc'
        bg = str(theme_background(self) or '')
        try:
            red, green, blue = (v // 256 for v in self.winfo_rgb(bg))
            self.bg = f'#{red:02x}{green:02x}{blue:02x}'
        except tk.TclError:
            self.bg = '#333333' if dark else '#ffffff'
        pal = palette(self)
        self.palette = dict(pal)
        self.colors = [pal[k] for k in SERIES_COLORS if k in pal]


class ChartPanel(ttk.Frame, _Themed):
    def __init__(self, master, panel: dict, metrics: dict, tr, on_zoom=None, unit_cfg=None, tables=None):
        """ panel: PanelDef dict; metrics: {metric id: MetricDef dict}; tr(key) -> text;
        on_zoom(start, end) for drag-zoom on time charts """
        super().__init__(master)
        self.panel = panel
        self._metrics = metrics
        self._tables = tables or {}          # pie: refs[0] is a table id
        self._tr = tr
        self._on_zoom = on_zoom
        self._unit_cfg = unit_cfg
        self._buckets = []
        self._selector = None
        self._theme()
        self.fig = Figure(figsize=(5, 2.6), dpi=90)
        self.fig.set_facecolor(self.bg)
        self.canvas = FigureCanvasTkAgg(self.fig, master=self)
        # tk.Canvas: no light focus frame, theme colour behind the figure (awdark)
        self.canvas.get_tk_widget().configure(highlightthickness=0, borderwidth=0, background=self.bg)
        # zoom/pan/back/save; while the toolbar zooms or pans, dragging does not choose the period
        self.toolbar = CompactToolbar(self.canvas, self, on_mode=self._toolbar_mode, save_name=self._save_name(),
                                      tr=tr)
        self.toolbar.pack(side=tk.TOP, anchor=tk.E)
        self._view_key = None               # chart layout of the last draw: zoom is kept while it is the same
        self._tick_labels = None            # time chart: (axes, x positions, labels) for _place_ticks
        self._legends = {}                  # axes -> (loc, ncol, most) of its legend (_fit_legend)
        self._top0 = None                   # GUI-2-150: the plot's top fraction after the layout (_room_above)
        self._title_pad0 = 6.0              # the title's pad without a head legend (points)
        self.canvas.mpl_connect('resize_event', self._resized)
        self.canvas.get_tk_widget().pack(fill=tk.BOTH, expand=True)
        self.result = None
        self.compare = None
        self.events = None                  # [(provider id, Event)] for options['events'] marks
        self.entity_labels = {}             # entity id -> label (window, from the entity list)
        self.entity_order = None            # selected entity ids (None: all, provider order)
        self._drawn = None                  # _draw_state() of the last draw (TW-P147-8)
        self._live = None                   # stacked/pie: the artists a new result may update in place (R77)

    def _opt(self, name, default=None):
        return (self.panel.get('options') or {}).get(name, default)

    def _kinds(self) -> dict:
        return {mid: m.get('kind', 'counter') for mid, m in self._metrics.items()}

    def _single_entity(self, result):
        """ options single_entity: the first selected entity (or the first one with data) """
        if not self._opt('single_entity'):
            return None
        if self.entity_order:
            return self.entity_order[0]
        for ser in (result.series if result else []):
            if ser.entity_id is not None:
                return ser.entity_id
        return None

    def _save_name(self) -> str:
        refs = self.panel.get('refs') or []
        return 'popt_stat_' + '_'.join([str(self.panel.get('type') or 'chart')] + [str(r) for r in refs[:2]])

    def _toolbar_mode(self, name: str):
        """ toolbar zoom/pan on: the period selection by dragging is off """
        if self._selector is not None:
            self._selector.set_active(not name)

    def _layout_key(self) -> tuple:
        buckets = self._buckets
        step = buckets[1] - buckets[0] if len(buckets) > 1 else None
        return self.panel.get('type'), len(buckets), step, self.result is None

    def dispose(self):
        """ free the figure and its Tk image (window close, Tk thread) """
        self._selector = None
        self._drawn = None
        self._live = None
        self.fig.clear()
        self.canvas.get_tk_widget().destroy()

    def title(self) -> str:
        if self.panel.get('title_key'):
            return self._tr(self.panel['title_key'])
        refs = self.panel.get('refs') or []
        if self.panel.get('type') in ('pie', 'histogram') and refs and refs[0] in self._tables:
            return self._tr(self._tables[refs[0]].get('title_key', refs[0]))
        names = [self._tr(self._metrics.get(r, {}).get('title_key', r)) for r in refs]
        return ', '.join(names[:3]) + (' …' if len(names) > 3 else '')

    def _style(self, ax):
        ax.set_facecolor(self.bg)
        ax.tick_params(colors=self.fg, labelsize=7)
        for spine in ax.spines.values():
            spine.set_color(self.grid_color)
        ax.title.set_color(self.fg)
        ax.title.set_fontsize(9)
        ax.grid(True, color=self.grid_color, linewidth=0.5, alpha=0.6)

    def _unit(self):
        refs = self.panel.get('refs') or []
        return self._metrics.get(refs[0], {}).get('unit', 'count') if refs else 'count'

    def set_data(self, result=None, compare=None, keep=False):
        if not keep:
            self.result = result
            self.compare = compare
        elif self._drawn is not None and self._same_draw(self._drawn, self._draw_state()):
            return                          # TW-P147-8: nothing the chart shows changed - no rebuild
        if keep and self._in_place():      # the window's refresh; set_data(result) always builds anew
            return
        self.draw()

    # ---------------------------------------------------------------- in place (R77, TW-P147-8)
    def _in_place(self) -> bool:
        """ only the result changed and the chart keeps its shape (stacked: same series shown and as many buckets;
            pie: the same wedges in the same order): the artists get the new values, no fig.clear() and no
            tight_layout (a real refresh of a stacked/pie chart cost 650-900 ms). False: draw() builds it anew """
        live, old = self._live, self._drawn
        if live is None or old is None or self.compare is not None or self.result is None:
            return False
        if old[2:] != self._draw_state()[2:] or self.toolbar.has_user_view():
            return False
        try:
            done = self._stacked_in_place(live) if live[0] == 'stacked' else self._pie_in_place(live)
        except Exception as ex:             # noqa: BLE001 - odd data: the full draw decides
            logger.debug(f'statistics window: in place update not done: {ex!r}')
            done = False
        if not done:
            return False
        self.canvas.draw_idle()
        self._drawn = self._draw_state()
        return True

    def _stack_rows(self, result):
        """ (buckets, keep, ys) of a stacked chart: keep = the series with any value (by refs) """
        refs = list(self.panel.get('refs') or [])
        unit = self._unit()
        data = fmt.combine_by_metric(result, refs, self._kinds())
        ys = [[fmt.to_display(v, unit, self._unit_cfg) or 0.0 for v in data[r]] for r in refs]
        return list(result.buckets), [i for i, row in enumerate(ys) if any(row)], ys

    def _stacked_in_place(self, live) -> bool:
        _kind, ax, keep, n, polys = live
        buckets, keep2, ys = self._stack_rows(self.result)
        if keep2 != keep or len(buckets) != n or not keep:
            return False
        if buckets != self._buckets and self._opt('events'):
            return False                    # the marks sit on bucket places: built anew
        totals = [sum(ys[i][j] for i in keep) for j in range(n)]
        top = max(totals) if totals else 0.0
        if len(f'{int(ax.get_ylim()[1])}') != len(f'{int(top * 1.05)}'):
            return False                    # wider or narrower y labels: tight_layout again
        xs = list(range(n))
        low = [0.0] * n
        for poly, i in zip(polys, keep):
            high = [a + b for a, b in zip(low, ys[i])]
            poly.set_verts([list(zip(xs, low)) + list(zip(reversed(xs), reversed(high)))])
            low = high
        ax.set_ylim(0, top * 1.05 if top > 0 else 1)
        if buckets != self._buckets:
            self._buckets = buckets
            self._tick_labels = (ax, xs, fmt.bucket_labels(buckets, self.result.resolution))
            self._place_ticks()
        self.toolbar.reset(None)
        return True

    def _pie_in_place(self, live) -> bool:
        _kind, labels, wedges, texts, autotexts = live
        got = self._pie_rows(self.result)
        if got is None or got[1] != labels:
            return False
        values = got[0]
        total = sum(values)
        if total <= 0:
            return False
        theta = 90.0
        for value, wedge, text, auto in zip(values, wedges, texts, autotexts):
            frac = value / total
            wedge.set_theta1(theta)
            wedge.set_theta2(theta + 360.0 * frac)
            mid = math.radians(theta + 180.0 * frac)
            theta += 360.0 * frac
            x, y = math.cos(mid), math.sin(mid)
            text.set_position((1.1 * x, 1.1 * y))
            text.set_horizontalalignment('left' if x > 0 else 'right' if x < 0 else 'center')
            auto.set_position((0.6 * x, 0.6 * y))
            auto.set_text('%1.0f%%' % (100.0 * frac))
        return True

    def _draw_state(self) -> tuple:
        """ everything a draw() depends on besides the panel definition: the results, events, entity labels and order, figure size, theme and title """
        size = tuple(round(v, 3) for v in self.fig.get_size_inches())
        order = tuple(self.entity_order) if self.entity_order is not None else None
        return (self.result, self.compare, tuple(self.events or ()), tuple(self.entity_labels.items()), order,
                size, self.bg, self.fg, tuple(self.colors), self.title())

    @staticmethod
    def _same_draw(old: tuple, new: tuple) -> bool:
        """ by value: the facade hands in a new object with every answer (DEV-GUI review); the same object is
        the same at once. A NaN never equals itself: that result just draws again """
        def same(a, b):
            return a is b or a == b
        return same(old[0], new[0]) and same(old[1], new[1]) and old[2:] == new[2:]

    def _empty(self, ax, text):
        ax.text(0.5, 0.5, text, color=self.fg, ha='center', va='center', transform=ax.transAxes)
        ax.set_xticks([])
        ax.set_yticks([])

    def draw(self):
        views = self.toolbar.keep_view()            # the user's zoom survives a refresh of the same period
        self._tick_labels = None
        self.fig.clear()
        self._legends = {}
        self._top0 = None
        self._title_pad0 = float(rcParams['axes.titlepad'])
        self._reset_margins()
        ax = self.fig.add_subplot(111)
        self._style(ax)
        ax.set_title(self.title())
        ptype = self.panel.get('type')
        result = self.result
        self._selector = None
        self._live = None
        try:
            self._draw_type(ax, result, ptype)
        except Exception as ex:             # odd data must never break the window (user crash 20.12.)
            logger.warning(f'statistics window: panel {ptype} {self.panel.get("refs")} not drawn: {ex!r}')
            self._tick_labels = None
            self._selector = None
            self._live = None
            self.fig.clear()
            ax = self.fig.add_subplot(111)
            self._style(ax)
            ax.set_title(self.title())
            self._empty(ax, self._tr('stat_win_no_data'))
        try:
            with warnings.catch_warnings():
                warnings.simplefilter('ignore', UserWarning)    # drawn before the panel has its size
                self.fig.tight_layout()
        except (ValueError, RuntimeError):
            self._reset_margins()                   # too small: the default layout, not the last one
        self._top0 = self.fig.subplotpars.top       # GUI-2-150: the head legend's room is taken from here
        self._fit_legend()
        if self._tick_labels:
            self._place_ticks()                     # the labels for the width after the layout
        key, self._view_key = self._view_key, self._layout_key()
        self.toolbar.reset(views if key == self._view_key else None)
        self._toolbar_mode(self.toolbar.mode_name())
        self.canvas.draw()          # R77: the picture is there when the answer is shown, not in the next Tk call
        self._drawn = self._draw_state()

    def _reset_margins(self):
        """ fig.clear() keeps the margins of the last tight_layout: every draw starts from the defaults, so
        one draw never narrows the next one (user find R43: the chart got narrower with every port unticked) """
        d = SubplotParams()
        self.fig.subplots_adjust(left=d.left, right=d.right, bottom=d.bottom, top=d.top)

    def _legend(self, ax, loc, ncol, most=None):
        """ legend of the axes; not part of tight_layout (a legend wider than the axes squeezed the axes
        to a strip and pushed the title out of the figure). loc LEGEND_ABOVE: over the plot area, under the
        title (GUI-2-150, _fit_legend makes room) """
        if loc == LEGEND_ABOVE:
            legend = ax.legend(fontsize=7, loc='lower left', bbox_to_anchor=(0.0, 1.0), ncol=ncol,
                               framealpha=0.5, borderaxespad=0.0)
        else:
            legend = ax.legend(fontsize=7, loc=loc, ncol=ncol, framealpha=0.5)
        legend.get_frame().set_facecolor(self.bg)
        for text in legend.get_texts():
            text.set_color(self.fg)
        legend.set_in_layout(False)
        self._legends[ax] = (loc, ncol, most or ncol)
        return legend

    def _fit_legend(self):
        """ after the layout and on resizing: as many legend columns (up to the first count) as fit the width
        of the axes """
        for ax in self.fig.axes:
            legend = ax.get_legend()
            if legend is None or ax not in self._legends:
                continue
            loc, ncol, most = self._legends[ax]
            try:
                renderer = self.fig.canvas.get_renderer()
                width = ax.get_window_extent(renderer).width
                if ncol < most:
                    ncol = most
                    legend = self._legend(ax, loc, ncol, most)
                while ncol > 1 and legend.get_window_extent(renderer).width > width:
                    ncol -= 1
                    legend = self._legend(ax, loc, ncol, most)
                if loc == LEGEND_ABOVE:
                    self._room_above(ax, legend, renderer)
            except (AttributeError, ValueError, RuntimeError):
                continue                            # no renderer yet: the next draw fits it

    def _room_above(self, ax, legend, renderer):
        """ GUI-2-150: the plot's top comes down by the legend's height, the title goes up by it - the legend sits
        between them and covers no data. From the margins of the layout (_top0), so a resize never adds up. A
        legend too high for the figure goes back into the plot (loc 'best': where it covers least). """
        fig_h = self.fig.get_figheight() * self.fig.dpi
        height = legend.get_window_extent(renderer).height + 2 * LEGEND_GAP_PX
        top0 = self._top0 if self._top0 is not None else self.fig.subplotpars.top
        if fig_h <= 0 or height > fig_h * LEGEND_MAX_SHARE or top0 - height / fig_h <= self.fig.subplotpars.bottom:
            _loc, ncol, most = self._legends[ax]
            self.fig.subplots_adjust(top=top0)
            self._legend(ax, 'best', ncol, most)
            self._legends.pop(ax, None)             # stays inside until the next draw
            return
        self.fig.subplots_adjust(top=top0 - height / fig_h)
        legend.set_bbox_to_anchor((0.0, 1.0 + LEGEND_GAP_PX / max(1.0, ax.get_window_extent(renderer).height)))
        pad = self._title_pad0 + height * 72.0 / self.fig.dpi
        ax.set_title(ax.get_title(), pad=pad, color=self.fg, fontsize=9)

    def _draw_type(self, ax, result, ptype):
        if result is None:
            self._empty(ax, self._tr('stat_win_no_data'))
        elif ptype == 'pie':
            self._draw_pie(ax, result)
        elif ptype == 'histogram':
            self._draw_histogram(ax, result)
        elif ptype in ('heatmap', 'profile'):
            self._draw_heatmap(ax, result, ptype)
        elif ptype in TIME_SERIES:
            self._draw_time(ax, result, ptype)
        else:
            self._empty(ax, ptype or '?')

    # ---------------------------------------------------------------- time charts
    def _draw_time(self, ax, result, ptype):
        refs = list(self.panel.get('refs') or [])
        unit = self._unit()
        kinds = self._kinds()
        data = fmt.combine_by_metric(result, refs, kinds)
        self._buckets = list(result.buckets)
        n = len(self._buckets)
        if not n or not any(fmt.is_finite(v) for row in data.values() for v in row):
            self._empty(ax, self._tr(self._no_data_key(result, refs)))
            return
        xs = list(range(n))
        if ptype == 'timeseries' and self._opt('by_entity'):
            self._draw_by_entity(ax, result, refs, unit, xs)
            self._finish_time(ax, result, unit, xs, legend=True)
            return
        names = [self._tr(self._metrics.get(r, {}).get('title_key', r)) for r in refs]
        conv = [[fmt.to_display(v, unit, self._unit_cfg) for v in data[r]] for r in refs]
        if ptype == 'stacked':
            ys = [[v or 0.0 for v in row] for row in conv]
            keep = [i for i, row in enumerate(ys) if any(row)]          # colours by shown series: no repeats
            if keep:
                fixed = self._opt('colors') or {}     # {metric id: palette name}, e.g. severities
                colors = [self.palette.get(fixed.get(refs[i], ''), self.colors[j % len(self.colors)])
                          for j, i in enumerate(keep)]
                polys = ax.stackplot(xs, *[ys[i] for i in keep], labels=[names[i] for i in keep], colors=colors,
                                     alpha=0.85)
                if self.compare is None and not (ptype == 'timeseries' and self._opt('by_entity')):
                    self._live = ('stacked', ax, keep, n, list(polys))
            else:                           # only zeros: a zero line (stackplot without series raises)
                ax.plot(xs, [0.0] * n, color=self.colors[0], linewidth=0.8)
        elif ptype == 'bar' and len(refs) > 1:
            tot = [fmt.totals(row) for row in conv]
            ax.bar(range(len(refs)), tot, color=[self.colors[i % len(self.colors)] for i in range(len(refs))])
            ax.set_xticks(range(len(refs)))
            ax.set_xticklabels(names, fontsize=7)
            if not any(tot):
                ax.set_ylim(0, 1)           # only zeros: no axis around 0
            if unit == 'count':
                ax.yaxis.set_major_locator(MaxNLocator(integer=True))     # period totals of counts: no 0.25 steps
            self._buckets = []
            return
        elif ptype == 'bar' and self._opt('by_entity') and self._draw_bar_by_entity(ax, result, refs[0], unit, xs):
            self._finish_time(ax, result, unit, xs, legend=True)
            return
        elif ptype == 'bar':
            ax.bar(xs, [v or 0.0 for v in conv[0]], width=0.85, color=self.colors[0])
        else:
            for i, row in enumerate(conv):
                ax.plot(xs, [float('nan') if v is None else v for v in row], label=names[i],
                        color=self.colors[i % len(self.colors)], linewidth=1.2)
        if self.compare is not None and ptype != 'stacked':
            cmp = fmt.combine_by_metric(self.compare, refs, kinds)
            for i, ref in enumerate(refs):
                row = [fmt.to_display(v, unit, self._unit_cfg) for v in cmp[ref]][:n]
                ax.plot(range(len(row)), [float('nan') if v is None else v for v in row], linestyle='--',
                        linewidth=1.0, color=self.colors[i % len(self.colors)], alpha=0.7)
        self._finish_time(ax, result, unit, xs, legend=len(refs) > 1)

    def _no_data_key(self, result, refs) -> str:
        """ PRIO 162 S4: 'only day values' when no metric of the panel has the resolution shown (MetricDef
            resolutions, e.g. the receive quality of a port), else 'no data' """
        res = getattr(result, 'resolution', '')
        allowed = [self._metrics.get(r, {}).get('resolutions') for r in refs]
        if res and allowed and all(isinstance(a, list) and a and res not in a for a in allowed):
            return 'stat_win_day_only' if all(a == ['day'] for a in allowed) else 'stat_win_no_data'
        return 'stat_win_no_data'

    def _draw_by_entity(self, ax, result, refs, unit, xs):
        """ options by_entity: one line per (metric, entity), band vmin..vmax, comparison dashed """
        cmp_rows = {}
        for ref in refs:
            for ent, values, _vmin, _vmax in fmt.by_entity(self.compare, ref, self.entity_order):
                cmp_rows[(ref, ent)] = values
        idx = 0
        rows = {ref: fmt.by_entity(self.result, ref, self.entity_order) for ref in refs}
        band = sum(len(r) for r in rows.values()) <= BAND_MAX_LINES       # more lines: bands only clutter
        def conv(row):
            out = [fmt.to_display(v, unit, self._unit_cfg) for v in row[:len(xs)]]
            return [float('nan') if v is None else v for v in out]
        for ref_idx, ref in enumerate(refs):
            mname = self._tr(self._metrics.get(ref, {}).get('title_key', ref))
            style = METRIC_STYLES[ref_idx % len(METRIC_STYLES)]       # '--' stays for the comparison
            for ent, values, vmin, vmax in rows[ref]:
                color = self.entity_color(ent, idx)
                idx += 1
                label = self.entity_labels.get(ent, ent or '')
                if len(refs) > 1:
                    label = f'{label} {mname}'
                ys = conv(values)
                ax.plot(xs[:len(ys)], ys, label=label, color=color, linewidth=1.2, linestyle=style)
                if band and vmin and vmax:
                    lo, hi = conv(vmin), conv(vmax)
                    width = min(len(lo), len(hi))
                    ax.fill_between(xs[:width], lo[:width], hi[:width], color=color, alpha=0.15, linewidth=0)
                if (ref, ent) in cmp_rows:
                    row = conv(cmp_rows[(ref, ent)])
                    ax.plot(range(len(row)), row, linestyle='--', linewidth=1.0, color=color, alpha=0.7)

    def _draw_bar_by_entity(self, ax, result, ref, unit, xs) -> bool:
        """ bar + by_entity: bars stacked by entity (refs[0]), colour per entity; False: no series per entity """
        rows = fmt.by_entity(result, ref, self.entity_order)
        if not rows:
            return False
        bottom = [0.0] * len(xs)
        for idx, (ent, values, _vmin, _vmax) in enumerate(rows):
            ys = [fmt.to_display(v, unit, self._unit_cfg) or 0.0 for v in values[:len(xs)]]
            ys += [0.0] * (len(xs) - len(ys))
            if not any(ys):
                continue                    # an entity without any value: no empty legend entry
            ax.bar(xs, ys, width=0.85, bottom=bottom, color=self.entity_color(ent, idx),
                   label=self.entity_labels.get(ent, ent or ''))
            bottom = [b + y for b, y in zip(bottom, ys)]
        return True

    def entity_color(self, entity_id, fallback_idx: int = 0) -> str:
        """ one colour per entity in every chart of the view: by its place in the window's entity list """
        order = list(self.entity_labels)
        idx = order.index(entity_id) if entity_id in order else fallback_idx
        return self.colors[idx % len(self.colors)]

    def _draw_events(self, ax):
        """ options events: vertical marks (alarm red, warn yellow) of the selected entities """
        self.marks = []
        sev_color = {'alarm': self.palette.get('down', 'red'), 'warn': self.palette.get('wait', 'orange')}
        for _pid, ev in self.events or []:
            if self.entity_order and ev.entity_id is not None and ev.entity_id not in self.entity_order:
                continue
            pos = fmt.bucket_pos(self._buckets, ev.ts)
            if pos is None:
                continue
            self.marks.append((pos, ev.kind, ev.entity_id, sev_color.get(ev.severity, self.fg)))
        many = len(self.marks) > MARKS_WITH_LINES
        for pos, _kind, _entity, color in self.marks:
            if not many:            # many marks: only the triangles on top, lines would hide the data
                ax.axvline(pos, color=color, linewidth=1.4, alpha=0.9)
            ax.plot([pos], [1.0], marker='v', markersize=5 if many else 7, color=color,
                    transform=ax.get_xaxis_transform(), clip_on=False)
        self.marks = [m[:3] for m in self.marks]

    def _finish_time(self, ax, result, unit, xs, legend=False):
        n = len(xs)
        lim = ax.dataLim
        if lim.y0 == 0 and lim.y1 == 0:
            ax.set_ylim(0, 1)               # only zeros: no axis around 0 with negative values
        if unit == 'count':
            ax.yaxis.set_major_locator(MaxNLocator(integer=True))     # counts: no 0.25 steps
        if self._opt('events'):
            self._draw_events(ax)
            if self.marks:                  # triangles sit on the upper edge: title a bit higher
                ax.set_title(ax.get_title(), pad=11, color=self.fg, fontsize=9)
                self._title_pad0 = 11.0
        self._tick_labels = (ax, list(xs), fmt.bucket_labels(self._buckets, result.resolution))
        ax.set_xlim(-0.5, n - 0.5)
        self._place_ticks()
        ax.callbacks.connect('xlim_changed', lambda _ax: self._place_ticks())     # toolbar zoom/pan
        suffix = fmt.axis_unit(unit, self._unit_cfg)
        if suffix:
            ax.set_ylabel(suffix, color=self.fg, fontsize=8)
        if legend and ax.get_legend_handles_labels()[0]:
            self._legend(ax, LEGEND_ABOVE, LEGEND_NCOL)
        if self._on_zoom and n > 2:
            self._selector = SpanSelector(ax, self._zoomed, 'horizontal', useblit=False, minspan=1.0,
                                          props={'alpha': 0.2, 'facecolor': self.colors[0]})

    def _place_ticks(self, _event=None):
        """ x labels of a time chart: as many as fit next to each other in the visible part (after drawing,
        resizing the window and toolbar zoom/pan) """
        if not self._tick_labels:
            return
        ax, xs, labels = self._tick_labels
        lo, hi = ax.get_xlim()
        shown = [i for i, x in enumerate(xs) if lo <= x <= hi] or list(range(len(xs)))
        first, last, n = shown[0], shown[-1] + 1, len(shown)
        step = max(1, n // 6, -(-n // self._max_ticks(ax, labels)))
        ax.set_xticks(xs[first:last:step])
        ax.set_xticklabels(labels[first:last:step], fontsize=7)
        ax.set_xlim(lo, hi, emit=False)             # set_xticks may widen the view; no new xlim_changed

    def _resized(self, _event=None):
        if self._legends:
            self._fit_legend()
        if self._tick_labels:
            self._place_ticks()
        if self._legends or self._tick_labels:
            self.canvas.draw_idle()
        if self._drawn is not None:         # R77: the new size is handled here - set_data(keep) need not rebuild
            self._drawn = self._draw_state()

    def _max_ticks(self, ax, labels) -> int:
        """ how many x labels fit next to each other (font size 7, about 5 px per character) """
        width = self.fig.get_figwidth() * self.fig.dpi * ax.get_position().width
        longest = max((len(str(lb)) for lb in labels), default=1)
        return max(2, int(width // (longest * 5 + 12)))

    def _zoomed(self, xmin, xmax):
        if not self._buckets:
            return
        first = max(0, int(round(xmin)))
        last = min(len(self._buckets) - 1, int(round(xmax)))
        if last <= first:
            return
        end = self._buckets[last + 1] if last + 1 < len(self._buckets) else self._buckets[last] + (
            self._buckets[last] - self._buckets[last - 1])
        self._on_zoom(self._buckets[first], end)

    # ---------------------------------------------------------------- heatmap / profile
    def _draw_heatmap(self, ax, result, ptype):
        refs = list(self.panel.get('refs') or [])
        kinds = self._kinds()
        entity = self._single_entity(result)
        data = fmt.combine_by_metric(result, refs[:1], kinds, entity_id=entity).get(refs[0] if refs else '', [])
        if entity is not None:
            ax.set_title(f'{self.title()} – {self.entity_labels.get(entity, entity)}')
        unit = self._unit()
        data = [fmt.to_display(v, unit, self._unit_cfg) for v in data]
        if not any(v is not None for v in data):
            self._empty(ax, self._tr('stat_win_no_data'))
            return
        mean = kinds.get(refs[0], 'counter') != 'counter'
        matrix = fmt.weekday_hour_matrix(result.buckets, data, mean=mean)
        self.matrix = matrix
        if ptype == 'profile':
            if mean:
                hours = []
                for h in range(24):
                    vals = [row[h] for row in matrix if row[h] is not None]
                    hours.append(sum(vals) / len(vals) if vals else 0)
            else:
                hours = [sum(row[h] or 0 for row in matrix) for h in range(24)]
            ax.bar(range(24), hours, color=self.colors[0])
            ax.set_xticks(range(0, 24, 2))
            return
        rows = [[float('nan') if v is None else v for v in row] for row in matrix]
        image = ax.imshow(rows, aspect='auto', cmap='magma' if is_dark(self) else 'YlOrRd',
                          interpolation='nearest')
        ax.set_yticks(range(7))
        ax.set_yticklabels([datetime(2026, 12, 14 + d).strftime('%a') for d in range(7)], fontsize=7)
        ax.set_xticks(range(0, 24, 2))
        ax.grid(False)
        bar = self.fig.colorbar(image, ax=ax)
        bar.ax.tick_params(colors=self.fg, labelsize=7)
        suffix = fmt.axis_unit(unit, self._unit_cfg)
        name = self._tr(self._metrics.get(refs[0], {}).get('title_key', refs[0]))
        how = self._tr('stat_win_hour_mean' if mean else 'stat_win_hour_sum')
        bar.set_label(f'{name}{f" [{suffix}]" if suffix else ""}, {how}', color=self.fg, fontsize=7)

    # ---------------------------------------------------------------- histogram
    def _draw_histogram(self, ax, table):
        """ refs[0] = table: column 0 entity text, the other columns class counts (grouped bars) """
        refs = self.panel.get('refs') or []
        cols = (self._tables.get(refs[0], {}) if refs else {}).get('columns', [])[1:]
        rows = [r for r in (table.rows or []) if len(r) > 1]
        if self.entity_order:
            rows = [r for r in rows if r[0] in self.entity_order] or rows
        if not rows or not cols or not any(any(v for v in r[1:] if fmt.is_finite(v)) for r in rows):
            self._empty(ax, self._tr('stat_win_no_data'))
            return
        width = 0.8 / len(rows)
        for i, row in enumerate(rows):
            vals = [float(v) if fmt.is_finite(v) else 0.0 for v in row[1:1 + len(cols)]]
            ax.bar([c + (i - (len(rows) - 1) / 2) * width for c in range(len(vals))], vals, width=width,
                   color=self.colors[i % len(self.colors)],
                   label=self.entity_labels.get(row[0], self._row_label(row[0])))
        ax.set_xticks(range(len(cols)))
        ax.set_xticklabels([c.get('cli_label') or self._tr(c.get('title_key', '')) for c in cols], fontsize=7)
        if len(rows) > 1:
            self._legend(ax, LEGEND_ABOVE, LEGEND_NCOL)       # GUI-2-150: bars up to the top, as lines

    def _row_label(self, value) -> str:
        """ the first cell of a table row as a chart label: a helper row key (ROW_KEYS, WEB-76) translated """
        return self._tr(value) if isinstance(value, str) and value in ROW_KEYS else str(value)

    # ---------------------------------------------------------------- pie
    def _pie_rows(self, table):
        """ (values, labels) of the wedges (the PIE_TOP biggest, the rest as '…') or None; a labelled helper row
        (ROW_KEYS, WEB-76) in its text """
        rows = [r for r in (table.rows or []) if len(r) > 1 and fmt.is_finite(r[1]) and r[1] > 0]   # wedges > 0
        if not rows:
            return None
        rows = sorted(rows, key=lambda r: -float(r[1]))
        top, rest = rows[:PIE_TOP], rows[PIE_TOP:]
        values = [float(r[1]) for r in top]
        labels = [self._row_label(r[0]) for r in top]
        if rest:
            values.append(sum(float(r[1]) for r in rest))
            labels.append('…')
        return values, labels

    def _draw_pie(self, ax, table):
        got = self._pie_rows(table)
        if got is None:
            self._empty(ax, self._tr('stat_win_no_data'))
            return
        values, labels = got
        wedges, texts, autotexts = ax.pie(values, labels=labels, autopct='%1.0f%%', startangle=90,
                                           colors=[self.colors[i % len(self.colors)] for i in range(len(values))],
                                           textprops={'fontsize': 7})
        for text in list(texts) + list(autotexts):
            text.set_color(self.fg)
        ax.axis('equal')
        self._live = ('pie', labels, list(wedges), list(texts), list(autotexts))


class TablePanel(ttk.Frame):
    def __init__(self, master, table_def: dict, tr, height=8, call_actions=None, on_row=None):
        """ call_actions: [(label key, callback(call))] for the row menu of a table with a call column
        (PRIO 67 stage 2: they filter or show, nothing sends, disconnects or deletes); greyed on the total row.
        on_row(first cell): a click on a row of an entity table takes the entity into the charts or out (R48) """
        super().__init__(master)
        self._on_row = on_row
        self._keys = {}                     # row iid -> raw first cell (on_row)
        self.chosen = None                  # first cells shown in the charts (bold rows; None: no marks)
        self._table = None
        self._def = table_def
        cols = table_def.get('columns', [])
        self._units = [c.get('unit', 'count') for c in cols]
        columns = []
        for c in cols:
            unit = fmt.axis_unit(c.get('unit', ''))
            title = tr(c['title_key']) + (f' [{unit}]' if unit and c.get('unit') != 'percent' else
                                          (' %' if c.get('unit') == 'percent' else ''))
            anchor = tk.W if c.get('unit') in ('text', 'key') else tk.E
            columns.append((c['id'], title, 110, anchor))
        self._tr = tr
        ttk.Label(self, text=tr(table_def.get('title_key', ''))).pack(anchor=tk.W)
        self.tree = SortableTree(self, columns, height=height, translate=False)
        self.tree.pack(fill=tk.BOTH, expand=True)
        if on_row is not None:
            self.tree.tree.bind('<ButtonRelease-1>', self._row_clicked, add='+')
            Tooltip(self.tree.tree, tr('stat_win_row_toggle'))
            bold = tkfont.nametofont('TkDefaultFont').copy()
            bold.configure(weight='bold')
            self._bold = bold                   # referenced: a collected font would drop the tag font
            self.tree.tree.tag_configure('chosen', font=bold)
        self.call_column = next((c['id'] for c in cols if c['id'] in CALL_COLUMNS), '')
        if self.call_column and call_actions:
            from gui.gui_classes.guiCL_row_menu import RowMenu
            get = self.tree._getTabStr

            def not_total(values):
                return values.get('#iid') != 'total'
            entries = [('action', key, callback, self.call_column, not_total) for key, callback in call_actions]
            self.tree.menu = RowMenu(self.tree.tree, entries + [('sep',), ('copy_rows', 'rm_copy_rows')],
                                     lambda key: get(key) if key.startswith(('rt_', 'rm_', 'sm_', 'cm_')) else key)
        else:
            self.tree.row_menu([('copy_rows', 'rm_copy_rows')])

    def _cell(self, value, idx):
        unit = self._units[idx] if idx < len(self._units) else 'count'
        if unit == 'key' and value:
            return self._tr(str(value))     # string table key of the provider (e.g. a reason code)
        if isinstance(value, str) and value in ROW_KEYS:    # WEB-76: a labelled helper row ("übrige", ...)
            return self._tr(value)
        if isinstance(value, bool):         # R83 (user, MCast channels): yes / no, translated - not 'True'
            return self._tr('stat_win_yes' if value else 'stat_win_no')
        return raw_cell(value, unit)

    def set_chosen(self, chosen):
        """ first cells shown in the charts: bold rows (the selection may change after the table arrived) """
        chosen = set(chosen) if chosen is not None else None
        if chosen != self.chosen:
            self.chosen = chosen
            if self._table is not None:
                self.set_data(self._table)

    def set_data(self, table):
        self._table = table
        rows = []
        self._keys = {}
        for idx, row in enumerate((table.rows if table else []) or []):
            mark = ('chosen',) if self.chosen is not None and row and str(row[0]) in self.chosen else ()
            rows.append((idx, [self._cell(v, i) for i, v in enumerate(row)], mark))
            if row:
                self._keys[str(idx)] = row[0]
        if table is not None and table.total and rows:     # WEB-76 (user): no total row on no data
            cells = [self._cell(v, i) for i, v in enumerate(table.total)]
            if cells and str(cells[0]).startswith('Total'):           # providers write 'Total' / 'Total 12'
                cells[0] = self._tr('stat_win_total') + str(cells[0])[len('Total'):]
            elif cells and str(table.total[0]).startswith('stat_'):  # WEB-76: 'key|arg|arg' (e.g. top N)
                key, *args = str(table.total[0]).split(TOTAL_KEY_SEP)
                try:
                    cells[0] = self._tr(key).format(*args)
                except (IndexError, KeyError, ValueError):     # a text with other fields: the bare text
                    cells[0] = self._tr(key)
            elif cells and not str(cells[0]).strip():                # WEB-76: never an unlabelled total row
                cells[0] = self._tr('stat_win_total')
            rows.append(('total', cells, ('static',)))
        self.tree.set_rows(rows)


    def _row_clicked(self, event):
        tree = self.tree.tree
        if tree.identify_region(event.x, event.y) not in ('cell', 'tree'):
            return                          # heading (sorting) or empty space
        iid = tree.identify_row(event.y)
        if iid in self._keys:               # not the total row
            self._on_row(self._keys[iid])


class KpiTiles(ttk.Frame):
    """ KPI tiles in as many columns as the width allows (main frame does not scroll, GUI_LEITFADEN Layout,
    B-0400): compact tiles - area as frame title, KPI title, value and change in one line below """
    TILE_MIN_W = 165            # px per column; the columns follow the width of the frame
    COLS_MAX = 8
    TITLE_MAX_W = TILE_MIN_W - 20   # a longer KPI title is cut ('…', whole title as tooltip): it must not
                                    # widen every (uniform) column nor add a line (R39 smoke, PortStat +47 px)

    LIST_ROW_H = 22             # px per list row (estimate for the rows that fit)

    def __init__(self, master, tr, unit_cfg=None, max_h=None):
        """ max_h() -> px the tiles may take (None: no limit). When they need more (all areas on the overview,
        GUI-2 fit audit R42: +91 px at 1280x720), the KPIs are shown as a list that scrolls instead """
        super().__init__(master)
        self._tr = tr
        self._unit_cfg = unit_cfg
        self._max_h = max_h
        self._list = None                   # SortableTree in list mode
        self._list_rows = []
        self.tiles = {}
        self.refs = None                    # view panel: KPI ids to show (None: all, overview)
        self.current = []
        self.compare = None
        self._frames = []
        self.cols = 0
        self.bind('<Configure>', self._on_resize, add='+')

    def _fit_title(self, title: str) -> str:
        try:
            font = tkfont.nametofont('TkDefaultFont')
        except tk.TclError:
            return title
        if font.measure(title) <= self.TITLE_MAX_W:
            return title
        while title and font.measure(title + '…') > self.TITLE_MAX_W:
            title = title[:-1]
        return title.rstrip() + '…'

    def _tile_w(self) -> int:
        """ px per column: the widest tile, at least TILE_MIN_W (a wide value must not push the row out) """
        widths = [tile.winfo_reqwidth() for tile in self._frames]
        return max([self.TILE_MIN_W] + [w + 6 for w in widths if w > 1])

    def _cols_for(self, width: int) -> int:
        return max(1, min(self.COLS_MAX, len(self._frames) or 1, int(width) // self._tile_w()))

    def _on_resize(self, event=None):
        width = event.width if event is not None else self.winfo_width()
        if width > 1 and (self._cols_for(width) != self.cols or self._mode_changes(width)):
            self._layout(width)

    def _limit(self):
        try:
            return int(self._max_h()) if self._max_h is not None else None
        except (tk.TclError, TypeError, ValueError):
            return None

    def _tiles_h(self, cols: int) -> int:
        rows = -(-len(self._frames) // max(1, cols))
        return rows * (max([t.winfo_reqheight() for t in self._frames] or [0]) + 4)

    def _too_high(self, cols: int) -> bool:
        limit = self._limit()
        return bool(limit and limit > 1 and self._frames and self._tiles_h(cols) > limit)

    def _mode_changes(self, width) -> bool:
        return self._too_high(self._cols_for(width)) != (self._list is not None)

    def _layout(self, width=None):
        width = width or self.winfo_width()
        cols = self._cols_for(width if width > 1 else self.TILE_MIN_W * 4)
        if self._too_high(cols):
            self._show_list()
            return
        self._hide_list()
        for col in range(max(cols, self.cols)):
            self.columnconfigure(col, weight=1 if col < cols else 0, uniform='kpi' if col < cols else '')
        self.cols = cols
        for idx, tile in enumerate(self._frames):
            tile.grid(row=idx // cols, column=idx % cols, sticky='nsew', padx=3, pady=2)

    def _show_list(self):
        """ the KPIs as rows (area, KPI, value, change): a list may scroll, the window must not """
        for tile in self._frames:
            tile.grid_remove()
        height = max(3, ((self._limit() or 0) - 30) // self.LIST_ROW_H)
        if self._list is None:
            tr = self._tr
            self._list = SortableTree(self, [('area', tr('stat_win_ev_area'), 140),
                                             ('kpi', tr('stat_win_kpi_name'), 260),
                                             ('value', tr('stat_win_kpi_value'), 120, tk.E),
                                             ('delta', tr('stat_win_kpi_delta'), 90, tk.E)],
                                      height=height, translate=False)
            self._list.set_rows(self._list_rows)
        else:
            self._list.tree.configure(height=height)
        for col in range(self.cols):
            self.columnconfigure(col, weight=0, uniform='')
        self.columnconfigure(0, weight=1)
        self.cols = 0
        self._list.grid(row=0, column=0, sticky='nsew', padx=3, pady=2)

    def _hide_list(self):
        if self._list is not None:
            self._list.destroy()
            self._list = None

    def set_data(self, kpis, compare=None, area_titles=None):
        """ kpis/compare: [(provider id, Kpi)] """
        for child in self.winfo_children():
            child.destroy()
        self._list = None
        self._list_rows = []
        self.tiles = {}
        self._frames = []
        cmp_map = {(pid, k.id): k.value for pid, k in (compare or [])}
        if not kpis:
            ttk.Label(self, text=self._tr('stat_win_no_data')).grid(row=0, column=0, padx=8, pady=8)
            return
        # GCV-34: a fixed name per place - a rebuild (one per answer of a provider) gives its tiles the names of the
        # last one, not Tk's next numbers: the same tiles have the same paths whatever answers came before (local and
        # remote GUI get them in other steps). The old tiles are destroyed above, the names are free
        for i, (pid, kpi) in enumerate(kpis):
            tile = ttk.LabelFrame(self, text=(area_titles or {}).get(pid, pid), name=f'tile{i}')
            title = self._tr(kpi.title_key)
            shown = self._fit_title(title)
            label = ttk.Label(tile, text=shown)
            label.pack(anchor=tk.W, padx=6)
            if shown != title:
                Tooltip(label, title)
            line = ttk.Frame(tile)
            line.pack(fill=tk.X, padx=6, pady=(0, 2))
            value = fmt.fmt_value(kpi.value, kpi.unit, self._unit_cfg)
            ttk.Label(line, text=value, font=('TkDefaultFont', 13, 'bold')).pack(side=tk.LEFT)
            if compare:
                delta = fmt.fmt_delta(fmt.delta_pct(kpi.value, cmp_map.get((pid, kpi.id))))
                ttk.Label(line, text=delta).pack(side=tk.LEFT, padx=(8, 0))
            self.tiles[(pid, kpi.id)] = value
            self._frames.append(tile)
            self._list_rows.append((len(self._list_rows), [tile.cget('text'), title, value,
                                                           delta if compare else ''], ()))
        self.update_idletasks()             # tile sizes for _tile_w()
        self._layout()


class EventsPanel(ttk.Frame):
    def __init__(self, master, tr, height=8):
        super().__init__(master)
        self._tr = tr
        self.tree = SortableTree(self, [('time', tr('stat_win_ev_time'), 130), ('area', tr('stat_win_ev_area'), 90),
                                        ('text', tr('stat_win_ev_text'), 520)], height=height, translate=False)
        self.tree.pack(fill=tk.BOTH, expand=True)
        self.tree.row_menu([('copy_rows', 'rm_copy_rows')])

    def set_data(self, events, area_titles=None):
        rows = []
        for idx, (pid, ev) in enumerate(reversed(events or [])):
            text = self._tr(ev.title_key)
            try:
                text = text.format(**(ev.args or {}))
            except (KeyError, IndexError, ValueError):
                pass
            rows.append((idx, [date_fmt.strftime('%d.%m.%Y %H:%M', ev.ts),
                               (area_titles or {}).get(pid, pid), text], SEVERITY_TAG.get(ev.severity, ())))
        self.tree.set_rows(rows[:200])


class AuditPanel(ttk.Frame):
    """ audit area list: newest first, rows coloured by severity; hint when the filter hides rows """

    def __init__(self, master, tr, height=14, on_open=None):
        """ on_open(provider id, Event): double click / row menu 'open' (the window decides where to) """
        super().__init__(master)
        self._tr = tr
        self._on_open = on_open
        self.items = []                     # [(provider id, Event)] in list order (iid = index)
        self.tree = SortableTree(self, [('time', tr('stat_win_ev_time'), 130),
                                        ('severity', tr('stat_audit_c_severity'), 80),
                                        ('area', tr('stat_win_ev_area'), 110),
                                        ('text', tr('stat_win_ev_text'), 460),
                                        ('entity', tr('stat_audit_c_entity'), 110)],
                                 height=height, translate=False)
        # hint packed first at the bottom: on a short window the list gives up rows, the hint stays visible
        self.hint = ttk.Label(self, text='', anchor=tk.W)
        self.hint.pack(side=tk.BOTTOM, fill=tk.X)
        self.tree.pack(fill=tk.BOTH, expand=True)
        menu = [('copy_rows', 'rm_copy_rows')]
        if on_open is not None:
            menu = [('action', tr('stat_audit_open'), lambda iid: self._open(iid)), ('sep',)] + menu
        self.tree.row_menu(menu)
        if on_open is not None:
            self.tree.tree.bind('<Double-1>', self._double, add='+')
        self.shown = 0

    def set_data(self, events, area_titles=None, total=None):
        """ events: [(provider id, Event)] newest first (filtered); total: events in the period """
        rows = []
        self.items = list((events or [])[:LIST_MAX])
        for idx, (pid, ev) in enumerate(self.items):
            sev = severity(ev)
            rows.append((idx, [date_fmt.strftime('%d.%m.%Y %H:%M:%S', ev.ts),
                               self._tr(f'stat_audit_sev_{sev}'), (area_titles or {}).get(pid, pid),
                               event_text(ev, self._tr), str(ev.entity_id or '')], SEVERITY_TAG.get(sev, ())))
        self.tree.set_rows(rows)
        self.shown = len(rows)
        count = len(events or [])
        if count > LIST_MAX:
            text = self._tr('stat_audit_more').format(count - LIST_MAX)
        elif total is not None:
            text = self._tr('stat_audit_count').format(count, total)
        else:
            text = ''
        self.hint.configure(text=text)

    def item(self, iid):
        """ (provider id, Event) of a row, None for an unknown iid """
        try:
            return self.items[int(iid)]
        except (ValueError, IndexError, TypeError):
            return None

    def _open(self, iid):
        hit = self.item(iid)
        if hit is not None and self._on_open is not None:
            self._on_open(*hit)

    def _double(self, event):
        iid = self.tree.tree.identify_row(event.y)
        if iid:
            self._open(iid)
