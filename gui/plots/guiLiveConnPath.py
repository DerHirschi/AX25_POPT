"""
Side frame tab Pacman: the live connect paths around the channel - a view of the core's live edges (PRIO 101 a,
doc/protokolle/NETZ_LAGEBILD.md §4.6). The core learns the paths (D4) and keeps each channel's running path (D1);
the tab draws what gui/plots/pacman_store.view chooses. The edge list comes over query_async when its snapshot
version changed, so the Tk thread waits for nothing; the running path from the snapshot channels the main window
reads every round anyway.
"""
import logging
import time
import tkinter as tk
from collections.abc import Mapping
from tkinter import ttk
from typing import Optional

import networkx as nx
from matplotlib.figure import Figure

from gui import FigureCanvasTkAgg as FIGc

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger
from cfg.popt_config import POPT_CFG
from fnc.str_fnc import get_strTab
from gui.guiMain.ask_again import AskAgain, after_again
from gui.guiMain.ui_access import channel_snap, core_query_async, core_query_cancel, mirror_of, snapshot, \
    snapshot_version
from gui.plots.pacman_store import RED, SURE, UNSURE, PacmanStore, view

EDGES = 'net.live_edges'
REDRAW_MS = 150             # Pacman review P2: a burst of live path events is drawn once, at most every REDRAW_MS
STYLE = {RED: ('#f70505', 1.7, 'solid'), SURE: ('white', 1.1, 'solid'), UNSURE: ('white', 1.1, 'dashed')}


class LiveConnPath(ttk.Frame):
    def __init__(self, gui_root_cl, tabctl):
        ttk.Frame.__init__(self, tabctl)
        self.pack(fill='both', expand=True)
        self._gui_root     = gui_root_cl
        self._lang         = POPT_CFG.get_guiCFG_language()
        self._store        = PacmanStore()
        self._edges        = []         # the last answer of net.live_edges
        self._edges_ver    = None       # its snapshot version
        self._edges_ticket = 0
        self._edges_again  = AskAgain()  # NETMAP-LEER (R73): the wait after an ask without answer
        self._pos          = None       # {node: position} drawn
        # the buttons packed first at the bottom: a low side frame cuts the plot, not them (fit test)
        btn_frame = ttk.Frame(self)
        btn_frame.pack(side='bottom')
        # plot frame
        g_frame = ttk.Frame(self)
        g_frame.pack(fill='both', expand=True)

        # PRIO 28 G2: a plain Figure, not registered in pyplot
        self._fig = Figure(dpi=50)
        self._plot1 = self._fig.add_subplot(111)
        self._fig.subplots_adjust(top=1.00, bottom=0.00, left=0.00, right=1.00, hspace=0.00)
        self._canvas = FIGc(self._fig, master=g_frame)
        self._canvas.get_tk_widget().pack(expand=True, fill='both')
        # buttons (review F8: 'Refresh' was English in every language)
        ttk.Button(btn_frame, text=get_strTab('pacman_relayout', self._lang),
                   command=self._refresh_btn).pack(side="left", padx=8)
        ttk.Button(btn_frame, text=get_strTab('delete', self._lang), command=self._reset_btn).pack(side="left", padx=8)

        self._g = nx.Graph()
        self._plot1.axis('off')
        self._fig.set_facecolor('#191621')
        self._canvas.draw()
        # PRIO 28 G6: a hidden tab does not draw; catch up when it is shown again
        self._pending_ch = None
        self.bind('<Map>', self._on_map, add='+')
        # Pacman review P2: update_plot_f_ch only marks the channel; one redraw after REDRAW_MS, and the layout is
        # computed again only when the drawn graph changed (_drawn_key)
        self._redraw_ch    = None
        self._redraw_job   = None
        self._drawn_key    = None
        self._closed       = False

    def path_config(self):
        """ for save_all: None - the area gui_pacman is no longer written (the core took it over, §4.5; it stays
        as it is for the way back) """
        return None

    # ====================================== from the main window (guiMain add_LivePath_plot / resetHome_...)
    def add_LivePath_plot_task(self, arg: tuple):
        """ a live path event (node, ch_id, port_id, digi path): the core learnt it, the channel is drawn again """
        _node, ch_id, _port_id, _path = arg
        self._edges_ver = None      # the core learnt: read again, even if its version event comes later
        if ch_id == self._gui_root.channel_index:
            self.update_plot_f_ch(ch_id=ch_id)

    def resetHome_LivePath_plot_task(self, ch_id: int):
        """ the connection of the channel ended: its running path is gone """
        if ch_id == self._gui_root.channel_index:
            self.update_plot_f_ch(ch_id=ch_id)

    # ====================================== buttons
    def _reset_btn(self, event=None):
        """ review F1: hides what was learnt until now; the running path stays (the core goes on with it, nothing
        is learnt wrong as before, when 'delete' put the channel back at HOME) """
        self._store.clear(self._gui_root.channel_index, time.time())
        self._update_graph(self._gui_root.channel_index)

    def _refresh_btn(self, event=None):
        self._store.new_seed(self._gui_root.channel_index)
        self._update_graph(self._gui_root.channel_index)

    def _visible(self) -> bool:
        try:
            return bool(self.winfo_viewable()) and self.winfo_toplevel().state() != 'iconic'
        except Exception:
            return False

    def _on_map(self, event=None):
        if self._pending_ch is not None:
            ch_id, self._pending_ch = self._pending_ch, None
            self._update_graph(ch_id)

    # ====================================== the data
    def _ask_edges(self):
        """ net.live_edges again when its version changed: over query_async (done in a later drain, then drawn);
        a client without it (stand-ins) reads it the old way """
        if self._edges_ticket or (self._edges_again.scheduled and not self._edges_again.due()):
            return                  # NETMAP-LEER: after an ask without answer the retry (after_again) asks
        version = snapshot_version(self._gui_root, EDGES)
        if self._edges_ver is not None and version == self._edges_ver:
            return
        ticket = core_query_async(self._gui_root, EDGES, lambda ok, error='', value=None:
                                  self._on_edges(version, ok, error, value))
        if ticket:
            self._edges_ticket = ticket
            return
        self._on_edges(version, True, '', snapshot(self._gui_root, EDGES))

    def _on_edges(self, version, ok, error='', value=None):
        self._edges_ticket = 0
        if not ok or not isinstance(value, Mapping):      # a frozen answer is a mappingproxy
            log_throttled(logger, logging.WARNING, 'pacman_edges', f"Pacman: live edges not read: {error}")
            # NETMAP-LEER (R73): no answer is unknown - asked again after a growing wait (before: not before the
            # next version change, the picture stayed empty)
            after_again(self, self._edges_again, self._edges_retry)
            return
        self._edges_again.answered()
        self._edges = list(value.get('edges') or ())
        self._edges_ver = version
        if not self._closed:
            self.update_plot_f_ch()

    def _edges_retry(self):
        if not self._closed:
            self._ask_edges()

    def _own_calls(self) -> set:
        """ the own calls (the start without a connection), through the mirror (S2: no POPT_CFG read in the tab) """
        try:
            return set(mirror_of(self._gui_root).get_stat_CFG_keys())
        except Exception as ex:     # noqa: BLE001 - not readable: the newest edge is the start
            log_throttled(logger, logging.WARNING, 'pacman_own_calls', f"Pacman: own calls not read: {ex!r}")
            return set()

    def _view(self, ch_id: int):
        row = channel_snap(self._gui_root, ch_id) if ch_id else None
        return view(self._edges, row, self._own_calls(), since=self._store.cleared(ch_id))

    # ====================================== drawing
    def _update_graph(self, ch_id: int):
        # PRIO 28 G6: the spring layout costs CPU in the Tk thread on every channel switch; skip it while the
        # tab is hidden and draw once when it is shown
        if not self._visible():
            self._pending_ch = ch_id
            return
        self._pending_ch = None
        self._ask_edges()
        shown = self._view(ch_id)
        # review F10: the channel is part of the key (two channels with the same graph and seed)
        key = (ch_id, tuple(sorted(shown.edges)), shown.last_hop, shown.total, self._store.seed(ch_id))
        if key == self._drawn_key:
            return                  # P2: the same graph is drawn already (a live path event changed nothing seen)
        self._drawn_key = key
        self._draw(ch_id, shown)
        self._plot1.axis('off')
        # PRIO 28 G1: draw_idle, no flush_events (it ran Tk events in the middle of a channel switch)
        self._canvas.draw_idle()

    def _draw(self, ch_id: int, shown):
        self._plot1.clear()
        self._g.clear()
        self._pos = None
        for a, b, style in shown.edges:
            self._g.add_edge(a, b, style=style)
        if not self._g:
            return
        seed = self._store.seed(ch_id)
        start = self._store.start_positions(ch_id, self._g)
        self._pos = nx.spring_layout(self._g, pos=start or None, seed=seed)
        self._store.keep_positions(ch_id, self._pos)
        nx.draw_networkx_nodes(self._g, pos=self._pos, ax=self._plot1, node_shape='o', node_size=200,
                               node_color='#386de0')
        for style, (color, width, line) in STYLE.items():
            edges = [(a, b) for a, b, s in self._g.edges(data='style') if s == style]
            if edges:
                nx.draw_networkx_edges(self._g, pos=self._pos, ax=self._plot1, edgelist=edges, edge_color=color,
                                       width=width, style=line)
        for node, (x, y) in self._pos.items():
            self._plot1.text(x, y + 0.06, s=node, color='#ffffff', horizontalalignment='center', fontsize=15,
                             bbox=dict(facecolor='#f70505' if node == shown.last_hop else 'black',
                                       edgecolor='#ffffff', boxstyle='round', alpha=0.5))
        if shown.total > len(shown.nodes):          # 40 of more: how many there are
            self._plot1.text(0.01, 0.01, f'{len(shown.nodes)} / {shown.total}', color='#ffffff', fontsize=13,
                             transform=self._plot1.transAxes)

    def update_plot_f_ch(self, ch_id: Optional[int] = None):
        """ the graph of ch_id (None: the current channel) is drawn once after REDRAW_MS, however many live path
        events asked for it meanwhile (Pacman review P2: each was a full spring layout in the Tk thread) """
        if self._closed:
            return                  # destroyed (closing): a late event draws nothing
        self._redraw_ch = self._gui_root.channel_index if ch_id is None else ch_id
        if self._redraw_job is not None:
            return
        try:
            self._redraw_job = self.after(REDRAW_MS, self._redraw)
        except tk.TclError:         # the interpreter is gone
            self._redraw_job = None

    def _redraw(self):
        self._redraw_job = None
        ch_id, self._redraw_ch = self._redraw_ch, None
        if ch_id is not None:
            self._update_graph(ch_id)

    def destroy(self):
        self._closed = True
        if self._edges_ticket:
            core_query_cancel(self._gui_root, self._edges_ticket)
            self._edges_ticket = 0
        if self._redraw_job is not None:
            try:
                self.after_cancel(self._redraw_job)
            except tk.TclError:
                pass                # already gone with the interpreter
            self._redraw_job = None
        super().destroy()
