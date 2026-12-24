"""
    PoPT - APRS weather stations window (PRIO 23 G2, SKIZZE_APRS_GUI §2; the old WX list and plot windows
    were removed in G6).

    One window (F1): the station list on top, the graphs of the chosen station below; the row menu can
    open the graphs of a station in a window of their own. Data only through the statistics hub
    (provider 'aprs'): hub.cached() runs in the hub thread, the callbacks put the results into a queue
    that the window empties in the Tk thread (after() timer) - no DB access in the Tk thread (S1).
    Model (Tk-free): gui/aprs/wx_view_model.py. Graph toolbar: gui/plots/compact_toolbar.py (DEV-Statistik).
"""
import io
import math
import queue
import threading
import time
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

import matplotlib.dates as mdates
from matplotlib.figure import Figure

from ax25aprs.aprs_wx import wx_keep_days
from cfg.bundled import bundled
from cfg.logger_config import logger
from cfg.popt_config import POPT_CFG
from fnc.str_fnc import get_strTab
from gui import FigureCanvasTkAgg
from gui.aprs import aprs_ui
from gui.guiMain import ui_access
from gui.gui_classes.guiCL_ask import ask_integer
from gui.aprs.wx_view_model import GRAPHS, LIST_COLUMNS, LIST_PERIODS, LIVE_PLOT_S, PLOT_PERIODS, SOURCES, \
    WXViewModel, normalize_wx_gui_cfg
from gui.plots.compact_toolbar import CompactToolbar
from gui.routing.common import SortableTree, is_dark, palette, theme_background

POLL_MS = 200
# GUI>APRS-6 #1: hub.cached() never calls back on a fresh cache hit, so every request gets a deadline;
# a request the hub has not answered by then is dropped and the poll stops when none is left
HIT_WAIT_S = 5.0            # cache hit: a refresh may still come (stale entry), but not for long
MISS_WAIT_S = 120.0         # no cache entry: the hub job runs (DB query)
EXPORT_PAGE_ROWS = 1000     # CSV rows of one aprs.wx_export answer (worst row ~120 bytes: below 192 KiB)
MIN_PANEL_PX = 60           # GUI>APRS-6 #3: below this height per graph, fewer graphs are drawn
MIN_GRAPH_AREA_PX = 300     # the list never takes the graphs' room below this
MARGIN_PX = {'left': 52, 'right': 44, 'top': 16, 'bottom': 34}    # date offset line fits below the axis
REFRESH_MS = 60000          # list refresh without new packets (age column, stations dropping out)
CFG_KEY = 'gui_aprs_wx'
PROVIDER = 'aprs'
PANEL_COLORS = {'temp': 'down', 'dewpoint': 'own', 'pressure': 'static', 'wind': 'up', 'gust': 'wait',
                'wind_dir': 'hidden', 'rain': 'static', 'rain_24h': 'probation', 'humidity': 'up',
                'lum': 'wait'}


def _tr(key):
    return get_strTab(key, POPT_CFG.get_guiCFG_language())


def set_wx_keep_days(owner, days: int) -> int:
    """ read-modify-write of aprs_ais over the command cfg.set (Fern-GUI S2: a copy of the mirror, never changed
    in place); the job id, 0 if not sent """
    ais_cfg = dict(aprs_ui.cfg(owner).get_CFG_aprs_ais() or {})
    ais_cfg['aprs_wx_keep_days'] = max(0, int(days))
    return aprs_ui.cfg_set(owner, 'aprs_ais', ais_cfg)


def load_wx_gui_cfg(owner=None) -> dict:
    """ the window's own settings (gui_main_parm, the GUI's own config over the mirror) """
    return normalize_wx_gui_cfg(aprs_ui.cfg(owner).get_guiPARM_main_param_by_key(CFG_KEY))


def save_wx_gui_cfg(cfg: dict, owner=None):
    """ the GUI's own config, never sent to the core (ui_access.gui_cfg_merge: only a key the area has) """
    ui_access.gui_cfg_merge(aprs_ui.main_gui(owner), 'gui_main_parm', {CFG_KEY: dict(cfg)})


def stats_client(widget, hub):
    """ Fern-GUI S2 (KOORDINATION>APRS-48): stats.cached over the facade once the core registered it; until R54
    brings it in, the direct path over the hub (ui_access.has_query; removed after the integration) """
    if ui_access.has_query('stats.cached'):
        from gui.aprs.wx_stats_client import StatsClient
        return StatsClient(widget)
    return HubClient(widget, hub)


def _make_done(inbox, token):
    """ hub thread callback: holds only the queue and a number - never a widget, so no Tk object is ever
    released (garbage collected) in the hub thread (Tcl_AsyncDelete crash) """
    def done(result):
        inbox.put((token, result))
    return done


class HubClient:
    """ hub.cached() for a Tk widget: results come back in the Tk thread via a queue + after() """

    def __init__(self, widget, hub):
        self._widget = widget
        self._hub = hub
        self._inbox = queue.SimpleQueue()
        self._handlers = {}                 # token -> (on_result, deadline) (Tk side only)
        self._token = 0
        self._poll_id = None

    def request(self, kind, on_result, max_age=30.0, **args):
        if self._hub is None:
            return
        self._token += 1
        token = self._token
        self._handlers[token] = (on_result, time.monotonic() + MISS_WAIT_S)
        done = _make_done(self._inbox, token)
        hit = self._hub.cached(kind, PROVIDER, callback=done, max_age=max_age, **args)
        if hit is not None:
            # fresh hit: the hub will not call back; stale hit: the refresh may follow shortly
            self._handlers[token] = (on_result, time.monotonic() + HIT_WAIT_S)
            on_result(hit)
        self._schedule()

    @property
    def pending(self) -> int:
        return len(self._handlers)

    def _schedule(self):
        if self._poll_id is None:
            self._poll_id = self._widget.after(POLL_MS, self._poll)

    def _poll(self):
        self._poll_id = None
        while True:
            try:
                token, result = self._inbox.get_nowait()
            except queue.Empty:
                break
            entry = self._handlers.pop(token, None)
            if entry is None:
                continue                    # dropped after its deadline, or window closing
            try:
                entry[0](result)
            except tk.TclError:
                return                      # window closed meanwhile
            except Exception as ex:   # noqa: BLE001 - GUI>APRS-6 #2: one bad result must not end the poll chain
                logger.error(f'APRS-WX: showing a statistics result failed: {ex}', exc_info=True)
        now = time.monotonic()
        for token in [t for t, (_cb, deadline) in self._handlers.items() if deadline < now]:
            del self._handlers[token]
        if self._handlers:
            self._schedule()

    def stop(self):
        self._handlers.clear()
        if self._poll_id is not None:
            try:
                self._widget.after_cancel(self._poll_id)
            except tk.TclError:
                pass
            self._poll_id = None


class WXGraphFrame(ttk.Frame):
    """ header, period choice, compact toolbar, one axes per visible graph, graph check boxes """

    def __init__(self, master, model: WXViewModel, client: HubClient, on_cfg_changed=None):
        super().__init__(master)
        self.model = model
        self._client = client
        self._on_cfg_changed = on_cfg_changed
        self.result = None
        self.lines = {}
        self._loaded_at = 0.0
        self._req_gen = 0
        self._layout = None
        self._theme()
        # header
        head = ttk.Frame(self)
        head.pack(side=tk.TOP, fill=tk.X)
        self.info_var = tk.StringVar(self, value=_tr('aprs_wx_no_station'))
        ttk.Label(head, textvariable=self.info_var, anchor=tk.W).pack(side=tk.LEFT, fill=tk.X, expand=True)
        bar = ttk.Frame(self)
        bar.pack(side=tk.TOP, fill=tk.X)
        ttk.Label(bar, text=_tr('aprs_wx_plot_period')).pack(side=tk.LEFT, padx=(0, 4))
        self.period_var = tk.StringVar(self, value=model.plot_period)
        for name in PLOT_PERIODS:
            ttk.Radiobutton(bar, text=_tr(f'stat_win_p_{name}'), value=name, variable=self.period_var,
                            command=self._period_changed).pack(side=tk.LEFT)
        # figure
        self.fig = Figure(figsize=(8, 4), dpi=90)
        self.fig.set_facecolor(self.bg)
        self.canvas = FigureCanvasTkAgg(self.fig, master=self)
        self.canvas.get_tk_widget().configure(highlightthickness=0, borderwidth=0, background=self.bg)
        self.toolbar = CompactToolbar(self.canvas, bar, buttons=('home', 'back', 'pan', 'zoom', 'save'),
                                      save_name='popt_aprs_wx', tr=_tr)
        self.toolbar.pack(side=tk.RIGHT)
        # graph check boxes + min/max/mean
        foot = ttk.Frame(self)
        foot.pack(side=tk.BOTTOM, fill=tk.X)
        self.graph_vars = {}
        for gid, _default in GRAPHS:
            var = tk.BooleanVar(self, value=gid in model.graphs)
            self.graph_vars[gid] = var
            ttk.Checkbutton(foot, text=_tr(f'aprs_wx_g_{gid}'), variable=var,
                            command=lambda g=gid: self._graph_toggled(g)).pack(side=tk.LEFT, padx=2)
        self.stats_var = tk.StringVar(self, value='')
        ttk.Label(self, textvariable=self.stats_var, anchor=tk.W).pack(side=tk.BOTTOM, fill=tk.X)
        self.canvas.get_tk_widget().pack(side=tk.TOP, fill=tk.BOTH, expand=True)
        self._resize_id = None
        self._disposed = False
        self.canvas.get_tk_widget().bind('<Configure>', self._resized, add='+')
        self.draw()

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
        self.palette = palette(self)

    def _color(self, key):
        return self.palette.get(PANEL_COLORS.get(key, 'static'), self.fg)

    # ---------------------------------------------------------------- user
    def _period_changed(self):
        self.model.plot_period = self.period_var.get()
        self.model.plot_range = None
        self._cfg_changed()
        self.load(force=True)

    def _graph_toggled(self, gid):
        self.model.set_graph(gid, self.graph_vars[gid].get())
        self._cfg_changed()
        self.draw()

    def _cfg_changed(self):
        if self._on_cfg_changed:
            self._on_cfg_changed()

    # ---------------------------------------------------------------- data
    def set_info(self, info: dict):
        if not info:
            self.info_var.set(_tr('aprs_wx_no_station'))
            return
        parts = [info['call']] + [info[k] for k in ('locator', 'distance') if info.get(k)]
        text = ' · '.join(parts)
        if info.get('comment'):
            text += f'  „{info["comment"]}“'
        if info.get('last'):
            text += '   ' + _tr('aprs_wx_last').format(info['last'], info['age_min'])
        self.info_var.set(text)

    def load(self, force=False):
        """ ask the hub for the series of the chosen station (hub thread) """
        query = self.model.series_query(time.time())
        if query is None:
            self.result, self.lines = None, {}
            self.draw()
            return
        self._req_gen += 1
        gen = self._req_gen
        self._loaded_at = time.monotonic()
        self.stats_var.set(_tr('aprs_wx_loading'))
        self._client.request('series', lambda res, g=gen: self._got(g, res), max_age=0.0 if force else 30.0,
                             query=query)

    def live_due(self) -> bool:
        return time.monotonic() - self._loaded_at >= LIVE_PLOT_S

    def _got(self, gen, result):
        if gen != self._req_gen:
            return                          # an older request (station or period changed meanwhile)
        self.result = result
        self.lines = self.model.plot_lines(result)
        self.draw()

    # ---------------------------------------------------------------- drawing
    def _style(self, ax, title):
        ax.set_facecolor(self.bg)
        ax.tick_params(colors=self.fg, labelsize=7)
        for spine in ax.spines.values():
            spine.set_color(self.grid_color)
        ax.grid(True, color=self.grid_color, linewidth=0.5, alpha=0.6)
        ax.set_title(title, color=self.fg, fontsize=8, loc='left', pad=2)

    def draw(self):
        panels = [p for p in self.model.visible_panels() if self._panel_has_data(p)]
        hidden = max(0, len(panels) - self._panels_that_fit())
        if hidden:
            panels = panels[:len(panels) - hidden]
        layout = (tuple(panels), self.model.station)
        views = self.toolbar.keep_view() if layout == self._layout else None
        self.fig.clear()
        if not panels:
            text = _tr('aprs_wx_no_station') if not self.model.station else (
                _tr('aprs_wx_no_data') if self.result is not None else _tr('aprs_wx_loading'))
            ax = self.fig.add_subplot(1, 1, 1)
            self._style(ax, '')
            ax.set_xticks([])
            ax.set_yticks([])
            ax.text(0.5, 0.5, text, ha='center', va='center', color=self.fg, transform=ax.transAxes)
            self.stats_var.set('')
            self.canvas.draw_idle()
            self._layout = None
            return
        axes = self.fig.subplots(len(panels), 1, sharex=True, squeeze=False)[:, 0]
        stats = []
        for ax, panel in zip(axes, panels):
            stats += self._draw_panel(ax, panel)
        locator = mdates.AutoDateLocator()
        axes[-1].xaxis.set_major_locator(locator)
        axes[-1].xaxis.set_major_formatter(mdates.ConciseDateFormatter(locator))
        start, end = self.model.plot_span(time.time())
        axes[-1].set_xlim(mdates.date2num(_dt(start)), mdates.date2num(_dt(end)))
        self._adjust_margins(len(panels))
        if hidden:
            stats.insert(0, _tr('aprs_wx_hidden').format(n=hidden))
        self.stats_var.set('   '.join(stats))
        if views is not None:
            self.toolbar.reset(views)
        else:
            self.toolbar.update()
        self._layout = layout
        self.canvas.draw_idle()

    def _canvas_size(self):
        widget = self.canvas.get_tk_widget()
        width, height = widget.winfo_width(), widget.winfo_height()
        if width < 10 or height < 10:           # not mapped yet: the figure size
            width, height = (int(v) for v in self.fig.get_size_inches() * self.fig.dpi)
        return max(width, 1), max(height, 1)

    def _panels_that_fit(self):
        """ GUI>APRS-6 #3: a small window shows fewer (readable) graphs instead of squeezing all """
        _width, height = self._canvas_size()
        usable = height - MARGIN_PX['top'] - MARGIN_PX['bottom']
        return max(1, usable // MIN_PANEL_PX)

    def _adjust_margins(self, n_panels):
        """ margins in pixels, so ticks, titles and the date offset stay visible at any window size """
        width, height = self._canvas_size()
        left = min(0.3, MARGIN_PX['left'] / width)
        right = max(0.7, 1 - MARGIN_PX['right'] / width)
        bottom = min(0.4, MARGIN_PX['bottom'] / height)
        top = max(bottom + 0.1, 1 - MARGIN_PX['top'] / height)
        per_panel = max(1.0, (top - bottom) * height / max(1, n_panels))
        hspace = min(0.6, 22 / per_panel)       # room for the title of the next panel
        self.fig.subplots_adjust(left=left, right=right, top=top, bottom=bottom, hspace=hspace)

    def _resized(self, _event=None):
        """ FigureCanvasTkAgg resizes the figure itself; the layout (panel count, margins) follows """
        if self._disposed:
            return
        if self._resize_id is not None:
            try:
                self.after_cancel(self._resize_id)
            except tk.TclError:
                pass
        self._resize_id = self.after(150, self._resize_done)

    def _resize_done(self):
        self._resize_id = None
        self.draw()

    def _panel_has_data(self, panel):
        keys = {'temp': ('wx_temp',), 'pressure': ('wx_pressure',), 'wind': ('wx_wind', 'wx_gust', 'wx_wind_dir'),
                'rain': ('wx_rain_1h', 'wx_rain_24h'), 'humidity': ('wx_humidity',), 'lum': ('wx_lum',)}[panel]
        return any(k in self.lines for k in keys) or (not self.lines and bool(self.model.station))

    def _plot(self, ax, mid, color_key, label, **kw):
        line = self.lines.get(mid)
        if not line:
            return None
        kw.setdefault('linewidth', 1.2)
        kw.setdefault('marker', '.')
        kw.setdefault('markersize', 2.5)
        ax.plot(line[0], line[1], color=self._color(color_key), label=label, **kw)
        return line

    def _stat_text(self, label, line, unit):
        st = self.model.stats(line) if line else None
        if not st:
            return []
        return [f'{label}: {st[0]:.1f}…{st[1]:.1f} Ø {st[2]:.1f} {unit}'.rstrip()]

    def _draw_panel(self, ax, panel):
        unit = self.model.unit_label(panel)
        out = []
        if panel == 'temp':
            self._style(ax, f'{_tr("stat_m_wx_temp")} {unit}')
            line = self._plot(ax, 'wx_temp', 'temp', _tr('stat_m_wx_temp'))
            out += self._stat_text(_tr('aprs_wx_g_temp'), line, unit)
            if 'dewpoint' in self.model.graphs:
                self._plot(ax, 'dewpoint', 'dewpoint', _tr('aprs_wx_g_dewpoint'), linestyle='--', marker='')
                self._legend(ax)
        elif panel == 'pressure':
            self._style(ax, f'{_tr("stat_m_wx_pressure")} {unit}')
            line = self._plot(ax, 'wx_pressure', 'pressure', _tr('stat_m_wx_pressure'))
            ax.ticklabel_format(axis='y', useOffset=False, style='plain')
            out += self._stat_text(_tr('aprs_wx_g_pressure'), line, unit)
        elif panel == 'wind':
            self._style(ax, f'{_tr("stat_m_wx_wind")} / {_tr("stat_m_wx_gust")} {unit} · '
                            f'{_tr("stat_m_wx_wind_dir")}')
            line = self._plot(ax, 'wx_wind', 'wind', _tr('stat_m_wx_wind'))
            self._plot(ax, 'wx_gust', 'gust', _tr('stat_m_wx_gust'), linestyle='', marker='.', markersize=4)
            direction = self.lines.get('wx_wind_dir')
            if direction:
                ax2 = ax.twinx()
                ax2.scatter(direction[0], direction[1], s=4, color=self._color('wind_dir'),
                            label=_tr('stat_m_wx_wind_dir'))
                ax2.set_ylim(0, 360)
                ax2.set_yticks([0, 90, 180, 270, 360])
                ax2.set_yticklabels(['N', 'E', 'S', 'W', 'N'])
                ax2.tick_params(colors=self.fg, labelsize=7)
                for spine in ax2.spines.values():           # GUI>APRS-6 #4: dark theme frame
                    spine.set_color(self.grid_color)
            ax.set_ylim(bottom=0)
            self._legend(ax)
            out += self._stat_text(_tr('aprs_wx_g_wind'), line, unit)
            out += self._stat_text(_tr('stat_m_wx_gust'), self.lines.get('wx_gust'), unit)
        elif panel == 'rain':
            self._style(ax, f'{_tr("stat_m_wx_rain_1h")} / {_tr("stat_m_wx_rain_24h")} {unit}')
            self._draw_rain(ax)
            ax.set_ylim(bottom=0)
            self._legend(ax)
            line = self.lines.get('wx_rain_24h')
            st = self.model.stats(line) if line else None
            if st:
                out.append(f'{_tr("stat_m_wx_rain_24h")}: max {st[1]:.1f} {unit}')
        elif panel == 'humidity':
            self._style(ax, f'{_tr("stat_m_wx_humidity")} %')
            line = self._plot(ax, 'wx_humidity', 'humidity', _tr('stat_m_wx_humidity'))
            ax.set_ylim(0, 100)
            out += self._stat_text(_tr('aprs_wx_g_humidity'), line, '%')
        elif panel == 'lum':
            self._style(ax, f'{_tr("stat_m_wx_lum")}')
            line = self._plot(ax, 'wx_lum', 'lum', _tr('stat_m_wx_lum'))
            ax.set_ylim(bottom=0)
            out += self._stat_text(_tr('aprs_wx_g_lum'), line, 'W/m²')
        return out

    def _draw_rain(self, ax):
        line = self.lines.get('wx_rain_1h')
        resolution = self.result.resolution if self.result is not None else 'minute'
        if line:
            if resolution in ('hour', 'day'):
                width = 1.0 / 24 if resolution == 'hour' else 1.0
                ys = [0.0 if math.isnan(y) else y for y in line[1]]
                ax.bar(line[0], ys, width=width * 0.8, align='edge', color=self._color('rain'),
                       label=_tr('stat_m_wx_rain_1h'))
            else:
                ax.plot(line[0], line[1], drawstyle='steps-post', color=self._color('rain'), linewidth=1.2,
                        label=_tr('stat_m_wx_rain_1h'))
        self._plot(ax, 'wx_rain_24h', 'rain_24h', _tr('stat_m_wx_rain_24h'), linestyle='--', marker='')

    def _legend(self, ax):
        handles, labels = ax.get_legend_handles_labels()
        if len(handles) > 1:
            legend = ax.legend(fontsize=7, loc='upper left', framealpha=0.6)
            legend.get_frame().set_facecolor(self.bg)
            for text in legend.get_texts():
                text.set_color(self.fg)

    def dispose(self):
        self._disposed = True
        if self._resize_id is not None:
            try:
                self.after_cancel(self._resize_id)
            except tk.TclError:
                pass
            self._resize_id = None
        idle = getattr(self.canvas, '_idle_draw_id', None)      # pending draw_idle of matplotlib's TkAgg
        if idle:
            try:
                self.canvas.get_tk_widget().after_cancel(idle)
            except tk.TclError:
                pass
            self.canvas._idle_draw_id = None
        self.fig.clear()
        try:
            self.canvas.get_tk_widget().destroy()
        except tk.TclError:
            pass


def _dt(epoch):
    from datetime import datetime
    return datetime.fromtimestamp(epoch)


class WXGraphWin(tk.Toplevel):
    """ graphs of one station in a window of their own (F1, row menu 'in new window') """

    def __init__(self, master, hub, call: str, cfg: dict):
        super().__init__(master)
        self.title(f'{_tr("aprs_wx_title")} – {call}')
        self.geometry('900x620')
        self.minsize(560, 380)
        self._on_close = None
        self.model = WXViewModel(cfg)
        self.model.station = call
        self.client = stats_client(self, hub)
        self.graph = WXGraphFrame(self, self.model, self.client)
        self.graph.pack(fill=tk.BOTH, expand=True)
        self.graph.set_info({'call': call})
        self.protocol('WM_DELETE_WINDOW', self.destroy_win)
        self.graph.load()

    def destroy_win(self):
        self.client.stop()
        self.graph.dispose()
        if self._on_close:
            self._on_close(self)
        self.destroy()


class WXWin(tk.Toplevel):
    def __init__(self, root_win, hub=None):
        tk.Toplevel.__init__(self, master=root_win.main_win)
        self._root_win = root_win
        self._facade = ui_access.has_query('stats.cached')
        if hub is None and not self._facade:
            core = root_win.get_PH_mainGUI()        # direct path until R54 (stats_client)
            if hasattr(core, 'get_statistics'):
                hub = core.get_statistics()
        self._hub = hub
        self.model = WXViewModel(load_wx_gui_cfg(self))
        self.client = stats_client(self, hub)
        self.table = None
        self._last_of_station = None
        self._graph_wins = []
        self._refresh_id = None
        self.title(_tr('aprs_wx_title'))
        try:
            self.geometry(f'1150x760+{root_win.main_win.winfo_x()}+{root_win.main_win.winfo_y()}')
        except tk.TclError:
            self.geometry('1150x760')
        self.protocol('WM_DELETE_WINDOW', self._close)
        self.minsize(760, 540)          # GUI>APRS-6 #3: controls and at least two graphs stay usable
        self._wait_ids = set()
        try:
            self.iconphoto(False, tk.PhotoImage(file=bundled('popt.png')))
        except Exception as ex:   # noqa: BLE001 - icon is optional
            logger.debug(ex)
        self._build()
        root_win.toplevel_manager.wx_window = self
        self.refresh_list()
        self._schedule_refresh()

    # ---------------------------------------------------------------- layout
    def _build(self):
        top = ttk.Frame(self)
        top.pack(side=tk.TOP, fill=tk.X, padx=4, pady=2)
        ttk.Label(top, text=_tr('aprs_wx_list_period')).pack(side=tk.LEFT)
        self.list_period_var = tk.StringVar(self, value=self.model.list_period)
        box = ttk.Combobox(top, textvariable=self.list_period_var, state='readonly', width=6,
                           values=LIST_PERIODS)
        box.pack(side=tk.LEFT, padx=(2, 10))
        box.bind('<<ComboboxSelected>>', self._list_period_changed)
        ttk.Label(top, text=_tr('aprs_wx_search')).pack(side=tk.LEFT)
        self.search_var = tk.StringVar(self, value='')
        entry = ttk.Entry(top, textvariable=self.search_var, width=12)
        entry.pack(side=tk.LEFT, padx=(2, 10))
        self.search_var.trace_add('write', lambda *_a: self._filter_changed())
        self.source_var = tk.StringVar(self, value=self.model.source)
        for src in SOURCES:
            ttk.Radiobutton(top, text=_tr(f'aprs_wx_src_{src}'), value=src, variable=self.source_var,
                            command=self._filter_changed).pack(side=tk.LEFT)
        self.count_var = tk.StringVar(self, value='')
        ttk.Label(top, textvariable=self.count_var).pack(side=tk.RIGHT)

        self.paned = ttk.PanedWindow(self, orient=tk.VERTICAL)
        self.paned.pack(fill=tk.BOTH, expand=True)
        cols = []
        for cid, key, unit, width, anchor in LIST_COLUMNS:
            head = _tr(key)
            unit_text = self.model.header(unit)
            cols.append((cid, f'{head} {unit_text}'.strip(), width, anchor))
        self.tree = SortableTree(self.paned, cols, height=4, translate=False)
        self.tree.tree.bind('<<TreeviewSelect>>', self._selected)
        self.tree.row_menu([
            ('action', _tr('aprs_wx_m_new_win'), self._open_new_window),
            ('action', _tr('aprs_wx_m_csv'), self._export_csv),
            ('sep',),
            ('copy_rows', 'rm_copy_rows'),
        ])      # R47 (N5): no delete in the row menu; it is in the 'Data' menu for the selected station
        self.graph = WXGraphFrame(self.paned, self.model, self.client, on_cfg_changed=self._save_cfg)
        self.paned.add(self.tree, weight=1)
        self.paned.add(self.graph, weight=6)
        self.paned.bind('<Map>', self._restore_sash, add='+')
        self.paned.bind('<Configure>', lambda _e: self._set_sash(self.model.sash), add='+')
        menubar = tk.Menu(self, tearoff=False)
        self.config(menu=menubar)
        data_menu = tk.Menu(menubar, tearoff=False)
        data_menu.add_command(label=_tr('aprs_wx_keep_days') + ' …', command=self._ask_keep_days)
        data_menu.add_separator()
        data_menu.add_command(label=_tr('aprs_wx_m_delete'), command=self._delete_selected_station)
        data_menu.add_command(label=_tr('del_all'), command=self._delete_all)
        menubar.add_cascade(label=_tr('data'), menu=data_menu, underline=0)

    def _restore_sash(self, _event=None):
        self.paned.unbind('<Map>')
        self.after_idle(lambda: self._set_sash(self.model.sash))

    def _set_sash(self, ratio):
        try:
            total = self.paned.winfo_height()
            if total > 50:
                # GUI>APRS-6 #3: in a small window the list gives up its room first
                pos = min(int(total * ratio), max(60, total - MIN_GRAPH_AREA_PX))
                if self.paned.sashpos(0) != pos:
                    self.paned.sashpos(0, pos)
        except tk.TclError:
            pass

    # ---------------------------------------------------------------- list
    def refresh_list(self, force=False):
        self.client.request('table', self._got_table, max_age=0.0 if force else 30.0,
                            **self.model.list_request(time.time()))

    def update_tree_data(self):
        """ called by the ToplevelManager (5 s tasker) when new WX packets arrived """
        self.refresh_list(force=True)

    def _schedule_refresh(self):
        self._refresh_id = self.after(REFRESH_MS, self._refresh_tick)

    def _refresh_tick(self):
        self.refresh_list(force=True)
        self._schedule_refresh()

    def _got_table(self, table):
        self.table = table
        rows = self.model.list_rows(table)
        self.tree.set_rows(rows)
        total = len(table.rows) if table is not None else 0
        self.count_var.set(_tr('aprs_wx_count').format(len(rows), total))
        call = self.model.station
        if not call:
            return
        row = self.model.station_row(table, call)
        self.graph.set_info(self.model.station_info(row, time.time()))
        last = row[1] if row is not None else None
        if last != self._last_of_station and self.graph.live_due():
            self._last_of_station = last
            self.graph.load(force=True)           # live: new packet of the shown station

    def _list_period_changed(self, _event=None):
        self.model.list_period = self.list_period_var.get()
        self._save_cfg()
        self.refresh_list(force=True)

    def _filter_changed(self):
        self.model.search = self.search_var.get().strip()
        self.model.source = self.source_var.get()
        self._save_cfg()
        if self.table is not None:
            self._got_table(self.table)

    def _selected(self, _event=None):
        call = self.tree.selected()
        if not call or call == self.model.station:
            return
        self.model.station = call
        row = self.model.station_row(self.table, call)
        self._last_of_station = row[1] if row is not None else None
        self.graph.set_info(self.model.station_info(row, time.time()))
        self.graph.result, self.graph.lines = None, {}
        self.graph.draw()
        self.graph.load()

    # ---------------------------------------------------------------- row menu
    def _open_new_window(self, iid):
        win = WXGraphWin(self, self._hub, iid, self.model.to_cfg())
        win._on_close = self._graph_win_closed
        self._graph_wins.append(win)

    def _graph_win_closed(self, win):
        if win in self._graph_wins:
            self._graph_wins.remove(win)

    def stats_ready(self, kind: str, provider: str = PROVIDER):
        """ event stats_ready (Fern-GUI S2): the waiting statistics requests of this window and its graph windows """
        for client in [self.client] + [w.client for w in self._graph_wins]:
            fnc = getattr(client, 'stats_ready', None)
            if callable(fnc):
                fnc(kind, provider)

    def _export_csv(self, iid):
        query = self.model.series_query(time.time(), iid)
        path = filedialog.asksaveasfilename(parent=self, defaultextension='.csv',
                                            initialfile=f'popt_wx_{iid}.csv',
                                            filetypes=[('CSV', '*.csv')])
        if not path or query is None:
            return
        if ui_access.has_query('aprs.wx_export'):
            self._export_over_facade(path, iid, query)
            return
        if self._hub is None:
            return
        hub = self._hub

        def produce():                      # direct path until R54: DB in the thread
            data = hub.series(PROVIDER, query)
            buf = io.StringIO()
            hub.export_csv(buf, data)
            return buf.getvalue()
        self._write_export(path, produce)

    def _export_over_facade(self, path, iid, query):
        """ Fern-GUI S2 (KOORDINATION>APRS-48): the core makes the CSV (slow query aprs.wx_export, pages of
        EXPORT_PAGE_ROWS rows, each answer below the result limit), the window writes the file the user chose """
        parts = []
        query_then = getattr(ui_access, 'core_query_then', None)     # DEV-GUI's helper (R54)

        def failed(error):
            logger.error(f'APRS-WX: CSV export failed: {error}')
            try:
                messagebox.showerror(_tr('aprs_wx_title'), _tr('aprs_wx_csv_failed').format(error), parent=self)
            except tk.TclError:
                pass                        # window closed meanwhile

        def ask(offset):
            sent = query_then(aprs_ui.main_gui(self), 'aprs.wx_export', lambda ok, error, result: got(
                offset, ok, error, result), call=iid, start=float(query.start), end=float(query.end),
                resolution=str(query.resolution), offset=offset, limit=EXPORT_PAGE_ROWS) if callable(query_then) else 0
            if not sent:
                failed('no core connection')

        def got(offset, ok, error, result):
            if not ok or not isinstance(result, dict):
                failed(error or 'no answer')
                return
            parts.append(str(result.get('csv') or ''))
            rows = int(result.get('rows') or 0)
            if rows and offset + rows < int(result.get('total') or 0):
                ask(offset + rows)
                return
            self._write_export(path, lambda: ''.join(parts))
        ask(0)

    def _write_export(self, path, produce):
        """ produce() -> the CSV text; it and the file run in a thread of their own, never in the Tk thread """
        done = queue.SimpleQueue()

        def job():
            try:
                text = produce()
                with open(path, 'w', newline='', encoding='utf-8') as file:
                    file.write(text)
            except Exception as ex:   # noqa: BLE001 - report, the window stays usable
                logger.error(f'APRS-WX: CSV export failed: {ex}')
                done.put(str(ex) or ex.__class__.__name__)
                return
            done.put('')

        def wait():                         # Fehlerjagd r42: the user sees a failed export (Tk thread)
            self._wait_ids.discard(getattr(wait, 'after_id', None))
            try:
                error = done.get_nowait()
            except queue.Empty:
                wait.after_id = self.after(POLL_MS, wait)
                self._wait_ids.add(wait.after_id)
                return
            if error:
                messagebox.showerror(_tr('aprs_wx_title'), _tr('aprs_wx_csv_failed').format(error), parent=self)
        threading.Thread(target=job, name='APRS-WX-CSV', daemon=True).start()
        wait.after_id = self.after(POLL_MS, wait)
        self._wait_ids.add(wait.after_id)

    def _run_delete(self, name, **args):
        """ Fern-GUI S2: a delete command of ax25aprs/aprs_ui_port.py (admin, the core's worker thread); the list is
        reloaded when it is done """
        def done(ok, error):
            if not ok:
                logger.error(f'APRS-WX: {name} failed: {error}')
            try:
                if self.winfo_exists():
                    self.refresh_list(force=True)
            except tk.TclError:
                pass                        # window closed meanwhile
        if not aprs_ui.call_then(self, name, done, **args):
            logger.error(f'APRS-WX: {name} not sent (no core connection or refused)')

    def _ask_keep_days(self):
        """ F2: retention of the WX packets (aprs_ais 'aprs_wx_keep_days'); deleting runs in the nightly job """
        days = ask_integer(_tr('aprs_wx_title'), _tr('aprs_wx_keep_days'), parent=self,
                           initialvalue=wx_keep_days(aprs_ui.cfg(self).get_CFG_aprs_ais() or {}),
                           minvalue=0, maxvalue=36500)
        if days is not None:
            set_wx_keep_days(self, days)

    def _delete_selected_station(self):
        sel = self.tree.tree.selection()
        if sel:
            self._delete_station(sel[0])

    def _delete_station(self, iid):
        if not messagebox.askokcancel(title=_tr('msg_box_delete_data'),
                                      message=_tr('aprs_wx_del_station').format(iid), parent=self):
            return
        if self.model.station == iid:
            self.model.station = ''
            self.graph.set_info({})
            self.graph.result, self.graph.lines = None, {}
            self.graph.draw()
        self._run_delete('aprs.wx_delete_call', call=iid)

    def _delete_all(self):
        if messagebox.askokcancel(title=_tr('msg_box_delete_data'), message=_tr('msg_box_delete_data_msg'),
                                  parent=self):
            self._run_delete('aprs.wx_delete_all')

    # ---------------------------------------------------------------- close
    def _save_cfg(self):
        try:
            total = self.paned.winfo_height()
            cap = max(60, total - MIN_GRAPH_AREA_PX)
            pos = self.paned.sashpos(0)
            # a sash held at the small-window cap keeps the user's own share
            if total > 50 and not (pos >= cap - 2 and cap < int(total * self.model.sash)):
                self.model.sash = pos / total
        except tk.TclError:
            pass
        save_wx_gui_cfg(self.model.to_cfg(), self)

    def destroy_win(self):
        self._close()

    def _close(self):
        self._save_cfg()
        if self._refresh_id is not None:
            try:
                self.after_cancel(self._refresh_id)
            except tk.TclError:
                pass
        self.client.stop()
        for wait_id in list(self._wait_ids):        # pending _run_db wait timers
            try:
                self.after_cancel(wait_id)
            except tk.TclError:
                pass
        self._wait_ids.clear()
        for win in list(self._graph_wins):
            try:
                win.destroy_win()
            except tk.TclError:
                pass
        self.graph.dispose()
        self._root_win.toplevel_manager.wx_window = None
        self.destroy()
