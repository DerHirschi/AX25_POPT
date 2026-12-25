"""
Side frame tab Pacman: the live connect paths of the channel. The paths are the GUI's own (gui/plots/pacman_store:
area gui_pacman, read once at the start, written with save_all); the core's netplan gets the changed nodes over
mh.netplan_add (KOORDINATION>GUI-183, R57).

TODO:
    - Port 0 (Monitor) MH-Plot
"""
import logging
import time
import tkinter as tk
from tkinter import ttk
from typing import Optional

import networkx as nx
from matplotlib.figure import Figure

from gui import FigureCanvasTkAgg as FIGc

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger
from cfg.popt_config import POPT_CFG
from fnc.str_fnc import get_strTab
from gui.guiMain.ui_access import core_call_then, mirror_of
from gui.plots.pacman_store import NETPLAN_NODES_MAX, PacmanStore, netplan_paths

NETPLAN_WAIT_S = 5.0        # a sent mh.netplan_add whose job_done got lost blocks the next one at most this long
SENT_NODES_MAX = 1000       # nodes per port whose sent hops are remembered (the core keeps 1000 per port too)
REDRAW_MS = 150             # Pacman review P2: a burst of live path events is drawn once, at most every REDRAW_MS


class LiveConnPath(ttk.Frame):
    def __init__(self, gui_root_cl, tabctl):
        ttk.Frame.__init__(self, tabctl)
        self.pack(fill='both', expand=True)
        self._gui_root     = gui_root_cl
        self._lang         = POPT_CFG.get_guiCFG_language()
        stored             = self._stored_paths(gui_root_cl)
        self._stored_read  = stored is not None     # not read: save_all must not overwrite the stored paths
        self._store        = PacmanStore(stored)
        self._netplan      = {}     # port_id -> {node: hops} not sent yet (merged; one mh.netplan_add at a time)
        self._netplan_wait = 0.0    # monotonic time until which the sent mh.netplan_add is waited for
        self._netplan_sent = {}     # port_id -> {node: set of hops sent} (Pacman review P4: only new hops go)
        self._netplan_busy = None   # (port_id, paths) of the mh.netplan_add waited for (N1: forgotten if not taken)
        self._pos            = None     # {node: position} drawn
        self._connected_path = {}       # ch_id -> [HOME, ..., last hop]: the red edges
        # plot frame
        g_frame = ttk.Frame(self)
        g_frame.pack(fill='both', expand=True)

        # PRIO 28 G2: a plain Figure, not registered in pyplot
        self._fig = Figure(dpi=50)
        self._plot1 = self._fig.add_subplot(111)
        self._fig.subplots_adjust(top=1.00, bottom=0.00, left=0.00, right=1.00, hspace=0.00)
        self._canvas = FIGc(self._fig, master=g_frame)
        self._canvas.get_tk_widget().pack(expand=True, fill='both')
        # buttons
        btn_frame = ttk.Frame(self)
        btn_frame.pack()
        ttk.Button(btn_frame, text='Refresh', command=self._refresh_btn).pack(side="left", padx=20)
        ttk.Button(btn_frame, text=get_strTab('delete', self._lang), command=self._reset_btn).pack(side="left", padx=20)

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
        self._own          = set()  # the own calls, read once per event / drawing (_own_calls)
        self._layout       = {}     # ch_id -> (seed, {node: position}) last drawn (review P9: the start)

    @staticmethod
    def _stored_paths(gui_root):
        """ the area gui_pacman: written by the core's autosave until R57, so the stored paths are taken over """
        try:
            return mirror_of(gui_root).get_pacman_data()
        except Exception as ex:     # noqa: BLE001 - config not readable: the tab starts empty, saves nothing
            logger.warning(f"Pacman: stored paths not read: {ex!r}")
            return None

    def path_config(self):
        """ for save_all: the area gui_pacman; None if the stored paths could not be read (keep them) """
        self._send_netplan()        # what a refused command left, a chance more
        return self._store.to_config() if self._stored_read else None

    # ====================================== from the main window (guiMain add_LivePath_plot / resetHome_...)
    def add_LivePath_plot_task(self, arg: tuple):
        """ a live path event (node, ch_id, port_id, digi path): the connection of the channel went on to node """
        node, ch_id, port_id, path = arg
        if path is None:
            path = []
        self._own = self._own_calls()       # once per event (review P6: once per edge and node before)
        changed = [self.change_node(node=digi, ch_id=ch_id, port_id=port_id) for digi in path]
        changed.append(self.change_node(node=node, ch_id=ch_id, port_id=port_id))
        if any(changed) and port_id is not None:
            self._netplan_learn(int(port_id), self._get_ch_data(ch_id)[0])
        self._send_netplan()
        if ch_id == self._gui_root.channel_index:
            self.update_plot_f_ch(ch_id=ch_id)

    def _netplan_learn(self, port_id: int, paths: dict):
        """ the netplan of the port learns the path table of the channel, as set_pacman_ch_data(..., port_id) did
        after each change (a channel that goes on over another port brings its known edges along). The core
        merges the hops per node (DEV-Statistik, review P1), so only the hops not sent for this port yet go
        (review P4: the whole table went with every event) """
        self._netplan_expire()      # before: what a lost command had counts as not sent
        sent = self._netplan_sent.setdefault(port_id, {})
        if len(sent) > SENT_NODES_MAX:
            sent.clear()            # sent again then: the core merges, nothing doubles
        for node, hops in paths.items():
            known = sent.setdefault(node, set())
            new = [hop for hop in hops if hop not in known]
            if new:
                known.update(new)
                self._netplan_merge(port_id, node, new)

    def resetHome_LivePath_plot_task(self, ch_id: int):
        """ the connection of the channel ended: back at HOME """
        self._reset_last_hop(ch_id=ch_id)
        if ch_id == self._gui_root.channel_index:
            self.update_plot_f_ch(ch_id=ch_id)

    # ====================================== buttons
    def _reset_btn(self, event=None):
        self._store.reset(self._gui_root.channel_index)
        self._connected_path[self._gui_root.channel_index] = ['HOME']     # N2: no red path of the deleted table
        self._update_graph(self._gui_root.channel_index)

    def _refresh_btn(self, event=None):
        self._new_seed()
        self._update_graph(self._gui_root.channel_index)

    def _new_seed(self):
        self._store.new_seed(self._gui_root.channel_index)

    def _visible(self) -> bool:
        try:
            return bool(self.winfo_viewable()) and self.winfo_toplevel().state() != 'iconic'
        except Exception:
            return False

    def _on_map(self, event=None):
        if self._pending_ch is not None:
            ch_id, self._pending_ch = self._pending_ch, None
            self._update_graph(ch_id)

    def _update_graph(self, ch_id: int):
        # PRIO 28 G6: the spring layout costs CPU in the Tk thread on every channel switch; skip it while the
        # tab is hidden and draw once when it is shown
        if not self._visible():
            self._pending_ch = ch_id
            return
        self._pending_ch = None
        key = self._graph_key(ch_id)
        if key == self._drawn_key:
            return                  # P2: the same graph is drawn already (a live path event changed nothing seen)
        self._drawn_key = key
        self._update_node_pos(ch_id)
        self._update_node_label(ch_id)
        self._plot1.axis('off')
        # PRIO 28 G1: draw_idle, no flush_events (it ran Tk events in the middle of a channel switch)
        self._canvas.draw_idle()

    def _update_node_label(self, ch_id: int):
        """ the names of the nodes of channel ch_id, its last hop red (review P8: the label took the current
        channel, the graph the given one) """
        if not self._pos:
            return
        last_hop = self._home(self._get_ch_data(ch_id)[1])
        for node_name, l_pos in self._pos.items():
            node_color = '#f70505' if node_name == last_hop else 'black'
            self._plot1.text(l_pos[0], l_pos[1] + 0.06,
                             s=node_name,
                             color='#ffffff',
                             bbox=dict(
                                 facecolor=node_color,
                                 edgecolor='#ffffff',
                                 boxstyle='round',
                                 alpha=0.5,),
                             horizontalalignment='center',
                             fontsize=15
                             )

    def _update_node_pos(self, ch_id: int):
        self._plot1.clear()
        self._g.clear()
        self._pos = None
        path_data, _last_hop, seed = self._get_ch_data(ch_id)
        if not path_data:
            return
        self._own = self._own_calls()       # once per drawing (review P6: a config read per edge before)
        drawn = set()                       # review P6: a set of edge sets, not a list searched per edge
        for node1, dest_nodes in path_data.items():
            node1 = self._home(node1)
            for node2 in dest_nodes:
                node2 = self._home(node2)
                edge = frozenset((node1, node2))
                if edge in drawn or node1 == node2:
                    continue                # drawn already; an own call next to HOME (stored before R58)
                if self._is_conn_path(ch_id, (node1, node2)):
                    self._add_edge(node1, node2, 'red', weight=1.7)
                else:
                    self._add_edge(node1, node2, 'white', weight=1.1)
                drawn.add(edge)

        # review P9: the seed keeps the layout only for the same graph, a new node moved every other one; the
        # last positions of the channel (same seed) are the start now, the new nodes start at random
        last_seed, last_pos = self._layout.get(ch_id, (None, {}))
        start = {node: last_pos[node] for node in self._g if node in last_pos} if last_seed == seed else {}
        self._pos = nx.spring_layout(self._g, pos=start or None, seed=seed)
        self._layout[ch_id] = (seed, dict(self._pos))

        if self._pos:
            colors = nx.get_edge_attributes(self._g, 'color').values()
            weights = nx.get_edge_attributes(self._g, 'weight').values()

            nx.draw_networkx(self._g, pos=self._pos, ax=self._plot1,
                             with_labels=False, node_shape='o',
                             node_size=200,
                             node_color='#386de0',
                             edge_color=colors,
                             width=list(weights),
                             )

    def _add_edge(self, e1: str, e2: str, col='white', weight=1.2):
        if not all((e1, e2)):
            return
        self._g.add_edge(e1, e2, color=col, weight=weight)

    def _home(self, name: str) -> str:
        """ an own call is HOME in the graph, the paths, the last hop and the connected path (review P7: only the
        edges were mapped, so an own last hop was never marked red and red edges with an own call not found) """
        return 'HOME' if name in self._own else name

    def _own_calls(self) -> set:
        """ the own calls (they are HOME in the graph), through the mirror (S2: no POPT_CFG read in the tab) """
        try:
            return set(mirror_of(self._gui_root).get_stat_CFG_keys())
        except Exception as ex:     # noqa: BLE001 - not readable: drawn with the raw names
            log_throttled(logger, logging.WARNING, 'pacman_own_calls', f"Pacman: own calls not read: {ex!r}")
            return set()

    def _get_ch_data(self, ch_id: int) -> tuple:
        """ (paths copy, last_hop, seed) of the channel """
        return self._store.get(ch_id)

    def _is_conn_path(self, ch_id: int, edge: tuple) -> bool:
        """ True if the edge (node1, node2) is a step of the connected path of the channel, either way """
        conn_path = self._connected_path.get(ch_id, ['HOME'])
        steps = set(zip(conn_path, conn_path[1:]))
        node1, node2 = edge
        return (node1, node2) in steps or (node2, node1) in steps

    # ====================================== the path table and the netplan
    def change_node(self, ch_id: int, node: str, port_id: int) -> bool:
        """ True if the path table of the channel changed (port_id: the netplan, add_LivePath_plot_task) """
        node = self._home(node)
        if not self._store.step(ch_id, node):
            return False
        conn_path = self._connected_path.setdefault(ch_id, ['HOME'])
        if node in conn_path:
            del conn_path[len(conn_path) - conn_path[::-1].index(node):]   # back to its last visit
        else:
            conn_path.append(node)
        return True

    def _send_netplan(self):
        """ the changed nodes to the core's netplan (mh.netplan_add, DEV-Statistik). One command at a time: the
        core keeps one waiting job per command name and refuses a second one; the next goes after its job_done """
        self._netplan_expire()
        if not self._netplan or time.monotonic() < self._netplan_wait:
            return
        port_id = next(iter(self._netplan))
        nodes = self._netplan[port_id]
        paths = {node: nodes.pop(node) for node in list(nodes)[:NETPLAN_NODES_MAX]}
        if not nodes:
            del self._netplan[port_id]
        job = (port_id, paths)
        if core_call_then(self._gui_root, 'mh.netplan_add', lambda ok, error: self._netplan_done(ok, error, job),
                          port_id=port_id, paths=paths):
            self._netplan_busy = job
            self._netplan_wait = time.monotonic() + NETPLAN_WAIT_S
            return
        # refused at once (no core, a job still waiting): kept for the next live path event or save_all
        for node, hops in paths.items():
            self._netplan_merge(port_id, node, hops)

    def _netplan_merge(self, port_id: int, node: str, hops):
        """ a waiting change of a node takes the union of the hop lists (newest last): no edge gets lost """
        waiting = self._netplan.setdefault(port_id, {})
        old = waiting.get(node, [])
        waiting.update(netplan_paths(node, old + [hop for hop in hops if hop not in old]))

    def _netplan_done(self, ok: bool, error: str, job=None):
        """ job_done of mh.netplan_add for job (port_id, paths). The hops counted as sent when learnt (P4); a
        command the core did not take (ok False) takes them off again, so a later event sends them again (N1).
        A job_done after NETPLAN_WAIT_S finds its job forgotten already and changes nothing more. """
        if job is not None and job is not self._netplan_busy:
            return                  # late: forgotten at the time-out, the next command may be waited for
        self._netplan_busy = None
        self._netplan_wait = 0.0
        if not ok:
            log_throttled(logger, logging.WARNING, 'pacman_netplan', f"Pacman: netplan not extended: {error}")
            if job is not None:
                self._netplan_forget(*job)
        self._send_netplan()

    def _netplan_expire(self):
        """ N1: no job_done within NETPLAN_WAIT_S - whether the core took the hops is not known, so they go again """
        if self._netplan_busy is not None and time.monotonic() >= self._netplan_wait:
            self._netplan_forget(*self._netplan_busy)
            self._netplan_busy = None

    def _netplan_forget(self, port_id: int, paths: dict):
        """ the hops of paths count as not sent to the port (N1) """
        sent = self._netplan_sent.get(port_id, {})
        for node, hops in paths.items():
            sent.get(node, set()).difference_update(hops)

    def _reset_last_hop(self, ch_id: int):
        path_data, _last_hop, seed = self._get_ch_data(ch_id)
        self._store.set(ch_id, path_data, 'HOME', seed)
        self._connected_path[ch_id] = ['HOME']

    # ====================================== drawing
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

    def _graph_key(self, ch_id: int) -> tuple:
        """ what the drawing shows: the edges with their colour, the marked last hop and the layout seed """
        path_data, last_hop, seed = self._get_ch_data(ch_id)
        edges = tuple(sorted((n1, n2, self._is_conn_path(ch_id, (n1, n2)))
                             for n1, hops in path_data.items() for n2 in hops))
        return edges, last_hop, seed, tuple(self._connected_path.get(ch_id, ['HOME']))

    def destroy(self):
        self._closed = True
        if self._redraw_job is not None:
            try:
                self.after_cancel(self._redraw_job)
            except tk.TclError:
                pass                # already gone with the interpreter
            self._redraw_job = None
        super().destroy()

