"""
Routing window (menu Tools > Routing), phase 6.

Areas (top notebook) with sub-tabs:
    Operation     overview, links, destinations, circuits, L3 MHeard / heard NODES
    Network       network views (list, schematic, map), route trace (NRR)
    IP            routes, ARP, announcements, counters, kernel interface, ping
    Diagnostics   frame monitor, change log, counters
    Configuration node & links, parameters, bridge, IP

Threading (BERICHT_PHASE6.md 3):
    reading  – engine.want_snapshot(parts) + engine.latest_snapshot(): a finished copy
               published by the routing worker, no lock in the Tk thread;
    changing – RoutingAdmin / l4_connect / route_trace / ip_ping run in the window's
               AdminRunner thread, results come back in tasker() (Tk thread);
               runtime actions without persistence go through engine.post().
Life cycle like the APRS monitor (guiAPRSmon.py): guiMain's ToplevelManager calls
tasker() while the window is open; on close the window hands itself to guiMain's
win_gc, stops its runner and the MapView threads, and destroys the Toplevel only
when all of them have ended (all_dead()). No own GC.
"""
import time
import tkinter as tk
from tkinter import ttk, messagebox

from cfg.logger_config import logger
from cfg.popt_config import POPT_CFG
from fnc.str_fnc import get_strTab
from gui.guiToplevelBase import set_popt_icon
from gui.routing.admin_runner import AdminRunner
from gui.routing.tab_circuits import CircuitsTab
from gui.routing.tab_config import ConfigTab
from gui.routing.tab_heard import HeardTab
from gui.routing.tab_ip import IpTabs
from gui.routing.tab_links import LinksTab
from gui.routing.tab_monitor import MonitorTab, ChangeLogTab, CountersTab
from gui.routing.tab_network import NetworkTab
from gui.routing.tab_nodes import NodesTab
from gui.routing.tab_overview import OverviewTab
from gui.routing.tab_trace import TraceTab
from gui.routing.tab_check import CheckTab
from gui.routing.tab_traffic import TrafficTab
from gui.routing.tab_stats import StatsTab
from gui.routing.tab_debug import DebugTab

DATA_INTERVAL = 0.5         # s: check for a new published snapshot
TRACE_INTERVAL = 0.5        # s: collect the frame trace (monitor)


class RoutingWindow:
    def __init__(self, gui_root, popt_handler):
        self._getTabStr = lambda str_k: get_strTab(str_k, POPT_CFG.get_guiCFG_language())
        self._gui_root = gui_root
        self._popt = popt_handler
        self._engine = popt_handler.get_routing_engine()
        self.runner = AdminRunner()
        main_win = gui_root.main_win
        self._window = tk.Toplevel(main_win)
        self._window.title(self._getTabStr('rt_win_title'))
        # fits small screens (e.g. 1366x613 netbooks): never larger than the screen
        width = min(1280, self._window.winfo_screenwidth() - 40)
        height = min(760, self._window.winfo_screenheight() - 60)
        self._window.geometry(f'{width}x{height}+{main_win.winfo_x()}+{main_win.winfo_y()}')
        self._window.minsize(900, 480)
        self._window.protocol('WM_DELETE_WINDOW', self.close)
        set_popt_icon(self._window)     # PRIO 28: cached 64 px logo, was popt.png (2.4 MB) decoded at every open
        self.is_destroyed = False
        self._quit = False
        self._next_data = 0.0
        self._next_trace = 0.0
        self._tab_snap_time = {}            # tab -> time of the snapshot it shows
        self._pending_select = {}           # tab -> item to select once its rows exist
        self.snap = None
        # status line (bottom): result of the last action
        self._status_var = tk.StringVar(self._window, value='')
        status = ttk.Label(self._window, textvariable=self._status_var, anchor='w')
        status.pack(side=tk.BOTTOM, fill=tk.X, padx=6, pady=(0, 4))
        self._areas = ttk.Notebook(self._window)
        self._areas.pack(fill=tk.BOTH, expand=True, padx=4, pady=4)
        self._tabs = {}             # (area, sub) -> tab
        self._sub = {}              # area -> sub notebook
        s = self._getTabStr
        self._add_area('operation', s('rt_area_operation'), [
            ('overview', s('rt_tab_overview'), OverviewTab),
            ('links', s('rt_tab_links'), LinksTab),
            ('nodes', s('rt_tab_nodes'), NodesTab),
            ('circuits', s('rt_tab_circuits'), CircuitsTab),
            ('heard', s('rt_tab_heard'), HeardTab),
        ])
        self._add_area('network', s('rt_area_network'), [
            ('net', s('rt_tab_network'), NetworkTab),
            ('trace', s('rt_tab_trace'), TraceTab),
            ('check', s('rt_tab_check'), CheckTab),
        ])
        self._add_area('ip', s('rt_area_ip'), [('ip', None, IpTabs)])
        self._add_area('diag', s('rt_area_diag'), [
            ('monitor', s('rt_tab_monitor'), MonitorTab),
            ('changes', s('rt_tab_changes'), ChangeLogTab),
            ('counters', s('rt_tab_counters'), CountersTab),
            ('traffic', s('rt_tab_traffic'), TrafficTab),
            ('stats', s('rt_tab_stats'), StatsTab),
            ('debug', s('rt_tab_debug'), DebugTab),
        ])
        self._add_area('config', s('rt_area_config'), [('config', None, ConfigTab)])
        self.monitor = self._tabs[('diag', 'monitor')]
        gui_root.toplevel_manager.routingTab_win = self
        if self._engine is None:
            self.set_status(s('rt_no_engine'), 'down')

    def _add_area(self, area: str, title: str, tabs: list):
        """tabs: (key, title, class). A single tab with title None fills the area itself."""
        if len(tabs) == 1 and tabs[0][1] is None:
            key, _title, cls = tabs[0]
            tab = cls(self._areas, self)
            self._areas.add(tab, text=title)
            self._tabs[(area, key)] = tab
            return
        sub = ttk.Notebook(self._areas)
        self._areas.add(sub, text=title)
        self._sub[area] = sub
        for key, tab_title, cls in tabs:
            tab = cls(sub, self)
            sub.add(tab, text=tab_title)
            self._tabs[(area, key)] = tab

    # ---- properties used by the tabs ----------------------------------------------
    @property
    def engine(self):
        return self._engine

    @property
    def popt(self):
        return self._popt

    @property
    def gui_root(self):
        return self._gui_root

    @property
    def window(self):
        return self._window

    def admin(self):
        return self._engine.admin if self._engine is not None else None

    def set_status(self, text: str, tag: str = ''):
        stamp = time.strftime('%H:%M:%S')
        self._status_var.set(f'{stamp}  {text}' if text else '')

    # ---- tab handling --------------------------------------------------------------------
    def visible_tab(self):
        try:
            area_widget = self._areas.nametowidget(self._areas.select())
        except (tk.TclError, KeyError):
            return None
        for area, sub in self._sub.items():
            if sub is area_widget:
                try:
                    tab_widget = sub.nametowidget(sub.select())
                except (tk.TclError, KeyError):
                    return None
                return tab_widget
        return area_widget

    def show(self, area: str, key: str = '', select: str = '', sort: str = ''):
        """Switch to a tab (used by the status views: click on a line). sort: column the tab sorts by, most
        first (PRIO 10: 'locks' from the system schema)."""
        tab = self._tabs.get((area, key)) or next((t for (a, _k), t in self._tabs.items() if a == area), None)
        if tab is None:
            return
        for (a, _k), t in self._tabs.items():
            if t is tab:
                if a in self._sub:
                    self._areas.select(self._sub[a])
                    self._sub[a].select(tab)
                else:
                    self._areas.select(tab)
                break
        if select and hasattr(tab, 'select_item'):
            self._pending_select[tab] = select
            tab.select_item(select)
        if sort and hasattr(tab, 'sort_by_column'):
            tab.sort_by_column(sort)
        self._next_data = 0.0

    # ---- tasker (Tk thread, called by guiMain's ToplevelManager / win_gc) ------------------
    def tasker(self) -> bool:
        if self._quit:
            if not self.is_destroyed and self.all_dead():
                self.is_destroyed = True
                try:
                    self._window.destroy()
                except tk.TclError:
                    pass
            return False
        ret = self.runner.poll()
        now = time.monotonic()
        try:
            tab = self.visible_tab()
            if hasattr(tab, 'tasker'):
                ret = tab.tasker() or ret           # e.g. MapView tile loading
            if self._engine is None:
                return ret
            if now >= self._next_trace:
                self._next_trace = now + TRACE_INTERVAL
                self.monitor.collect(self._engine, decode=tab is self.monitor)
            if now >= self._next_data:
                self._next_data = now + DATA_INTERVAL
                parts = {'status'} | set(getattr(tab, 'parts', ()))
                self._engine.want_snapshot(*parts)
                snap = self._engine.latest_snapshot()
                if snap is not None and parts <= snap['parts'] and hasattr(tab, 'update_snapshot') \
                        and (snap['time'] != self._tab_snap_time.get(tab) or getattr(tab, 'dirty', False)):
                    self._tab_snap_time[tab] = snap['time']
                    self.snap = snap
                    tab.dirty = False
                    tab.update_snapshot(snap)
                    if tab in self._pending_select:
                        tab.select_item(self._pending_select.pop(tab))
                    ret = True
        except tk.TclError:
            return False
        except Exception as ex:
            logger.exception(f'Routing window: {ex}')
        return ret

    # ---- actions ----------------------------------------------------------------------------
    def engine_call(self, action: str, arg1, arg2):
        if self._engine is not None:
            self._engine.post('gui', action, arg1, arg2)

    def submit(self, fnc, *args, done_text: str = '', on_done=None, **kwargs):
        """Run a blocking call in the runner thread; report the result in the status line."""
        def finished(result, error):
            if error is not None:
                self.set_status(f"{self._getTabStr('rt_action_failed')}: {error}", 'down')
                problems = getattr(error, 'problems', None)
                if on_done is not None:
                    on_done(None, error)
                elif problems is None:
                    messagebox.showerror(self._getTabStr('rt_win_title'), str(error), parent=self._window)
                return
            if done_text:
                self.set_status(done_text, 'up')
            if on_done is not None:
                on_done(result, None)
            self._next_data = 0.0
        self.runner.submit(fnc, *args, on_done=finished, **kwargs)

    # ---- PRIO 67 stage 2: right-click actions that only show or filter ------------------------
    def show_node(self, call: str):
        """Netz › Netzübersicht with this node selected"""
        if call:
            self.show('network', 'net', select=call)

    def monitor_node(self, call: str):
        """Diagnose › Monitor with only the frames of this node (its Link/Node filter)"""
        if call:
            self.monitor.filter_node(call)
            self.show('diag', 'monitor')

    def station_monitor(self, call: str):
        from gui.gui_classes.guiCL_row_menu import open_station_monitor
        open_station_monitor(self._gui_root, call)

    @staticmethod
    def own_station_calls() -> list:
        return sorted(POPT_CFG.get_stat_CFGs().keys())

    def check_route(self, call: str):
        """One NRR over the best way (TNN 'NODES <call>'), then the route trace of this
        destination, where the answer appears (right-click menus of the destination lists)."""
        if self._engine is None or not call:
            return

        def done(result, error):
            if error is not None or result is None:
                return
            _uid, err = result
            self.set_status(err or self._getTabStr('rt_done_nrr_sent').format(dest=call), 'down' if err else '')
        self.submit(self._engine.route_trace, call, 'GUI', '', on_done=done)
        self.show('network', 'trace', select=call)

    def l4_connect(self, own_call: str, dest: str):
        """engine.l4_connect() takes the DB lock and creates the session: runner thread;
        the channel switch happens back in the Tk thread."""
        if self._engine is None:
            return

        def done(result, error):
            if error is not None or result is None:
                return
            session, msg = result
            if session is None:
                messagebox.showerror('NET/ROM', msg, parent=self._window)
                return
            self.set_status(msg, 'up')
            try:
                self._gui_root.switch_channel(session.ch_index)
            except Exception as ex:   # noqa: BLE001 - the L4 session stands; only the view did not follow
                logger.warning(f'Routing window: L4 session to {dest} up, channel switch '
                               f'to {getattr(session, "ch_index", "?")} failed: {ex!r}')
        self.submit(self._engine.l4_connect, own_call, dest, on_done=done)

    # ---- window -------------------------------------------------------------------------------
    def lift(self):
        try:
            self._window.deiconify()
            self._window.lift()
        except tk.TclError:
            pass

    def add_win_gc(self, win):
        """Child dialogs are released through guiMain's window GC (Tk thread)."""
        self._gui_root.add_win_gc(win)

    def close(self):
        if self._quit:
            return
        self._quit = True
        try:
            self._window.withdraw()
        except tk.TclError:
            pass
        self.runner.stop()
        for tab in self._tabs.values():
            if hasattr(tab, 'destroy_win'):
                tab.destroy_win()           # MapView: running = False, threads to the thread GC
        if self._gui_root.toplevel_manager.routingTab_win is self:
            self._gui_root.toplevel_manager.routingTab_win = None
        # the Toplevel is destroyed in tasker() once all threads have ended
        self._gui_root.add_win_gc(self)

    def destroy(self):
        self.close()

    def destroy_win(self):
        self.close()

    def all_dead(self) -> bool:
        if self.runner.is_alive():
            return False
        for tab in self._tabs.values():
            if hasattr(tab, 'all_dead') and not tab.all_dead():
                return False
        return True
