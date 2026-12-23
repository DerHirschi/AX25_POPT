"""
    PoPT - APRS monitor tab "Telemetry" (PRIO 37 T2, SKIZZE_APRS_TELEMETRIE §3.2). Receive and display only.

    Top: the telemetry stations of ax25aprs.aprs_telemetry.TelemetryStore (copies), right-click menu.
    Bottom: the analog channels of the chosen station as curves (converted with EQNS, names/units from
    PARM/UNIT, one panel per channel, each one can be switched off), the bits of the newest report as lamps
    (tooltip: the last states). refresh() is called by the monitor once a second while the tab is visible;
    it redraws only when something changed. The data model is telem_model (Tk-free).
"""
import time
import tkinter as tk
from datetime import datetime
from tkinter import ttk

import matplotlib.dates as mdates
from matplotlib.figure import Figure

from ax25aprs.aprs_telemetry import ANALOG_N
from cfg.popt_config import POPT_CFG
from fnc.str_fnc import get_strTab
from gui import FigureCanvasTkAgg
from gui.aprs.guiAPRS_Monitor import telem_model
from gui.guiToplevelBase import set_popt_icon
from gui.gui_classes.guiCL_tooltip import Tooltip
from gui.plots.compact_toolbar import CompactToolbar
from gui.routing.common import SortableTree, is_dark, palette, theme_background

COLUMNS = (('call', 'aprs_tel_c_call', 90), ('title', 'aprs_tel_c_title', 150), ('seq', 'aprs_tel_c_seq', 50),
           ('time', 'aprs_mon_c_time', 70), ('chan', 'aprs_tel_c_chan', 55), ('src', 'aprs_tel_c_src', 45))
CHANNEL_COLORS = ('static', 'up', 'wait', 'down', 'own')


def _tr(key):
    return get_strTab(key, POPT_CFG.get_guiCFG_language())


WINDOW_REFRESH_MS = 2000


class TelemFrame(ttk.Frame):
    """ get_store() -> TelemetryStore or None; on_filter_call(call) filters the monitor; on_show_map(call)
    shows the station on the monitor map (T2 rest, menu entry only when given) """

    def __init__(self, master, get_store, on_filter_call=None, on_show_map=None):
        super().__init__(master)
        self._get_store = get_store
        self._on_filter_call = on_filter_call
        self._on_show_map = on_show_map
        self.windows = []                       # T2 rest (Q5): own windows opened from here
        self.station = ''
        self.draw_count = 0                     # real redraws only (smoke: no redraw without a change)
        self._list_sig = None
        self._draw_sig = None
        self._theme()
        pw = ttk.PanedWindow(self, orient=tk.VERTICAL)
        pw.pack(fill=tk.BOTH, expand=True)
        # station list
        self.table = SortableTree(pw, [(key, _tr(title), width) for key, title, width in COLUMNS], height=5,
                                  translate=False)
        self.table.tree.bind('<<TreeviewSelect>>', self._selected, add='+')
        menu = [('action', _tr('aprs_tel_m_filter'), self.filter_call)]
        if on_show_map is not None:
            menu.append(('action', _tr('aprs_tel_m_map'), self.show_on_map))
        menu += [('action', _tr('aprs_tel_m_new_win'), self.open_window),
                 ('sep',),
                 ('copy', _tr('aprs_tel_m_copy_call'), 'call'),
                 ('action', _tr('aprs_tel_m_copy_raw'), self.copy_raw)]
        self.table.row_menu(menu)
        pw.add(self.table, weight=1)
        # graph part
        graph_f = ttk.Frame(pw)
        pw.add(graph_f, weight=3)
        self.info_var = tk.StringVar(self, value=_tr('aprs_tel_select'))
        ttk.Label(graph_f, textvariable=self.info_var, anchor=tk.W).pack(side=tk.TOP, fill=tk.X, padx=2)
        bar = ttk.Frame(graph_f)
        bar.pack(side=tk.TOP, fill=tk.X)
        ttk.Label(bar, text=_tr('aprs_ana_window')).pack(side=tk.LEFT, padx=(2, 4))
        self.period_var = tk.StringVar(self, value=telem_model.PERIOD_DEFAULT)
        for name, _sec in telem_model.PERIODS:
            ttk.Radiobutton(bar, text=_tr(f'aprs_tel_p_{name}'), value=name, variable=self.period_var,
                            command=self.redraw).pack(side=tk.LEFT)
        self.fig = Figure(figsize=(6, 3), dpi=90)
        self.fig.set_facecolor(self.bg)
        self.canvas = FigureCanvasTkAgg(self.fig, master=graph_f)
        self.canvas.get_tk_widget().configure(highlightthickness=0, borderwidth=0, background=self.bg)
        self.toolbar = CompactToolbar(self.canvas, bar, buttons=('home', 'back', 'pan', 'zoom', 'save'),
                                      save_name='popt_aprs_telemetry', tr=_tr)
        self.toolbar.pack(side=tk.RIGHT)
        # bits, channel check boxes
        self.bits_f = ttk.Frame(graph_f)
        self.bits_f.pack(side=tk.BOTTOM, fill=tk.X, padx=2)
        chan_f = ttk.Frame(graph_f)
        chan_f.pack(side=tk.BOTTOM, fill=tk.X, padx=2)
        self.chan_vars, self.chan_boxes = [], []
        for idx in range(ANALOG_N):
            var = tk.BooleanVar(self, value=True)
            box = ttk.Checkbutton(chan_f, text=f'A{idx + 1}', variable=var, command=self.redraw)
            box.pack(side=tk.LEFT, padx=2)
            self.chan_vars.append(var)
            self.chan_boxes.append(box)
        self.canvas.get_tk_widget().pack(side=tk.TOP, fill=tk.BOTH, expand=True)
        self.bit_labels = []
        self._layout = None
        self.refresh()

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

    # ---------------------------------------------------------------- data
    def _store(self):
        try:
            return self._get_store()
        except Exception:   # noqa: BLE001 - APRS core not there (yet)
            return None

    def refresh(self):
        store = self._store()
        stations = store.stations() if store is not None else []
        sig = tuple((s['call'], s['time'], s['count'], s['title']) for s in stations)
        if sig != self._list_sig:
            self._list_sig = sig
            self.table.set_rows(telem_model.station_rows(stations, store.reports if store else (lambda c: []),
                                                         _tr))
            if self.station and not self.table.tree.exists(self.station):
                self.station = ''
        self.redraw()

    def _selected(self, _event=None):
        sel = self.table.selected()
        if sel and sel != self.station:
            self.station = sel
            self._layout = None                 # new station: new view
            self._draw_sig = None
            self.redraw()

    def select(self, call: str):
        """ choose a station (tests, detail tab) """
        if self.table.tree.exists(call):
            self.table.tree.selection_set(call)
            self.table.tree.see(call)
            self._selected()

    def filter_call(self, call=None):
        call = call or self.station
        if call and self._on_filter_call:
            self._on_filter_call(call)

    def show_on_map(self, call=None):
        call = call or self.station
        if call and self._on_show_map:
            self._on_show_map(call)

    def raw_text(self, call=None) -> str:
        """ last report of the station in T# form ('' without one) """
        store = self._store()
        reports = store.reports(call or self.station) if store is not None and (call or self.station) else []
        return telem_model.raw_line(reports[-1]) if reports else ''

    def copy_raw(self, call=None):
        text = self.raw_text(call)
        if text:
            self.clipboard_clear()
            self.clipboard_append(text)

    def open_window(self, call=None):
        """ Q5: the station in a window of its own (same store, refreshes itself while open) """
        call = call or self.station
        self.windows = [w for w in self.windows if w.winfo_exists()]
        win = TelemWindow(self, self._get_store, call, on_filter_call=self._on_filter_call,
                          on_show_map=self._on_show_map)
        self.windows.append(win)
        return win

    # ---------------------------------------------------------------- drawing
    def redraw(self):
        store = self._store()
        if store is None or not self.station:
            self._draw_empty(_tr('aprs_tel_select') if store is not None else _tr('aprs_ana_no_data'))
            return
        reports = store.reports(self.station)
        defn = store.definition(self.station)
        period = self.period_var.get()
        visible = tuple(v.get() for v in self.chan_vars)
        last = reports[-1]['time'] if reports else None
        sig = (self.station, len(reports), last, period, visible, defn.get('time'))
        if sig == self._draw_sig:
            return
        self._draw_sig = sig
        for idx, (name, unit) in enumerate(telem_model.channel_names(defn)):
            self.chan_boxes[idx].configure(text=f'{name} {unit}'.rstrip())
        title = f"  „{defn['title']}“" if defn.get('title') else ''
        self.info_var.set(f'{self.station}{title}   ' + '   '.join(telem_model.latest_lines(reports, defn)))
        self._draw_bits(reports, defn)
        seconds = telem_model.period_seconds(period)
        since = None if seconds is None else time.time() - seconds
        series = [s for s in telem_model.channel_series(reports, defn, since) if visible[s[0]]]
        if not series:
            self._draw_empty(_tr('aprs_tel_no_values'), keep_info=True)
            return
        views = self.toolbar.keep_view() if self._layout == (self.station, len(series)) else None
        self.fig.clear()
        axes = self.fig.subplots(len(series), 1, sharex=True, squeeze=False)[:, 0]
        for ax, (idx, name, unit, times, values) in zip(axes, series):
            self._style(ax, f'{name} {unit}'.rstrip())
            color = self.palette.get(CHANNEL_COLORS[idx % len(CHANNEL_COLORS)], self.fg)
            ax.plot([datetime.fromtimestamp(t) for t in times], [float('nan') if v is None else v for v in values],
                    color=color, linewidth=1.2, marker='.', markersize=3)
        locator = mdates.AutoDateLocator()
        axes[-1].xaxis.set_major_locator(locator)
        axes[-1].xaxis.set_major_formatter(mdates.ConciseDateFormatter(locator))
        self.fig.subplots_adjust(left=0.1, right=0.98, top=0.95, bottom=0.1, hspace=0.45)
        if views is not None:
            self.toolbar.reset(views)
        else:
            self.toolbar.update()
        self._layout = (self.station, len(series))
        self.draw_count += 1
        self.canvas.draw_idle()

    def _style(self, ax, title):
        ax.set_facecolor(self.bg)
        ax.tick_params(colors=self.fg, labelsize=7)
        for spine in ax.spines.values():
            spine.set_color(self.grid_color)
        ax.grid(True, color=self.grid_color, linewidth=0.5, alpha=0.6)
        ax.set_title(title, color=self.fg, fontsize=8, loc='left', pad=2)

    def _draw_empty(self, text, keep_info=False):
        sig = ('empty', text, self.station)
        if sig == self._draw_sig:
            return
        self._draw_sig = sig
        if not keep_info:
            self.info_var.set(text)
            self._draw_bits([], None)
        self._layout = None
        self.fig.clear()
        ax = self.fig.add_subplot(1, 1, 1)
        self._style(ax, '')
        ax.set_xticks([])
        ax.set_yticks([])
        ax.text(0.5, 0.5, text, ha='center', va='center', color=self.fg, transform=ax.transAxes)
        self.draw_count += 1
        self.canvas.draw_idle()

    def _draw_bits(self, reports, defn):
        for label in self.bit_labels:
            label.destroy()
        self.bit_labels = []
        lamps = telem_model.bit_lamps(reports, defn)
        if not lamps:
            return
        head = ttk.Label(self.bits_f, text=_tr('aprs_tel_bits'))
        head.pack(side=tk.LEFT, padx=(0, 4))
        self.bit_labels.append(head)
        on, off = self.palette.get('up', self.fg), self.palette.get('off', self.fg)
        for idx, (name, active, label) in enumerate(lamps):
            text = f"{'●' if active else '○'} {name}"
            lamp = tk.Label(self.bits_f, text=text, foreground=on if active else off, background=self.bg)
            lamp.pack(side=tk.LEFT, padx=3)
            history = telem_model.bit_history(reports, defn, idx)
            Tooltip(lamp, f'{name} {label}'.rstrip() + f'\n{history}')
            self.bit_labels.append(lamp)

    def destroy(self):
        # a pending draw_idle of matplotlib's TkAgg ran after the window was closed: 'invalid command name
        # ...idle_draw' on stderr (logscan r42); cancel it like guiAPRS_wx_win.dispose
        idle = getattr(self.canvas, '_idle_draw_id', None)
        if idle:
            try:
                self.canvas.get_tk_widget().after_cancel(idle)
            except tk.TclError:
                pass        # Tk already shut down: nothing left to cancel
            self.canvas._idle_draw_id = None
        super().destroy()

    def content(self) -> dict:
        """ what is shown (tests) """
        return {'rows': list(self.table.tree.get_children('')), 'info': self.info_var.get(),
                'bits': [lbl.cget('text') for lbl in self.bit_labels[1:]],
                'panels': [ax.get_title(loc='left') for ax in self.fig.axes],
                'channels': [box.cget('text') for box in self.chan_boxes]}


class TelemWindow(tk.Toplevel):
    """ T2 rest (user decision Q5: tab with 'in a new window'): one TelemFrame in a window of its own, refreshed
    every WINDOW_REFRESH_MS while it is open (the monitor tab only refreshes while visible) """

    def __init__(self, master, get_store, call='', on_filter_call=None, on_show_map=None):
        super().__init__(master)
        self.title(f"{_tr('aprs_mon_tab_telemetry')} {call}".strip())
        self.geometry('760x560')
        set_popt_icon(self)
        self.frame = TelemFrame(self, get_store, on_filter_call=on_filter_call, on_show_map=on_show_map)
        self.frame.pack(fill=tk.BOTH, expand=True)
        self._after = None
        if call:
            self.frame.select(call)
        self.protocol('WM_DELETE_WINDOW', self.destroy)
        self._tick()

    def _tick(self):
        self.frame.refresh()
        self._after = self.after(WINDOW_REFRESH_MS, self._tick)

    def destroy(self):
        if self._after is not None:
            try:
                self.after_cancel(self._after)
            except tk.TclError:
                pass        # window already gone (Tk shutdown): nothing left to cancel
            self._after = None
        super().destroy()
