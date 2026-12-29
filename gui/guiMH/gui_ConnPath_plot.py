import queue
import threading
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
STEP_PAGE_ROWS = 500        # R76: rows of mh.by_port a page in the first draw
STEP_ROWS_MAX = 5000        # ... at most (as the facade's ROWS_MAX)
STEP_CONVERT = 400          # rows made into MHEnt a Tk step
STEP_POLL_MS = 30           # the worker's picture looked for this often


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
        # label and its spin box closer (KOORDINATION>USERDB-108: the row was 5 px too wide in clam on a Pi)
        ttk.Label(btn_frame, text='Last seen(Days):').pack(side=tk.LEFT, padx=(4, 0))
        last_seen_days.pack(side=tk.LEFT, padx=(2, 4))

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
        ttk.Label(btn_frame, text='Port:').pack(side=tk.LEFT, padx=(4, 0))
        port.pack(side=tk.LEFT, padx=(2, 4))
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
        # GUI-255 V3: the empty picture as the drawn graph looks (no axes, dark) - the canvas draws it at once with
        # the window's first picture, and the ticks and labels of the empty axes cost most of it (ws2 0.2 s, Mac
        # more: text through Agg); a graph is always drawn without axes
        self._plot1.axis('off')
        self._fig.set_facecolor('#191621')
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
        self._steps_gen = 0             # R76: the first draw in steps
        self._steps_job = None
        self._steps_busy = False        # the worker makes the picture: the Tk canvas does not draw meanwhile
        from gui.guiMain.ask_again import AskAgain
        self._steps_again = AskAgain()  # mh.by_port without an answer: asked again (NETMAP-LEER R73)
        self._opts = None               # the settings the worker uses (read in the Tk thread)
        self._canvas_draw_real = self._canvas.draw
        self._canvas.draw = self._canvas_draw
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
        if self._steps_busy:
            return                          # the steps run already: their picture comes
        self._update_Graph()
        self.first_drawn = True

    def _first_draw(self):
        """ R76 (KOORDINATION>USERDB-91): the first draw in steps, each Tk step short (ws2 x20: one step of
            790 ms before) - the MH data of the port asked without waiting (mh.by_port pages, query_async), the
            graph, its layout, labels and the picture (Agg) made in a worker thread, the picture shown (blit) in
            the Tk thread. Without a client that asks so: drawn at once as before (stand-in windows, tests). """
        self._first_job = None
        try:
            if not self.winfo_exists():
                return                      # closed before the first draw
        except tk.TclError:
            return
        if not self._start_steps():
            self._update_Graph()
            self.first_drawn = True

    # ---------------------------------------------------------------- the first draw in steps (R76)
    def _start_steps(self) -> bool:
        from gui.guiMain import ui_access
        self._steps_gen += 1
        gen = self._steps_gen
        port = int(self._port.get())
        pages = []

        def answer(ok, _error='', value=None):
            if gen != self._steps_gen or self._steps_dead():
                return
            if not ok or not isinstance(value, dict):
                self._steps_fail()
                return
            rows = list(value.get('rows') or [])
            pages.extend(rows)
            nxt = value.get('next', len(pages))
            if rows and isinstance(nxt, int) and not isinstance(nxt, bool) and len(pages) < STEP_ROWS_MAX \
                    and 0 < nxt < int(value.get('total') or 0):
                if not ask(nxt):
                    self._steps_fail()
                return
            self._steps_again.answered()
            self._steps_job = self.after(0, self._steps_convert, gen, pages, 0, {})

        def ask(offset) -> bool:
            return bool(ui_access.core_query_async(self._root_win, 'mh.by_port', answer, port_id=port,
                                                   offset=int(offset), limit=STEP_PAGE_ROWS))
        if not ask(0):
            return False
        self._steps_busy = True
        return True

    def _steps_dead(self) -> bool:
        try:
            return not self.winfo_exists()
        except tk.TclError:
            return True

    def _steps_fail(self):
        """ no answer (timeout, refusal, lost connection): unknown, never 'no data' - asked again after the wait
            of ask_again (NETMAP-LEER R73); the graph stays empty meanwhile """
        from gui.guiMain.ask_again import after_again
        self._steps_busy = False
        if not self._steps_dead():
            after_again(self, self._steps_again, self._steps_retry)

    def _steps_retry(self):
        if self.first_drawn or self._steps_busy or self._steps_dead():
            return
        if not self._start_steps():
            self._update_Graph()            # no client that asks so (any more): drawn at once
            self.first_drawn = True

    def _steps_convert(self, gen, rows, pos, data):
        """ the rows of mh.by_port as the facade gives them ({call: MHEnt}), STEP_CONVERT rows a Tk step """
        self._steps_job = None
        if gen != self._steps_gen or self._steps_dead():
            return
        from core.ui_port.plain import thaw
        from gui.guiMH.mh_facade import MHEnt
        for r in rows[pos:pos + STEP_CONVERT]:
            r = thaw(r)
            data[str(r.get('call'))] = MHEnt(r)
        pos += STEP_CONVERT
        if pos < len(rows):
            self._steps_job = self.after(0, self._steps_convert, gen, rows, pos, data)
            return
        self._opts = self._read_opts()          # the Tk variables, read here (never in the worker)
        out = queue.Queue()

        def work():
            try:
                self._init_vars_fm_raw_data(data)
                self._update_Node_pos()
                if self._pos:
                    self._update_node_label()
                    self._plot1.axis('off')
                    self._fig.set_facecolor('#191621')
                    from matplotlib.backends.backend_agg import FigureCanvasAgg
                    FigureCanvasAgg.draw(self._canvas)          # the picture, without Tk
                out.put(True)
            except Exception as ex:     # noqa: BLE001 - closed meanwhile or a layout error: no picture
                logger.debug(f'Conn path plot: first draw: {type(ex).__name__}: {ex}')
                out.put(False)
        threading.Thread(target=work, name='ConnPathFirstDraw', daemon=True).start()
        self._steps_job = self.after(STEP_POLL_MS, self._steps_show, gen, out)

    def _steps_show(self, gen, out):
        self._steps_job = None
        if gen != self._steps_gen or self._steps_dead():
            return
        try:
            done = out.get_nowait()
        except queue.Empty:
            self._steps_job = self.after(STEP_POLL_MS, self._steps_show, gen, out)
            return
        self._opts = None
        self._steps_busy = False
        if done:
            try:
                self._canvas.blit()                         # the made picture into the Tk canvas
            except (tk.TclError, AttributeError) as ex:
                logger.debug(f'Conn path plot: blit: {ex}')
        self.first_drawn = True

    def _read_opts(self) -> dict:
        own = []
        tmp = mirror_of(getattr(self._root_win, '_root_win', self._root_win)).get_stat_CFG_keys()
        if tmp:
            own = list(tmp)
        try:
            days = int(self._last_seen_days_var.get())
        except (ValueError, tk.TclError):
            days = None
        return dict(last_route=self._show_last_route_var.get(), days=days, add_dest=self._show_dest_var.get(),
                    beacon=self._filter_beacon_var.get(), style=self._style_var.get(), own=own)

    def _opt(self, name, var):
        """ a setting: from the copy of the worker step, else the Tk variable (Tk thread) """
        opts = self._opts
        return opts[name] if opts is not None else var()

    def _canvas_draw(self, *args, **kw):
        """ the Tk canvas draws only when the worker does not (a resize while the first picture is made) """
        if self._steps_busy:
            try:
                self.after(STEP_POLL_MS, self._canvas.draw_idle)
            except tk.TclError:
                pass                        # closed: nothing to draw
            return None
        return self._canvas_draw_real(*args, **kw)

    def _refresh_btn(self, event=None):
        self._pos = None
        self._new_seed()
        self._update_Graph()

    def _new_seed(self):
        self._seed = random.randint(1, 10000)

    def _update_Graph(self, event=None):
        self._drawn = True
        if self._steps_busy:
            return                          # R76: the first picture is being made in the worker
        self._init_vars_fm_raw_data()
        self._update_Node_pos()
        if self._pos:
            self._update_node_label()
            # self._update_legend()
            self._plot1.axis('off')
            self._fig.set_facecolor('#191621')
            self._canvas.draw()

    def _init_vars_fm_raw_data(self, data=None):
        """ data: {call: MHEnt} of the port already read (the worker step), else asked here """
        if data is None:
            mh = self._root_win.get_mh()
            if not hasattr(mh, 'get_mh_db_by_port'):
                return
        self._path_data = {}
        self._node_key = []
        self._dest_key = []
        if data is None:
            port = self._port.get()
            data = mh.get_mh_db_by_port(port)
        if not data:
            return
        self._own_calls = []
        # tmp = PORT_HANDLER.ax25_port_settings.get(port, None)
        # S2: the main window's config mirror (root_win is the MH window)
        if self._opts is not None:
            self._own_calls = list(self._opts['own'])
        else:
            tmp = mirror_of(getattr(self._root_win, '_root_win', self._root_win)).get_stat_CFG_keys()
            if tmp:
                self._own_calls = list(tmp)
        last_route = self._opt('last_route', self._show_last_route_var.get)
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
        if self._opts is not None:
            last_seen_var = self._opts['days']
            if last_seen_var is None:
                return
        else:
            try:
                last_seen_var = int(self._last_seen_days_var.get())
            except ValueError:
                return
        add_dest = self._opt('add_dest', self._show_dest_var.get)
        filter_beacon_of_hope = self._opt('beacon', self._filter_beacon_var.get)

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
            layout = self._style_opt.get(self._opt('style', self._style_var.get), None)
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
        self._steps_gen += 1                # a first draw on its way is dropped
        self._plot1.clear()
        self._g.clear()
        self._fig.clear()
        self._canvas.get_tk_widget().destroy()
        del self._canvas
        self.destroy()
