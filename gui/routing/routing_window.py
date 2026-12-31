"""
Routing window (menu Tools > Routing), phase 6.

Areas (top notebook) with sub-tabs:
    Operation     overview, links, destinations, circuits, L3 MHeard / heard NODES
    Network       network views (list, schematic, map), route trace (NRR)
    IP            routes, ARP, announcements, counters, kernel interface, ping
    Diagnostics   frame monitor, change log, counters
    Configuration node & links, parameters, bridge, IP

Threading (BERICHT_PHASE6.md 3):
    reading  – query routing.snapshot (S2 facade, core/routing/routing_ui_port.py): a plain copy of the
               snapshot the routing worker published, no lock in the Tk thread;
    changing – commands routing.* (NETROM-121 stage 1): admin setters, trace, ping, L4 connect and the
               runtime actions; results come back as job_done (Tk thread, command());
               still direct (stage 2): monitor trace, statistics history, debug bundle - AdminRunner.
Life cycle like the APRS monitor (guiAPRSmon.py): guiMain's ToplevelManager calls
tasker() while the window is open; on close the window hands itself to guiMain's
win_gc, stops its runner and the MapView threads, and destroys the Toplevel only
when all of them have ended (all_dead()). No own GC.
"""
import time
from time import perf_counter     # P131: bound once - a test may stand in its own clock for time (monotonic)
import tkinter as tk
from collections.abc import Mapping
from tkinter import ttk, messagebox

from cfg.logger_config import logger
from cfg.popt_config import POPT_CFG
from core.ui_port.plain import thaw
from fnc.str_fnc import get_strTab
from gui.guiToplevelBase import set_popt_icon
from core.routing.debug_const import DEBUG_LIMITS, DEBUG_SWITCHES
from gui.guiMain.ask_again import AskAgain
from gui.guiMain.ui_access import (core_call_result, core_queries_forget, core_query, core_query_async,
                                   core_query_cancel, core_query_then)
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

FAILED_SHOWN_MAX = 120      # characters of a failure's reason in the status line (P131)
ASIDE_AFTER_S = 0.1         # P131: a local snapshot that cost the Tk thread this much is asked aside next time
ASIDE_NODES = 1000          # P131: a table known to hold more nodes is asked aside from the first time
DUTY = 4.0                  # P131: the next snapshot not before DUTY x its cost in the Tk thread
DUTY_ASIDE = 2.0            # P131: ... and DUTY_ASIDE x the helper thread's copy (it holds the GIL meanwhile)
DATA_INTERVAL = 0.5         # s: check for a new published snapshot
KEPT_SNAPS = 16             # PRIO 167: part sets kept for a tab switch (the newest snapshot of each; ~one per tab)
TRACE_INTERVAL = 0.5        # s: collect the frame trace (monitor)
HEALTH_RETRY_S = (2.0, 30.0)  # s: routing.health unknown (NETMAP-LEER): asked again after 2 s, doubling to 30 s
BUSY_MAX_S = 12.0           # PRP-136: busy() without a query out at most this long after the opening


class RoutingWindow:
    def __init__(self, gui_root, _core=None):
        """_core: no longer used (the window talks to the core over the facade only, NETROM-121)"""
        self._getTabStr = lambda str_k: get_strTab(str_k, POPT_CFG.get_guiCFG_language())
        self._gui_root = gui_root
        self._ports_cache = None        # PRIO 98: QueryCache of routing.ports (port_choices), made on first read
        self._opened_at = time.monotonic()     # PRP-136: busy() ends BUSY_MAX_S after this at the latest
        self._present = None            # PRIO 98 (R68): routing.health over query_async, see _ask_health
        self._health_ticket = 0
        self._health_again_at = 0.0     # NETMAP-LEER (R73): unknown (timeout, refusal, no connection) - asked again
        self._health_wait_s = HEALTH_RETRY_S[0]
        # GCV-36 (KOORDINATION>GUI-2-185): a remote login that may not read routing.snapshot (operator / viewer,
        # local_only) - the note line of GCV-20/31 under the tabs instead of empty tables (Nodes, Links ...); the
        # window asks nothing of routing.* then (health here, the tasker), no refusal loop
        from gui.guiMain.ui_access import login_offers
        self._role_locked = login_offers('routing.snapshot') is False
        if not self._role_locked:
            self._ask_health()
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
        self._window.busy = self.busy   # PRP-136: the comparison asks the Toplevel (gui_compare/drive._settle)
        # PRIO 98 (DEV-GUI): the Toplevel destroyed by another way (a helper that destroys raw Toplevels, the main
        # window going): close() as well - else toplevel_manager kept a dead window and the next open lifted it
        self._window.bind('<Destroy>', self._destroyed, add='+')
        set_popt_icon(self._window)     # PRIO 28: cached 64 px logo, was popt.png (2.4 MB) decoded at every open
        self.is_destroyed = False
        self._quit = False
        self._next_data = 0.0
        self._next_trace = 0.0
        self._tab_snap_time = {}            # tab -> time of the snapshot it shows
        # PRIO 98 (200 ms bar): routing.snapshot and routing.frames without waiting in the Tk thread - one
        # query_async each at a time; 0: none open (a client without query_async asks the old way)
        self._snap_ticket = 0
        self._frames_ticket = 0
        self._pending_select = {}           # tab -> item to select once its rows exist
        self.snap = None
        # PRIO 167 (user): the first ask holds the parts of ALL tabs (asked without waiting, one query); the last
        # snapshots are kept, so a tab shown for the first time draws at once from them and the fresh ask follows
        self._prefetched = False
        self._kept_snaps = {}               # parts (frozenset) -> the newest snapshot of these parts
        self._last_tab = None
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
        if self._role_locked:                # GCV-36, see above
            from gui.guiMain.unread_note import role_refused
            role_refused(self, s('rt_win_title'))
            self._cover_tabs(s('rt_win_title'))
        if self._present is False:
            self.set_status(s('rt_no_engine'), 'down')

    def _cover_tabs(self, title: str):
        """ GCV-90: locked for the role - every tab gets the cover of the side pages (GCV-26/36, 'gcv_role_cover'
        with the shared note text) over its empty tables; the note line under the tabs alone is not seen on a tab
        (Nodes, Links ...) that is shown or taken by itself """
        from gui.guiMain.unread_note import role_text
        text = role_text(title)
        for tab in self._tabs.values():
            cover = ttk.Frame(tab, name='gcv_role_cover')
            ttk.Label(cover, text=text, foreground='red', wraplength=520, justify='center',
                      anchor='center').place(relx=0.5, rely=0.4, anchor='center')
            cover.place(relx=0, rely=0, relwidth=1, relheight=1)
            cover.lift()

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
    def gui_root(self):
        return self._gui_root

    @property
    def window(self):
        return self._window

    DEBUG_STATUS_EMPTY = dict({k: v[0] for k, v in DEBUG_LIMITS.items()}, **DEBUG_SWITCHES, file='', categories=[],
                              env=[], frame_calls=[], last_bundle='')

    def debug_status(self, fresh: bool = False) -> dict:
        """ state of the routing debug log (query routing.debug_status); defaults without an answer.
        PRIO 98 (R68): kept per window like routing.ports (the debug tab read it 3 times while it was built and
        at every switch); fresh: after an own change (routing.debug_set) the next read waits for the new state """
        if fresh:
            self._ports().drop('routing.debug_status')
        st = self._ports().get('routing.debug_status', None)
        return dict(self.DEBUG_STATUS_EMPTY, **st) if isinstance(st, Mapping) else dict(self.DEBUG_STATUS_EMPTY)

    def debug_status_read(self):
        """ R80 (PRP-100): the debug state as the core answered it, None while not read (asked without waiting;
        after a refusal, a failure or a timeout asked again by the cache's rules - never defaults shown as the
        state). The same answer object until a new one came (the tab refills only on a new one) """
        cache = self._ports()
        cache.prime('routing.debug_status', None)
        st = cache.get('routing.debug_status', None)
        return st if isinstance(st, Mapping) else None      # the cache's object: the same until a new answer

    def busy(self) -> bool:
        """ PRP-136 (P176, GUI-300): the first answers are not all there yet - routing.health, the first snapshot,
        what the window's query cache was asked (routing.ports, the debug state) - or one of their queries is out.
        The comparison (gui_compare/drive) takes the window only after that: over a slow remote round two equal
        takes of a still empty window counted as settled. A query out: busy until its answer (or its deadline,
        which also calls back) - routing.health stood 11.7 s behind large results on a slow line. Waiting without
        a query out (refused, not sent): at most BUSY_MAX_S after the opening. """
        if getattr(self, '_quit', False):
            return False
        cache = getattr(self, '_ports_cache', None)
        if self._health_ticket or self._snap_ticket or (cache is not None and cache.waiting(out_only=True)):
            return True
        if time.monotonic() - getattr(self, '_opened_at', 0.0) > BUSY_MAX_S:
            return False
        if self._present is None or (self._present and self.snap is None):
            return True
        return cache is not None and cache.waiting()    # routing.ports, routing.debug_status, ... not yet answered

    def debug_status_renew(self):
        """ R80: after an own routing.debug_set the state is asked again without waiting """
        self._ports().invalidate('routing.debug_status')

    def history(self, days: int, done):
        """ statistics history of the last days (slow query routing.history, read part by part);
        done(result, error) in the Tk thread with {hours, events, bad_lines, since, until} """
        got = {'hours': [], 'events': []}

        def part_done(ok, error, result):
            if not ok or not isinstance(result, dict):
                done(None, RuntimeError(error or 'no answer'))
                return
            got['hours'] += result.get('hours', [])
            got['events'] += result.get('events', [])
            for key in ('bad_lines', 'since', 'until'):
                got[key] = result.get(key)
            if result.get('part', 0) + 1 < result.get('parts', 1):
                ask(result['part'] + 1)
            else:
                done(got, None)

        def ask(part):
            if not core_query_then(self, 'routing.history', part_done, days=days, part=part):
                done(None, RuntimeError('not sent (no connection to the core or too many open queries)'))
        ask(0)

    def has_routing(self) -> bool:
        """ this PoPT has a routing engine (query routing.health at the start); asked at once (waits) only if
        its answer is not yet there """
        if getattr(self, '_present', None) is None:
            core_query_cancel(self, getattr(self, '_health_ticket', 0))
            self._health_ticket = 0
            got = core_query(self, 'routing.health')
            if not isinstance(got, Mapping):
                return False            # no answer: unknown, not 'no engine' - the tasker asks again (NETMAP-LEER)
            self._present = bool(got.get('present'))
        return self._present

    def _ask_health(self):
        """ PRIO 98 (200 ms bar, R68): routing.health waited once per opening of the window (5 times in the
        smoke) - now over query_async; the window and its tasker wait for the answer without blocking, a
        has_routing() before it asks the old way. Without query_async: at once as before """
        self._health_ticket = core_query_async(self, 'routing.health', self._health_done)
        if not self._health_ticket:
            self.has_routing()

    def _health_done(self, ok, _error, value):
        self._health_ticket = 0
        if getattr(self, '_quit', False) or self._present is not None:
            return
        if not ok or not isinstance(value, Mapping):
            # NETMAP-LEER (R73, live: core rounds up to 2.5 s, the 0.5 s wait ran out): a timeout, a refusal or a
            # lost connection is 'unknown', never 'no engine' for good - asked again, the wait growing each time
            self._health_again_at = time.monotonic() + self._health_wait_s
            self._health_wait_s = min(self._health_wait_s * 2, HEALTH_RETRY_S[1])
            return
        self._present = bool(value.get('present'))      # only a real answer decides
        if not self._present:
            self.set_status(self._getTabStr('rt_no_engine'), 'down')

    def _health_again(self, now: float):
        """ the tasker: routing.health once more while its answer is unknown """
        if self._present is None and not self._health_ticket and now >= self._health_again_at:
            self._health_again_at = now + self._health_wait_s       # also if this ask is not taken
            self._ask_health()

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
        if getattr(self, '_role_locked', False):
            return ret                              # GCV-36: refused remotely - the note stands, nothing asked
        now = time.monotonic()
        try:
            tab = self.visible_tab()
            if hasattr(tab, 'tasker'):
                ret = tab.tasker() or ret           # e.g. MapView tile loading
            ret = self._ports_tick(now) or ret
            if self._present is None:
                self._health_again(now)
            if not self._present:                   # None: routing.health not yet answered (or unknown)
                return ret
            if now >= self._next_trace and not self._frames_ticket:
                self._next_trace = now + TRACE_INTERVAL
                self._ask_frames()      # PRIO 167 / audit 122 C: never the old way (4 blocking pages) in the Tk thread
            ret = self._fetched() or ret
            if tab is not getattr(self, '_last_tab', None):    # also a window built without __init__ (tests)
                self._last_tab = tab
                ret = self._show_kept(tab) or ret       # PRIO 167: a tab switch draws from a kept snapshot
            if now >= self._next_data and not self._snap_ticket and not self._fetch().busy:
                self._next_data = now + DATA_INTERVAL
                parts = {'status'} | set(getattr(tab, 'parts', ()))
                if not getattr(self, '_prefetched', False):
                    self._prefetched = True
                    parts |= self.all_parts()
                if hasattr(tab, 'update_snapshot'):
                    self._snap_diag().asked(tab)
                if self._fetch_aside():
                    self._fetch().start(lambda: self._timed_aside(parts))
                else:
                    started = perf_counter()
                    asked = self._ask_snapshot(parts)
                    self._tk_cost = perf_counter() - started    # a local any_thread answer: copied here
                    if not asked:
                        ret = self._show_snapshot(tab, self.fetch_snapshot(parts)) or ret
        except tk.TclError:
            return False
        except Exception as ex:
            logger.exception(f'Routing window: {ex}')
        return ret

    def _ports_tick(self, now: float) -> bool:
        """ PRP-136: a refused first read of routing.ports (remote GUI, slow line) is asked again by the cache only
        when someone reads. Until its first real answer the window reads it itself, waiting 2, 4, 8, 16, then 30 s
        between reads (AskAgain - never a query in the tasker's 0.5 s beat on a radio link), and once answered
        never more. Right after each read the config tabs, visible or not, draw their port rows if the ports came
        (they find the fresh value in the cache; a hidden tab's tasker does not run) """
        cache = getattr(self, '_ports_cache', None)
        if getattr(self, '_ports_settled', False) or cache is None or not cache.has('routing.ports'):
            return False                # answered and drawn (or never read): nothing more, no query
        self._ports_now = now
        again = getattr(self, '_ports_again', None)
        if again is None:
            again = self._ports_again = AskAgain(clock=lambda: self._ports_now)     # the tasker's clock
        if not cache.waiting(name='routing.ports'):
            self._ports_settled = True  # the answer came (checked every beat: no query)
        elif not again.due():
            return False
        else:
            self.port_choices()         # over the line only by the cache's rules (no answer yet: asked again)
            if cache.waiting(name='routing.ports'):
                again.failed()          # no answer (yet): the next read after the wait
            else:
                self._ports_settled = True
        drawn = False
        for tab in list(getattr(self, '_tabs', {}).values()):
            came = getattr(tab, 'ports_came', None)
            if callable(came):
                drawn = bool(came()) or drawn
        return drawn

    def _say_failed(self, error):
        """ P131: a failed routing.snapshot in the status line (and on a tab that shows it, e.g. the count line of
        the network tab) - an empty window says why; cleared with the next shown snapshot """
        tr = getattr(self, '_getTabStr', None)
        if not callable(tr) or not callable(getattr(self, 'set_status', None)):
            return                      # a window not built (stand-in): nothing to show on
        text = tr('rt_query_failed').format(reason=str(error or '-')[:FAILED_SHOWN_MAX])
        self._failed_said = True
        self.set_status(text, 'down')
        said = getattr(self.visible_tab(), 'query_failed', None)
        if callable(said):
            said(text)

    # ---- PRIO 131: a big table - copied aside, asked as often as the Tk thread can afford ------------------------
    def _fetch(self):
        fetch = getattr(self, '_snap_fetch', None)
        if fetch is None:
            from gui.routing.snap_fetch import SnapFetch
            fetch = self._snap_fetch = SnapFetch()
        return fetch

    def _fetch_aside(self) -> bool:
        """ the local snapshot cost the Tk thread more than ASIDE_AFTER_S: asked in the helper thread (a remote
        client's answer comes over the wire, its copy is made in the client's poll - nothing to win there) """
        from gui.guiMain.ui_access import remote
        status = (getattr(self, 'snap', None) or {}).get('status') or {}
        known = status.get('num_nodes') if isinstance(status, Mapping) else None
        big = isinstance(known, int) and known > ASIDE_NODES        # an earlier snapshot told the table's size
        if (getattr(self, '_tk_cost', 0.0) > ASIDE_AFTER_S or big) and not remote(self):
            self._aside = True
        return getattr(self, '_aside', False)

    def _timed_aside(self, parts):
        """ helper thread: the snapshot and how long it took (the table is still big: stay aside) """
        started = perf_counter()
        snap = self._as_snapshot(self._client_query(parts))
        return snap, perf_counter() - started

    def _client_query(self, parts):
        """ helper thread: routing.snapshot of the local client (any_thread query, R73) """
        from gui.guiMain.ui_access import client_of
        return client_of(self).query('routing.snapshot', parts=sorted(parts))

    def _fetched(self) -> bool:
        """ Tk thread: the helper thread's snapshot, if it is there """
        got = self._fetch().poll() if getattr(self, '_snap_fetch', None) is not None else None
        if got is None:
            return False
        ok, value = got
        if not ok:
            self._snap_diag().refused(self.visible_tab(), value)
            self._say_failed(value)
            return False
        snap, work_s = value
        self._tk_cost = 0.0             # asked aside: the Tk thread paid only for drawing
        self._aside = work_s >= ASIDE_AFTER_S / 2       # a table that got small again: back to the plain way
        self._next_data = max(getattr(self, '_next_data', 0.0), time.monotonic() + DUTY_ASIDE * work_s)
        return self._show_snapshot(self.visible_tab(), snap)

    def _pace(self, drawn_s: float):
        """ the next ask not before DUTY times what this one cost the Tk thread: it stays free for the user """
        spent = getattr(self, '_tk_cost', 0.0) + drawn_s
        self._next_data = max(getattr(self, '_next_data', 0.0), time.monotonic() + DUTY * spent)

    def _snap_diag(self):
        """ PRIO 131: why a tab shows no snapshot, in the log (gui/routing/snap_diag.py) """
        diag = getattr(self, '_diag', None)
        if diag is None:
            from gui.routing.snap_diag import SnapDiag
            diag = self._diag = SnapDiag()
        return diag

    def all_parts(self) -> set:
        """ PRIO 167: the snapshot parts of every tab of the window (the first ask) """
        return {'status'} | {part for tab in getattr(self, '_tabs', {}).values() for part in getattr(tab, 'parts', ())}

    def _keep(self, snap):
        """ PRIO 167: keep a received snapshot for a later tab switch - the newest one per part set (the first ask
        with every part stays until a newer one of all parts comes), at most KEPT_SNAPS sets """
        kept = getattr(self, '_kept_snaps', None)
        if kept is None or not isinstance(snap, Mapping) or not isinstance(snap.get('parts'), frozenset):
            return
        old = kept.pop(snap['parts'], None)
        if old is not None and (old.get('time') or 0.0) > (snap.get('time') or 0.0):
            snap = old                                  # a kept one shown again: the newer stays
        kept[snap['parts']] = snap                      # dicts keep the order: the last kept last
        while len(kept) > KEPT_SNAPS:
            kept.pop(next(iter(kept)))

    def _show_kept(self, tab) -> bool:
        """ PRIO 167: the newest kept snapshot holding the tab's parts, shown on the tab just switched to (it may be
        a few seconds old; the next ask brings the fresh one) """
        if not hasattr(tab, 'update_snapshot'):
            return False
        parts = {'status'} | set(getattr(tab, 'parts', ()))
        kept = getattr(self, '_kept_snaps', None) or {}
        snap = max((kept[have] for have in kept if parts <= have), key=lambda one: one.get('time') or 0.0,
                   default=None)
        if snap is None or (snap.get('time') or 0.0) < (getattr(self, '_tab_snap_time', {}).get(tab) or 0.0):
            return False                                # never an older one than the tab shows
        self._next_data = 0.0                           # and the fresh snapshot at once
        return self._show_snapshot(tab, snap)

    def _show_snapshot(self, tab, snap) -> bool:
        """ a snapshot to the visible tab if it holds the tab's parts and is new (or the tab is dirty) """
        parts = {'status'} | set(getattr(tab, 'parts', ()))
        if snap is not None:
            self._keep(snap)
        if not hasattr(tab, 'update_snapshot'):
            return False
        if snap is None:
            self._snap_diag().empty(tab)
            return False
        if not parts <= snap['parts']:
            self._snap_diag().missing(tab, parts - snap['parts'], snap)
            return False
        if snap['time'] == self._tab_snap_time.get(tab) and not getattr(tab, 'dirty', False):
            return False
        self._tab_snap_time[tab] = snap['time']
        self.snap = snap
        tab.dirty = False
        started = time.monotonic()
        tab.update_snapshot(snap)
        drawn = time.monotonic() - started
        self._snap_diag().shown(tab, snap, drawn, getattr(self, '_tk_cost', 0.0))
        self._pace(drawn)
        self._say_cut(tab, parts, snap)
        if getattr(self, '_failed_said', False):
            self._failed_said = False
            self.set_status('')
        if tab in self._pending_select:
            tab.select_item(self._pending_select.pop(tab))
        return True

    def _say_cut(self, tab, parts, snap):
        """ user find R83 (remote GUI): parts the core left empty for the net (routing.snapshot parts_cut, the
        answer would be too big) - said once per tab and set of parts in the status line, not shown as empty data """
        cut = tuple(sorted(set(snap.get('parts_cut') or ()) & set(parts)))
        shortened = snap.get('lists_cut') if isinstance(snap.get('lists_cut'), dict) else {}
        short = tuple(sorted(path for part in parts for path in (shortened.get(part) or ())))
        said = getattr(self, '_cut_said', None)
        if said is None:
            said = self._cut_said = {}
        if said.get(tab) == (cut, short):
            return
        said[tab] = (cut, short)
        if cut:
            self.set_status(self._getTabStr('rt_parts_cut').format(parts=', '.join(cut)), 'down')
        elif short:     # KOORDINATION>GUI-321: the core kept the settings, only long lists are shorter
            self.set_status(self._getTabStr('rt_lists_cut').format(parts=', '.join(short)), '')

    def _ask_snapshot(self, parts) -> bool:
        """ routing.snapshot over query_async; False: not possible, the caller asks the old way """
        self._snap_ticket = core_query_async(self, 'routing.snapshot', self._snapshot_done, parts=sorted(parts))
        return bool(self._snap_ticket)

    def _snapshot_done(self, ok, _error, value):
        """ Tk thread (collector round): the answer to _ask_snapshot - shown on the tab visible now """
        self._snap_ticket = 0
        if self._quit:
            return
        if not ok:
            self._snap_diag().refused(self.visible_tab(), _error)       # PRIO 131: was dropped without a word
            self._say_failed(_error)
            return
        try:
            nodes = value.get('nodes') if isinstance(value, Mapping) else None
            if isinstance(nodes, (list, tuple)) and len(nodes) > ASIDE_NODES and \
                    self._fetch().start(lambda v=value: (self._as_snapshot(v), 0.0)):
                return      # PRIO 167: a big table's copy (thaw, 0.2 s at x10) in the helper thread; _fetched shows it
            started = perf_counter()
            snap = self._as_snapshot(value)
            self._tk_cost = getattr(self, '_tk_cost', 0.0) + perf_counter() - started
            self._show_snapshot(self.visible_tab(), snap)
        except tk.TclError:
            pass
        except Exception as ex:
            logger.exception(f'Routing window: {ex}')

    def _ask_frames(self) -> bool:
        """ routing.frames since the monitor's last frame over query_async; False: no client now (next tick) """
        self._frames_ticket = core_query_async(self, 'routing.frames', self._frames_done, since=self.monitor.seq)
        return bool(self._frames_ticket)

    def _frames_done(self, ok, _error, value):
        """ Tk thread: new frames to the monitor; more waiting in the core: asked again at the next tick """
        self._frames_ticket = 0
        if self._quit or not ok or not isinstance(value, Mapping):
            return
        value = thaw(value)             # a frozen answer (MappingProxyType) counts like a dict (GUI-2>GUI-48)
        try:
            self.monitor.feed(self._as_frames(value), decode=self.visible_tab() is self.monitor)
        except tk.TclError:
            pass
        except Exception as ex:
            logger.exception(f'Routing window: {ex}')
        if value.get('more'):
            self._next_trace = 0.0

    @staticmethod
    def _as_snapshot(snap):
        if not isinstance(snap, Mapping):
            return None
        snap = thaw(snap)               # own copy: a frozen snapshot is read, never written (GUI-2>GUI-48)
        snap['parts'] = frozenset(snap.get('parts') or ())
        return snap

    @staticmethod
    def _as_frames(got: dict) -> list:
        return [(e['seq'], e['time'], e['dir'], e['call'], e['port'], bytes.fromhex(e['raw']))
                for e in got.get('entries', [])]

    def fetch_snapshot(self, parts):
        """ routing.snapshot of these parts (plain copy); parts back as frozenset, None until published """
        return self._as_snapshot(core_query(self, 'routing.snapshot', parts=sorted(parts)))

    def link_addresses(self) -> dict:
        """ AXIP addresses and full texts of the links (admin query routing.link_addresses), {} without """
        cache = self._ports()           # PRIO 167: read at every snapshot of the links tab - kept, renewed aside;
        cache.prime('routing.link_addresses', {})       # until the first answer: {} ('…'), never a wait
        got = cache.get('routing.link_addresses', {})
        return got if isinstance(got, Mapping) else {}

    def port_choices(self) -> dict:
        """ {port_id: (name, type)} of the ports that can carry routing (query routing.ports) """
        rows = self._ports().get('routing.ports', None)
        return {int(k): tuple(v) for k, v in rows.items()} if isinstance(rows, Mapping) else {}   # frozen too

    def _ports(self):
        """ PRIO 98 (200 ms bar, R67): the tabs and link dialogs read routing.ports again and again (21 waits in
        the smoke), the ports change seldom - kept per window (QueryCache): the first read (A15: without waiting), later reads
        get the kept answer and renew it over query_async after MAX_AGE_S """
        if getattr(self, '_ports_cache', None) is None:      # also a window built without __init__ (tests)
            from gui.guiMain.ui_query_cache import QueryCache

            def ask(name, default, **args):
                value = core_query(self, name, **args)
                return default if value is None else value
            # A15 (N165, R83): the first read waits neither - None until the answer, _ports_tick draws it then
            self._ports_cache = QueryCache(ask, lambda name, args, done: core_query_async(self, name, done, **args),
                                           lambda ticket: core_query_cancel(self, ticket), first_async=True)
        return self._ports_cache

    def ask_async(self, name: str, done, **args) -> int:
        """ a query without waiting for the tabs (PRIO 112: linkprobe.requests of the link list); done(ok, error,
            value) in the Tk thread, 0 if not sent """
        if self._quit:
            return 0
        return core_query_async(self, name, done, **args)

    def open_linkprobe(self, requests: bool = False):
        """ PRIO 112: the window of the quiet link probe (requests, known measurers, blocked calls) """
        self._gui_root.toplevel_manager.open_linkprobe_win(requests=requests)

    # ---- actions ----------------------------------------------------------------------------
    def command(self, name: str, done_text: str = '', on_done=None, **args) -> int:
        """A command routing.* (S2 facade); on_done(result, error) in the Tk thread, the error text also in the
        status line. A refusal at once (no core, wrong value) counts as an error."""
        def finished(ok, error, result=None):
            if not ok:
                text = error or self._getTabStr('rt_action_failed')
                self.set_status(f"{self._getTabStr('rt_action_failed')}: {text}", 'down')
                if on_done is not None:
                    on_done(None, RuntimeError(text))
                return
            if done_text:
                self.set_status(done_text, 'up')
            if on_done is not None:
                on_done(result, None)
            self._next_data = 0.0
        job = core_call_result(self, name, finished, **args)
        if not job:
            finished(False, f'{name}: not sent')
        return job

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

    def own_station_calls(self) -> list:
        """ calls of the own stations (query routing.stations) """
        cache = self._ports()           # PRIO 98 (R68): kept per window like routing.ports
        cache.prime('routing.stations', None)       # PRP-101: sent at once without waiting; [] until it came
        calls = cache.get('routing.stations', None)
        return sorted(str(c) for c in calls) if isinstance(calls, (list, tuple)) else []     # frozen too

    def l4_calls(self) -> dict:
        """ PRIO 165: {'calls', 'node', 'sysop'} - the own calls an L4 connect may start from (query
        routing.l4_calls, kept like routing.stations); a core without that query: the station calls """
        cache = self._ports()
        # PRP-101 (GUI-269, remote GUI: up to 1.5 s Tk rounds): never a wait in the Tk thread - the query goes out
        # without waiting; until its answer 'pending' (the menus then read the calls each time they open)
        cache.prime('routing.l4_calls', None)
        got = cache.get('routing.l4_calls', None)
        if not isinstance(got, Mapping) or not isinstance(got.get('calls'), (list, tuple)):
            calls = self.own_station_calls()
            return {'calls': calls, 'node': '', 'sysop': '', 'pending': not calls}
        return {'calls': sorted(str(c) for c in got['calls']), 'node': str(got.get('node') or ''),
                'sysop': str(got.get('sysop') or '')}

    def check_route(self, call: str):
        """One NRR over the best way (TNN 'NODES <call>'), then the route trace of this
        destination, where the answer appears (right-click menus of the destination lists)."""
        if not call:
            return

        def done(result, error):
            if error is not None or result is None:
                return
            _uid, err = result
            self.set_status(err or self._getTabStr('rt_done_nrr_sent').format(dest=call), 'down' if err else '')
        self.command('routing.trace', dest=call, on_done=done)
        self.show('network', 'trace', select=call)

    def l4_connect(self, own_call: str, dest: str):
        """command routing.l4_connect (the core opens the session); the channel switch happens back in the
        Tk thread."""
        def done(result, error):
            if error is not None or result is None:
                if error is not None:
                    messagebox.showerror('NET/ROM', str(error), parent=self._window)
                return
            channel, msg = result
            self.set_status(msg, 'up')
            if channel is None:
                return
            try:
                self._gui_root.switch_channel(channel)
            except Exception as ex:   # noqa: BLE001 - the L4 session stands; only the view did not follow
                logger.warning(f'Routing window: L4 session to {dest} up, channel switch to {channel} failed: {ex!r}')
        from gui.routing.node_menu import remember_l4
        remember_l4(own_call)               # PRIO 165: the default of the next L4 menu
        self.command('routing.l4_connect', own_call=own_call, dest=dest, on_done=done)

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
        core_queries_forget(self)           # open query_async tickets: no answer after this
        if getattr(self, '_ports_cache', None) is not None:
            self._ports_cache.close()
        self._snap_ticket = self._frames_ticket = 0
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

    def _destroyed(self, event):
        if event.widget is self._window and not self._quit:
            self.close()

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
