"""
    PoPT - main window side frame: live load of the radio ports, last 10 minutes (PRIO 30, DEV-Statistik).

    Data (Fern-GUI S2): the query mh_bandwidth -> {generation, ports: {port_id: load % per 10 s, oldest first}}
    (MH.get_bandwidth_all in the core: PortStatistic, memory, 10 s buckets) and the snapshot ports (name, radio).
    Ports without a radio channel (AXIP, Telnet) are left out.

    Look like the statistics window (gui/plots/statistic/panels.ChartPanel): theme colours, grid, palette,
    "now" on the right, y axis in steps 10/25/50/100 %. The legend names each port with its mean over the
    10 minutes; a click on a legend entry hides/shows the port, a click into the chart opens the statistics
    window at Ports > Load.

    Drawn only when the tab is on screen and the data changed (generation), with draw_idle; matplotlib Figure
    without pyplot (no global figure manager). Tk thread only (GUI tasker every 5 s).

    B29 (gap audit, SKIZZE_BW_PLOT): the ports switched off in the legend stay switched off after a restart
    (gui_main_parm gui_cfg_bw_plot_hidden, saved with the main window's GUI values; a port missing for a while keeps
    its choice); destroy() frees the figure (axes, lines, legend) and its canvas.
"""
import tkinter as tk
from tkinter import ttk

from matplotlib.figure import Figure

from cfg.popt_config import POPT_CFG
from fnc.str_fnc import get_strTab
from gui import FigureCanvasTkAgg
from gui.guiMain.ui_access import core_query, snapshot
from gui.plots.statistic.panels import _Themed

BW_BUCKET_SEC = 10
BW_BUCKETS = 60
NO_RADIO_TYPES = ('AXIP', 'TELNET')         # load in % of a baud rate makes no sense there
Y_STEPS = (10.0, 25.0, 50.0, 100.0)
HIDDEN_KEY = 'gui_cfg_bw_plot_hidden'      # B29: port ids switched off in the legend (gui_main_parm)
X_MINUTES = [-(BW_BUCKETS - 1 - i) * BW_BUCKET_SEC / 60.0 for i in range(BW_BUCKETS)]     # -9.8 .. 0


def y_top(values) -> float:
    """ smallest step above the highest value (some room above the peak) """
    peak = max(values, default=0.0)
    for step in Y_STEPS:
        if peak <= step * 0.9:
            return step
    return Y_STEPS[-1]


def radio_ports(rows: dict) -> dict:
    """ {port_id: (name, baud)} of the ports with a radio channel, from the rows of the snapshot ports """
    out = {}
    for port_id, row in sorted((int(k), v) for k, v in (rows or {}).items()):
        if not row.get('radio'):
            continue
        out[port_id] = (str(row.get('name', '') or f'Port {port_id}'), int(row.get('baud', 1200) or 1200))
    return out


def saved_hidden(gui_cfg) -> set:
    """ B29: the saved hidden port ids (ints); anything else in the value is left out """
    out = set()
    for value in (gui_cfg or {}).get(HIDDEN_KEY) or ():
        try:
            out.add(int(value))
        except (TypeError, ValueError):
            continue
    return out


class BwPlotFrame(ttk.Frame, _Themed):
    def __init__(self, gui_root_cl, parent):
        super().__init__(parent)
        self._gui_root = gui_root_cl
        self._tr = lambda key: get_strTab(key, POPT_CFG.get_guiCFG_language())
        self._ports = {}            # port_id -> (name, baud) of the last drawing
        self._lines = {}            # port_id -> Line2D
        self._hidden = saved_hidden(POPT_CFG.load_guiPARM_main())      # port ids switched off in the legend
        self._legend_map = {}       # legend artist -> port id
        self._gen = None            # data generation of the last drawing
        self._data = {}
        self._theme()
        self.fig = Figure(figsize=(3.2, 2.0), dpi=90)
        self.canvas = FigureCanvasTkAgg(self.fig, master=self)
        self.canvas.get_tk_widget().configure(highlightthickness=0, borderwidth=0)
        self.canvas.get_tk_widget().pack(fill=tk.BOTH, expand=True)
        self.canvas.mpl_connect('pick_event', self._picked)
        self.canvas.mpl_connect('button_press_event', self._clicked)
        self.bind('<Map>', lambda _e: self.update_bw_mon(), add='+')         # tab back on screen: catch up
        self.bind('<<ThemeChanged>>', lambda _e: self._rebuild(), add='+')
        self._rebuild()

    # ------------------------------------------------------------------ build
    def _rebuild(self):
        """ axes, colours and lines anew (start, theme change, other ports) """
        self._theme()
        self.fig.clear()
        self.fig.set_facecolor(self.bg)
        self.canvas.get_tk_widget().configure(background=self.bg)
        ax = self.ax = self.fig.add_subplot(111)
        ax.set_facecolor(self.bg)
        ax.tick_params(colors=self.fg, labelsize=7)
        for spine in ax.spines.values():
            spine.set_color(self.grid_color)
        ax.grid(True, color=self.grid_color, linewidth=0.5, alpha=0.6)
        ax.set_xlim(X_MINUTES[0], 0)
        ax.set_xticks([-10, -8, -6, -4, -2, 0])
        ax.set_xticklabels(['-10', '-8', '-6', '-4', '-2', self._tr('stat_bw_now')])
        ax.set_ylim(0, Y_STEPS[0])
        ax.set_ylabel(self._tr('occup'), color=self.fg, fontsize=7)
        self._lines = {}
        for idx, (port_id, (name, _baud)) in enumerate(self._ports.items()):
            line, = ax.plot(X_MINUTES, [0.0] * BW_BUCKETS, color=self.colors[idx % len(self.colors)],
                            linewidth=1.2, label=name)
            line.set_visible(port_id not in self._hidden)
            self._lines[port_id] = line
        self._gen = None
        try:
            self.fig.tight_layout(pad=0.4)
        except (ValueError, RuntimeError):
            pass
        if self._lines:
            self.fig.subplots_adjust(top=0.86)      # room for the legend above the chart
        self._fill(force=True)

    def _legend(self):
        self._legend_map = {}
        if not self._lines:
            return
        handles = list(self._lines.values())
        labels = []
        for port_id, line in self._lines.items():
            vals = self._data.get(port_id) or []
            mean = sum(vals) / len(vals) if vals else 0.0
            labels.append(f'{self._ports[port_id][0]} {mean:.0f} %')
        legend = self.ax.legend(handles, labels, fontsize=7, loc='lower left', bbox_to_anchor=(0.0, 1.0),
                                ncol=min(3, len(handles)), frameon=False, handlelength=1.2, borderaxespad=0.2)
        for text, handle, port_id in zip(legend.get_texts(), legend.legend_handles
                                         if hasattr(legend, 'legend_handles') else legend.legendHandles,
                                         self._lines):
            off = port_id in self._hidden
            text.set_color(self.grid_color if off else self.fg)
            for artist in (text, handle):
                artist.set_picker(True)
                self._legend_map[artist] = port_id
            handle.set_alpha(0.3 if off else 1.0)

    def hidden_ports(self) -> list:
        """ B29: for gui_cfg_bw_plot_hidden (PoPT_GUI_Main.save_GUIvars) """
        return sorted(self._hidden)

    def destroy(self):
        """ B29: free the figure and its canvas with the frame (axes, lines and legend hold the data) """
        self._lines, self._legend_map, self._data = {}, {}, {}
        try:
            self.fig.clear()
            self.canvas.get_tk_widget().destroy()
        except (tk.TclError, AttributeError):     # already gone with the parent
            pass
        self.canvas = self.fig = self.ax = None
        super().destroy()

    # ------------------------------------------------------------------ data
    def is_on_screen(self) -> bool:
        try:
            return bool(self.winfo_viewable()) and self.winfo_toplevel().state() != 'iconic'
        except tk.TclError:
            return False

    def update_bw_mon(self):
        """ GUI tasker (5 s, Tk thread): redraw when on screen and the data changed """
        if not self.is_on_screen():
            return
        ports = radio_ports(snapshot(self._gui_root, 'ports'))
        if ports != self._ports:
            self._ports = ports         # B29: _hidden keeps the ids of ports missing now (saved choice)
            self._rebuild()
            return
        self._fill()

    def _read(self):
        """ (generation, {port_id: loads}) or None (refused, no answer: keep the old picture) """
        got = core_query(self._gui_root, 'mh_bandwidth')
        if not isinstance(got, dict):
            return None
        return got.get('generation'), {int(k): list(v) for k, v in (got.get('ports') or {}).items()}

    def _fill(self, force=False):
        if not self._ports:
            self._data = {}
            self.canvas.draw_idle()
            return
        got = self._read()
        if got is None:
            return
        gen, data = got
        if not force and gen is not None and gen == self._gen:
            return
        self._gen, self._data = gen, data
        shown = []
        for port_id, line in self._lines.items():
            vals = data.get(port_id) or [0.0] * BW_BUCKETS
            line.set_ydata(vals)
            if port_id not in self._hidden:
                shown.extend(vals)
        self.ax.set_ylim(0, y_top(shown))
        self._legend()
        self.canvas.draw_idle()

    # ------------------------------------------------------------------ mouse
    def _picked(self, event):
        port_id = self._legend_map.get(event.artist)
        if port_id is None:
            return
        self._hidden ^= {port_id}
        self._lines[port_id].set_visible(port_id not in self._hidden)
        self._fill(force=True)
        self._picked_now = True

    def _clicked(self, event):
        """ click into the chart (not on the legend): statistics window, Ports > Load """
        if getattr(self, '_picked_now', False):
            self._picked_now = False
            return
        if event.button != 1 or event.inaxes is not self.ax:
            return
        legend = self.ax.get_legend()
        if legend is not None and legend.contains(event)[0]:
            return
        self.open_statistics()

    def open_statistics(self):
        manager = getattr(self._gui_root, 'toplevel_manager', None)
        if manager is None:
            return
        manager.open_window('PortStat')
        win = getattr(manager, 'port_stat_win', None)
        model = getattr(win, 'model', None)
        if model is not None and model.select('ports', 'load'):
            model.set_period('1h')
