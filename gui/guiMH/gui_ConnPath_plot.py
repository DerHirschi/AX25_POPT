import tkinter as tk
from tkinter import ttk
from datetime import datetime

from gui import FigureCanvasTkAgg
from gui.plots.compact_toolbar import CompactToolbar
import networkx as nx
import random

from cfg.constant import MH_BEACON_FILTER
from cfg.popt_config import POPT_CFG
from gui.guiMain.ui_access import mirror_of
from cfg.logger_config import logger

from matplotlib.figure import Figure

GRAPH_MAX_PATHS = 200       # newest paths in the graph: spring_layout and the labels grow with every station
                            # (5 000 MH entries: 45 s to open the MH window, KOORDINATION>USERDB-26)


def newest_paths(path_data: dict, now: datetime, max_days: int, limit: int = GRAPH_MAX_PATHS) -> list:
    """ keys of path_data seen within max_days, newest first, at most limit """
    rows = []
    for k, item in path_data.items():
        seen = item.get('lastUpdate', now)
        seen = seen if isinstance(seen, datetime) else now
        if (now - seen).days <= max_days:
            rows.append((seen, k))
    rows.sort(key=lambda row: row[0], reverse=True)
    return [k for _seen, k in rows[:max(int(limit), 0)]]


FIRST_DRAW_MS = 300         # the graph's first draw this long after the MH window drew its list


class ConnPathsPlot(ttk.Frame):
    def __init__(self, root_frame,  root_win):
        ttk.Frame.__init__(self, root_frame)
        self.pack(fill='both', expand=True)
        self._root_win = root_win
        #self._get_colorMap = lambda: COLOR_MAP.get(root_win.style_name, ('black', '#d9d9d9'))
        #######################################################################
        self._seed      = random.randint(1, 10000)
        self._path_data = {}
        self._node_key  = []
        self._dest_key  = []
        self._own_calls = []
        self._pos       = None
        #######################################################################
        self._port                  = tk.IntVar(self, value=0)
        self._show_last_route_var   = tk.BooleanVar(self, value=True)
        self._show_dest_var         = tk.BooleanVar(self, value=False)
        self._filter_beacon_var     = tk.BooleanVar(self, value=True)
        self._style_var             = tk.StringVar(self, value='Spring')
        self._node_option_var       = tk.StringVar(self, '')
        self._last_seen_days_var    = tk.IntVar(self, value=30)

        #######################################################################
        #######################################################################
        btn_frame = ttk.Frame(self)
        btn_frame.pack(side=tk.TOP, fill=tk.X)
        refresh_btn = ttk.Button(btn_frame,
                                text='Refresh',
                                command=self._refresh_btn
                                )
        refresh_btn.pack(side=tk.LEFT, padx=4)
        self._style_opt = {
            'Circular': nx.circular_layout,
            'Planar': nx.planar_layout,
            'Random': nx.random_layout,
            'Spectral': nx.spectral_layout,
            'Spring': nx.spring_layout,
            'Shell': nx.shell_layout,
            # 'Position': None,
        }
        self._style_var.set('Spring')
        style_opt_keys = [self._style_var.get()] +  list(self._style_opt.keys())
        style_option = ttk.OptionMenu(btn_frame,
                                     self._style_var,
                                     *style_opt_keys,
                                     command=self._refresh_btn
                                     )
        style_option.pack(side=tk.LEFT, padx=4)


        show_hops_chk = ttk.Checkbutton(btn_frame,
                                       variable=self._show_dest_var,
                                       text='Show Dest',
                                       command=self._update_Graph)
        show_hops_chk.pack(side=tk.LEFT, padx=4)
        filter_beacon = ttk.Checkbutton(btn_frame,
                                       variable=self._filter_beacon_var,
                                       text='Filter Beacons',
                                       command=self._update_Graph)
        filter_beacon.pack(side=tk.LEFT, padx=4)
        # Last seen
        last_seen_days = ttk.Spinbox(btn_frame,
                                     textvariable=self._last_seen_days_var,
                                     from_=1,
                                     to=1095,
                                     increment=5,
                                     width=4,
                                     command=self._refresh_btn)
        ttk.Label(btn_frame, text='Last seen(Days):').pack(side=tk.LEFT, padx=4)
        last_seen_days.pack(side=tk.LEFT, padx=4)

        show_hops_chk = ttk.Checkbutton(btn_frame,
                                       variable=self._show_last_route_var,
                                       text='last Route',
                                       command=self._update_Graph)
        show_hops_chk.pack(side=tk.LEFT, padx=4)

        port = ttk.Spinbox(btn_frame,
                           textvariable=self._port,
                           from_=0,
                           to=15,
                           increment=1,
                           width=4,
                           command=self._update_Graph)
        ttk.Label(btn_frame, text='Port:').pack(side=tk.LEFT, padx=4)
        port.pack(side=tk.LEFT, padx=4)
        #############################################################################

        g_frame = ttk.Frame(self)
        g_frame.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        # PRIO 28 G2: a plain Figure, not registered in pyplot (freed with the widget)
        self._fig = Figure()
        self._plot1 = self._fig.add_subplot(111)
        self._fig.set_size_inches(6, 3)  # Ändert die Größe des Figures (Breite x Höhe in Zoll)
        self._fig.set_dpi(85)
        # self._plot2 = self._plot1.twinx()
        self._fig.subplots_adjust(top=1.00, bottom=0.00, left=0.00, right=1.00, hspace=0.00)
        self._canvas = FigureCanvasTkAgg(self._fig, master=g_frame)
        self._canvas.get_tk_widget().pack(expand=True, fill=tk.BOTH)
        # PRIO 24: small ttk toolbar (follows the theme), above the graph
        toolbar1 = CompactToolbar(self._canvas, g_frame, buttons=('home', 'pan', 'zoom', 'save'), save_name='conn_path')
        toolbar1.pack(side=tk.TOP, anchor=tk.E, before=self._canvas.get_tk_widget())
        right_frame = ttk.Frame(self)
        right_frame.pack(side=tk.LEFT, fill=tk.Y, expand=False)
        # ###################################

        # R75 TW-P147-7: the data of the graph are read at its first draw (_update_Graph), not while the MH window
        # opens (x20: 0.3 s of mh.by_port before the first picture)
        self._g = nx.Graph()
        # Pi measurement (10 000 user DB / 5 000 MH entries): drawing here held the opening of the MH window 2.3 s.
        # Drawn once the plot is shown (<Map>), after the window is on screen.
        self._drawn = False
        self.first_drawn = False        # the first draw is done (tests wait for it)
        self._first_job = None
        self.bind('<Map>', self._on_first_map, add='+')

    def _on_first_map(self, event=None):
        if event is not None and event.widget is not self:
            return
        if not self._drawn:
            self._drawn = True
            # R76 (KOORDINATION>USERDB-90): after the window drew its list and a moment more - the first draw
            # (x20: 0.6 s of matplotlib) comes after the first picture, not in it
            def arm():
                self._first_job = self.after(FIRST_DRAW_MS, self._first_draw)
            self._first_job = self.after_idle(arm)

    def draw_now(self):
        """ the first draw at once if it is still to come (a test, or a caller that wants the graph now) """
        if self.first_drawn:
            return
        job, self._first_job = self._first_job, None
        if job is not None:
            try:
                self.after_cancel(job)
            except tk.TclError:
                pass                        # already run or the widget gone: nothing to cancel
        self._drawn = True
        self._first_draw()

    def _first_draw(self):
        self._first_job = None
        try:
            if not self.winfo_exists():
                return                      # closed before the first draw
        except tk.TclError:
            return
        self._update_Graph()
        self.first_drawn = True

    def _refresh_btn(self, event=None):
        self._pos = None
        self._new_seed()
        self._update_Graph()

    def _new_seed(self):
        self._seed = random.randint(1, 10000)

    def _update_Graph(self, event=None):
        self._drawn = True
        self._init_vars_fm_raw_data()
        self._update_Node_pos()
        if self._pos:
            self._update_node_label()
            # self._update_legend()
            self._plot1.axis('off')
            self._fig.set_facecolor('#191621')
            self._canvas.draw()

    def _init_vars_fm_raw_data(self):
        mh = self._root_win.get_mh()
        if not hasattr(mh, 'get_mh_db_by_port'):
            return
        self._path_data = {}
        self._node_key = []
        self._dest_key = []
        port = self._port.get()
        data = mh.get_mh_db_by_port(port)
        if not data:
            return
        self._own_calls = []
        # tmp = PORT_HANDLER.ax25_port_settings.get(port, None)
        # S2: the main window's config mirror (root_win is the MH window)
        tmp = mirror_of(getattr(self._root_win, '_root_win', self._root_win)).get_stat_CFG_keys()
        if tmp:
            self._own_calls = list(tmp)
        last_route = self._show_last_route_var.get()
        for k in list(data.keys()):
            el = data[k]
            to_calls_routes = el.to_calls
            if last_route:
                r_k = el.own_call + ','.join(el.route) + el.last_dest
                self._path_data[r_k] = dict(
                    route=list(el.route),
                    dest_call=el.last_dest,
                    from_call=el.own_call,
                    lastUpdate=el.last_seen,
                )
                if not el.route:
                    self._node_key.append(k)
                self._dest_key.append(el.last_dest)
            else:
                # PRIO 28 G3: port threads add routes meanwhile -> iterate over copies
                for to_call, routes in list(to_calls_routes.items()):
                    routes = dict(routes)
                    for route in list(routes.keys()):
                        if route:
                            route_list = route.split(',')
                            while '' in route_list:
                                route_list.remove('')
                        else:
                            route_list = []
                        last_rx = routes[route]        # datetime (FacadeMH: from the epoch of mh.by_port)
                        r_k = el.own_call + route + to_call
                        self._path_data[r_k] = dict(
                            route=route_list,
                            dest_call=to_call,
                            from_call=el.own_call,
                            lastUpdate=last_rx,
                        )
                        if not route_list:
                            self._node_key.append(k)
                        self._dest_key.append(to_call)

    def _update_Node_pos(self):
        if not self._path_data:
            return
        self._plot1.clear()
        self._g.clear()
        self._pos = None
        now = datetime.now()
        try:
            last_seen_var = int(self._last_seen_days_var.get())
        except ValueError:
            return
        add_dest = self._show_dest_var.get()
        filter_beacon_of_hope = self._filter_beacon_var.get()

        # is_markt = False

        # mark_edge_call = self._node_option_var.get()
        # show_all_routes = self._show_all_routes_var.get()

        for k in newest_paths(self._path_data, now, last_seen_var):
            # if show_all_routes or not mark_edge_call or (k == mark_edge_call and not show_all_routes):
            path = self._path_data[k].get('route', [])
            weight = 1
            if path:
                call1 = self._path_data[k].get('from_call', '')
                for station in path:
                    # edge_color = 'white'
                    # weight = len(route) + 1
                    if station in self._own_calls:
                        call1 = 'HOME'
                    self._add_edge(call1, station, '', weight)
                    call1 = station
                if add_dest:
                    dest_call = self._path_data[k].get('dest_call', '')
                    if filter_beacon_of_hope:
                        if dest_call not in MH_BEACON_FILTER or 'WIDE' not in dest_call:
                            self._add_edge(call1, dest_call, '', 1)
                    else:
                        self._add_edge(call1, dest_call, '', 1)
                self._add_edge(call1, 'HOME', '', weight)

            else:
                from_call = self._path_data[k].get('from_call', '')
                if add_dest:
                    dest_call = self._path_data[k].get('dest_call', '')
                    if filter_beacon_of_hope:
                        if dest_call not in MH_BEACON_FILTER or 'WIDE' not in dest_call:
                            self._add_edge(from_call, dest_call, '', 1)
                    else:
                        self._add_edge(from_call, dest_call, '', 1)
                self._add_edge(from_call, 'HOME', '', 1)

        if not self._pos:
            layout = self._style_opt.get(self._style_var.get(), None)
            # layout = nx.spring_layout
            if layout:
                if layout.__name__ == nx.spring_layout.__name__:
                    self._pos = layout(self._g, seed=self._seed)
                else:
                    try:
                        self._pos = layout(self._g)
                    except nx.NetworkXException as e:
                        logger.debug(f'Conn path plot: layout failed: {e}')
                        self._pos = None
                        return
            """
            else:
                self._pos = self._pos_related_layout()
            """
        if self._pos:
            tmp = []
            i = -9
            for node in self._pos.keys():
                if node in MH_BEACON_FILTER:
                    pos = [i/10, 0.9]
                    while pos in tmp:
                        rand = random.uniform(-0.1, 0.1)
                        pos = [i/10 + rand, 0.9]
                    tmp.append(pos)
                    self._pos[node] = pos
                    self._g.add_node(node,
                                     pos=pos)
                    i += 1
            colors = nx.get_edge_attributes(self._g, 'color').values()
            weights = nx.get_edge_attributes(self._g, 'weight').values()

            nx.draw_networkx(self._g, pos=self._pos, ax=self._plot1,
                             with_labels=False, node_shape='o',
                             node_size=200,
                             node_color='#386de0',
                             edge_color=colors,
                             width=list(weights),
                             # alpha=0.7
                             )

    def _add_edge(self, e1: str, e2: str, col='', weight=1):
        if col:
            self._g.add_edge(e1, e2, color=col, weight=weight)
            return

        if e1 in self._node_key:
            edge_color = 'white'
        else:
            edge_color = 'red'
        if e1 in self._own_calls:
            e1 = 'HOME'
        if e2 in self._own_calls:
            e2 = 'HOME'
        self._g.add_edge(e1, e2, color=edge_color, weight=weight)

    def _update_node_label(self):
        if not self._pos:
            return
        pos = self._pos
        tmp = []
        # full_add = self._full_address_name_var.get()
        for k in pos.keys():
            if k not in tmp:
                tmp.append(k)
                l_pos = pos[k]
                node_name = k
                if node_name in self._node_key:
                    node_color = 'black'
                else:
                    node_color = '#f70505'

                self._plot1.text(l_pos[0], l_pos[1] + 0.05,
                                 s=node_name,
                                 color='#ffffff',
                                 bbox=dict(
                                     facecolor=node_color,
                                     edgecolor='#ffffff',
                                     boxstyle='round',
                                     alpha=0.5),
                                 horizontalalignment='center',
                                 )

    def destroy_plot(self):
        self._plot1.clear()
        self._g.clear()
        self._fig.clear()
        self._canvas.get_tk_widget().destroy()
        del self._canvas
        self.destroy()
