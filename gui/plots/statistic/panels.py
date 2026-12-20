"""
    PoPT - statistics window: panels (DEV-Statistik S4c).

    ChartPanel   matplotlib Figure (no pyplot) for timeseries, stacked, bar, heatmap/profile, pie;
                 comparison period dashed; drag on a time chart zooms (model.zoom)
    TablePanel   sortable table (gui/routing/common.SortableTree) with row menu (copy rows)
    KpiTiles     dashboard tiles: value, unit, change against the comparison period
    EventsPanel  events of all providers
    Theme like gui/routing/tab_stats._apply_theme (DEV-GUI): background, text, grid and series colours.
"""
import tkinter as tk
from datetime import datetime
from tkinter import ttk

from matplotlib.figure import Figure
from matplotlib.widgets import SpanSelector

from gui import FigureCanvasTkAgg
from gui.plots.statistic import fmt
from gui.routing.common import SortableTree, is_dark, palette, theme_background

TIME_SERIES = ('timeseries', 'stacked', 'bar')
PIE_TOP = 6
SEVERITY_TAG = {'warn': ('wait',), 'alarm': ('down',)}     # palette tags of SortableTree
SERIES_COLORS = ('static', 'up', 'wait', 'down', 'own', 'hidden', 'probation', 'off')


def raw_cell(value, unit):
    """ table cell: plain numbers (the table sorts by the first number), units in the header """
    if value is None:
        return '–'
    if unit in ('count', 'bytes'):
        try:
            return str(int(value))
        except (TypeError, ValueError):
            return str(value)
    if unit in ('percent', 'ms', 's', 'humidity'):
        return f'{float(value):.1f}'
    if unit == 'text':
        return str(value)
    return fmt.fmt_value(value, unit)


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
        self.canvas.get_tk_widget().pack(fill=tk.BOTH, expand=True)
        self.result = None
        self.compare = None

    def dispose(self):
        """ free the figure and its Tk image (window close, Tk thread) """
        self._selector = None
        self.fig.clear()
        self.canvas.get_tk_widget().destroy()

    def title(self) -> str:
        if self.panel.get('title_key'):
            return self._tr(self.panel['title_key'])
        refs = self.panel.get('refs') or []
        if self.panel.get('type') == 'pie' and refs and refs[0] in self._tables:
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
        self.draw()

    def _empty(self, ax, text):
        ax.text(0.5, 0.5, text, color=self.fg, ha='center', va='center', transform=ax.transAxes)
        ax.set_xticks([])
        ax.set_yticks([])

    def draw(self):
        self.fig.clear()
        ax = self.fig.add_subplot(111)
        self._style(ax)
        ax.set_title(self.title())
        ptype = self.panel.get('type')
        result = self.result
        self._selector = None
        if result is None:
            self._empty(ax, self._tr('stat_win_no_data'))
        elif ptype == 'pie':
            self._draw_pie(ax, result)
        elif ptype in ('heatmap', 'profile'):
            self._draw_heatmap(ax, result, ptype)
        elif ptype in TIME_SERIES:
            self._draw_time(ax, result, ptype)
        else:
            self._empty(ax, ptype or '?')
        try:
            self.fig.tight_layout()
        except (ValueError, RuntimeError):
            pass                                    # too small: keep the default layout
        self.canvas.draw_idle()

    # ---------------------------------------------------------------- time charts
    def _draw_time(self, ax, result, ptype):
        refs = list(self.panel.get('refs') or [])
        unit = self._unit()
        data = fmt.sum_by_metric(result, refs)
        self._buckets = list(result.buckets)
        n = len(self._buckets)
        if not n or not any(fmt.totals(v) for v in data.values()):
            self._empty(ax, self._tr('stat_win_no_data'))
            return
        xs = list(range(n))
        names = [self._tr(self._metrics.get(r, {}).get('title_key', r)) for r in refs]
        conv = [[fmt.to_display(v, unit, self._unit_cfg) for v in data[r]] for r in refs]
        if ptype == 'stacked':
            ys = [[v or 0.0 for v in row] for row in conv]
            keep = [i for i, row in enumerate(ys) if any(row)]          # colours by shown series: no repeats
            ax.stackplot(xs, *[ys[i] for i in keep], labels=[names[i] for i in keep],
                         colors=[self.colors[j % len(self.colors)] for j in range(len(keep))], alpha=0.85)
        elif ptype == 'bar' and len(refs) > 1:
            tot = [fmt.totals(row) for row in conv]
            ax.bar(range(len(refs)), tot, color=[self.colors[i % len(self.colors)] for i in range(len(refs))])
            ax.set_xticks(range(len(refs)))
            ax.set_xticklabels(names, fontsize=7)
            self._buckets = []
            return
        elif ptype == 'bar':
            ax.bar(xs, [v or 0.0 for v in conv[0]], width=0.85, color=self.colors[0])
        else:
            for i, row in enumerate(conv):
                ax.plot(xs, [float('nan') if v is None else v for v in row], label=names[i],
                        color=self.colors[i % len(self.colors)], linewidth=1.2)
        if self.compare is not None and ptype != 'stacked':
            cmp = fmt.sum_by_metric(self.compare, refs)
            for i, ref in enumerate(refs):
                row = [fmt.to_display(v, unit, self._unit_cfg) for v in cmp[ref]][:n]
                ax.plot(range(len(row)), [float('nan') if v is None else v for v in row], linestyle='--',
                        linewidth=1.0, color=self.colors[i % len(self.colors)], alpha=0.7)
        labels = fmt.bucket_labels(self._buckets, result.resolution)
        step = max(1, n // 6)
        ax.set_xticks(xs[::step])
        ax.set_xticklabels(labels[::step], fontsize=7)
        ax.set_xlim(-0.5, n - 0.5)
        suffix = fmt.axis_unit(unit, self._unit_cfg)
        if suffix:
            ax.set_ylabel(suffix, color=self.fg, fontsize=8)
        if len(refs) > 1:
            legend = ax.legend(fontsize=7, loc='upper left', ncol=min(4, len(refs)), framealpha=0.5)
            legend.get_frame().set_facecolor(self.bg)
            for text in legend.get_texts():
                text.set_color(self.fg)
        if self._on_zoom and n > 2:
            self._selector = SpanSelector(ax, self._zoomed, 'horizontal', useblit=False, minspan=1.0,
                                          props={'alpha': 0.2, 'facecolor': self.colors[0]})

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
        data = fmt.sum_by_metric(result, refs[:1]).get(refs[0] if refs else '', [])
        if not fmt.totals(data):
            self._empty(ax, self._tr('stat_win_no_data'))
            return
        matrix = fmt.weekday_hour_matrix(result.buckets, data)
        if ptype == 'profile':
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

    # ---------------------------------------------------------------- pie
    def _draw_pie(self, ax, table):
        rows = [r for r in (table.rows or []) if len(r) > 1 and r[1]]
        if not rows:
            self._empty(ax, self._tr('stat_win_no_data'))
            return
        rows = sorted(rows, key=lambda r: -float(r[1]))
        top, rest = rows[:PIE_TOP], rows[PIE_TOP:]
        values = [float(r[1]) for r in top]
        labels = [str(r[0]) for r in top]
        if rest:
            values.append(sum(float(r[1]) for r in rest))
            labels.append('…')
        _wedges, texts, autotexts = ax.pie(values, labels=labels, autopct='%1.0f%%', startangle=90,
                                           colors=[self.colors[i % len(self.colors)] for i in range(len(values))],
                                           textprops={'fontsize': 7})
        for text in list(texts) + list(autotexts):
            text.set_color(self.fg)
        ax.axis('equal')


class TablePanel(ttk.Frame):
    def __init__(self, master, table_def: dict, tr, height=8):
        super().__init__(master)
        self._def = table_def
        cols = table_def.get('columns', [])
        self._units = [c.get('unit', 'count') for c in cols]
        columns = []
        for c in cols:
            unit = fmt.axis_unit(c.get('unit', ''))
            title = tr(c['title_key']) + (f' [{unit}]' if unit and c.get('unit') != 'percent' else
                                          (' %' if c.get('unit') == 'percent' else ''))
            anchor = tk.W if c.get('unit') == 'text' else tk.E
            columns.append((c['id'], title, 110, anchor))
        ttk.Label(self, text=tr(table_def.get('title_key', ''))).pack(anchor=tk.W)
        self.tree = SortableTree(self, columns, height=height, translate=False)
        self.tree.pack(fill=tk.BOTH, expand=True)
        self.tree.row_menu([('copy_rows', 'rm_copy_rows')])

    def set_data(self, table):
        rows = []
        for idx, row in enumerate((table.rows if table else []) or []):
            cells = [raw_cell(v, self._units[i] if i < len(self._units) else 'count') for i, v in enumerate(row)]
            rows.append((idx, cells, ()))
        if table is not None and table.total:
            cells = [raw_cell(v, self._units[i] if i < len(self._units) else 'count')
                     for i, v in enumerate(table.total)]
            rows.append(('total', cells, ('static',)))
        self.tree.set_rows(rows)


class KpiTiles(ttk.Frame):
    COLS = 4

    def __init__(self, master, tr, unit_cfg=None):
        super().__init__(master)
        self._tr = tr
        self._unit_cfg = unit_cfg
        self.tiles = {}
        self.refs = None                    # view panel: KPI ids to show (None: all, overview)
        self.current = []
        self.compare = None

    def set_data(self, kpis, compare=None, area_titles=None):
        """ kpis/compare: [(provider id, Kpi)] """
        for child in self.winfo_children():
            child.destroy()
        self.tiles = {}
        cmp_map = {(pid, k.id): k.value for pid, k in (compare or [])}
        if not kpis:
            ttk.Label(self, text=self._tr('stat_win_no_data')).grid(row=0, column=0, padx=8, pady=8)
            return
        for idx, (pid, kpi) in enumerate(kpis):
            tile = ttk.LabelFrame(self, text=(area_titles or {}).get(pid, pid))
            tile.grid(row=idx // self.COLS, column=idx % self.COLS, sticky='nsew', padx=4, pady=4)
            ttk.Label(tile, text=self._tr(kpi.title_key)).pack(anchor=tk.W, padx=6)
            value = fmt.fmt_value(kpi.value, kpi.unit, self._unit_cfg)
            ttk.Label(tile, text=value, font=('TkDefaultFont', 14, 'bold')).pack(anchor=tk.W, padx=6)
            delta = fmt.fmt_delta(fmt.delta_pct(kpi.value, cmp_map.get((pid, kpi.id)))) if compare else ''
            ttk.Label(tile, text=delta).pack(anchor=tk.W, padx=6, pady=(0, 4))
            self.tiles[(pid, kpi.id)] = value
        for col in range(self.COLS):
            self.columnconfigure(col, weight=1)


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
            rows.append((idx, [datetime.fromtimestamp(ev.ts).strftime('%d.%m.%Y %H:%M'),
                               (area_titles or {}).get(pid, pid), text], SEVERITY_TAG.get(ev.severity, ())))
        self.tree.set_rows(rows[:200])
