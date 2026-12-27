import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""
Testwache R73 (KOORDINATION, PRIO, push blocker): the GUI gets its data also from a slow core. Live a window stayed
empty for good while the core's tasker had rounds of 2.5 s. Blind test against the behaviour (not the diffs of
DEV-Core / DEV-GUI): a real LocalClient and collector (tests/round_world) whose core tasker sleeps SLOW_S before each
round; the window keeps reading as it does in its loop (one read per GUI round, the collector drained). Expected:
after at most DEADLINE_S every window shows the data, even when the first answers come too late.
Counter-check: the same windows with a fast core (round_world as it is) show the data at once.
Tk-free; calls MD<n>xxx only.
"""
import time
import unittest
from types import SimpleNamespace
from unittest import mock

from gui.guiMH import mh_facade
from gui.guiMain import ui_round
from round_world import RoundWorld

SLOW_S = 2.5            # one round of the core's tasker, as live
DEADLINE_S = 20.0       # at most this long until every window shows its data
GUI_ROUND_S = 0.25      # the window reads this often (its own loop), the collector drains in between


class SlowWorld(RoundWorld):
    slow_s = SLOW_S

    def _tasker_loop(self):
        self.core.ui_tasker_thread = __import__('threading').current_thread()
        while not self._stop.is_set():
            if self._stop.wait(self.slow_s):
                break
            self.core.ui_events.drain_owned()
            self.core.ui_jobs.run_fast()


class LateFirstWorld(SlowWorld):
    """ the first answers come very late (one round of FIRST_S), then rounds of SLOW_S """
    slow_s = SLOW_S
    first_s = 6.0

    def _tasker_loop(self):
        self.core.ui_tasker_thread = __import__('threading').current_thread()
        wait = self.first_s
        while not self._stop.is_set():
            if self._stop.wait(wait):
                break
            wait = self.slow_s
            self.core.ui_events.drain_owned()
            self.core.ui_jobs.run_fast()


class FastWorld(SlowWorld):
    slow_s = 0.003


def until(world, read, ok, deadline=DEADLINE_S):
    """ the window's loop: read, drain the collector, again - until ok(value) or the deadline; returns the reads """
    seen, end = [], time.monotonic() + deadline
    while time.monotonic() < end:
        try:
            val = read()
        except Exception as ex:        # noqa: BLE001 - a read that raises shows nothing this round
            val = ex
        seen.append(val)
        if not isinstance(val, Exception) and ok(val):
            return True, seen
        world.main.ui_collector.drain()
        time.sleep(GUI_ROUND_S)
    return False, seen


def short(seen):
    return [type(v).__name__ if isinstance(v, Exception) else (repr(v)[:40]) for v in seen[-3:]]


LIST_ARGS = {'sort': (str, 'last'), 'reverse': (bool, False), 'port_id': (int, -1), 'offset': (int, 0),
             'limit': (int, 500)}


class _Windows:
    World = SlowWorld

    def world(self, answers):
        return self.World(self, answers)

    def test_round_query(self):
        """ the generic way every round window takes (gui/guiMain/ui_round.RoundQuery) """
        w = self.world({'tw.rows': lambda core: [{'call': 'MD1AAA'}]})
        q = ui_round.RoundQuery(w.main, 'tw.rows')
        self.addCleanup(q.close)
        ok, seen = until(w, q.get, lambda v: bool(v))
        self.assertTrue(ok, f'RoundQuery still empty after {DEADLINE_S} s: {short(seen)} error={q.error!r}')

    def test_round_query_on_answer(self):
        """ a window that draws in on_answer gets its rows too """
        drawn = []
        w = self.world({'tw.rows': lambda core: [{'call': 'MD1AAA'}]})
        q = ui_round.RoundQuery(w.main, 'tw.rows', on_answer=drawn.append)
        self.addCleanup(q.close)
        ok, seen = until(w, lambda: (q.get(), drawn)[1], lambda d: any(d))
        self.assertTrue(ok, f'on_answer never drew rows: {short(seen)}')

    def test_mh(self):
        rows = [{'call': 'MD1XA', 'port_id': 0, 'last_seen': 1700000100.0, 'first_seen': 1700000000.0}]
        w = self.world({
            'mh.list': (lambda core, sort, reverse, port_id, offset, limit:
                        {'total': 1, 'offset': 0, 'rows': rows}, LIST_ARGS),
            'mh.axip': (lambda core, port_id: [], {'port_id': (int, -1)}),
            'dama.ports': lambda core: [],
            'mh.alarm_cfg': lambda core: {}})
        clock = [0.0]
        mh = mh_facade.FacadeMH(w.main.ui_client, clock=lambda: clock[0], owner=w.main)

        def read():
            clock[0] += 2.0                                   # the MH window refreshes every 2 s
            return [e.own_call for e in mh.get_sort_mh_entry().values()]
        ok, seen = until(w, read, lambda calls: 'MD1XA' in calls)
        self.assertTrue(ok, f'MH stays empty: {short(seen)}')

    def test_routing_ports(self):
        from gui.routing.routing_window import RoutingWindow
        w = self.world({'routing.ports': lambda core: {'1': ['AXIP', 'AXIP']}})
        win = RoutingWindow.__new__(RoutingWindow)
        win._gui_root, win._ports_cache = w.main, None
        ok, seen = until(w, win.port_choices, lambda v: bool(v))
        self.assertTrue(ok, f'routing ports stay empty: {short(seen)}')

    def test_ft_manager(self):
        from gui.ft.guiFT_Manager import FileTransferManager
        row = {'key': 'k1', 'dir': 'TX', 'call': 'MD2ABC', 'name': 'a.txt', 'proto': 'YAPP', 'bar': '', 'rest': '',
               'state': 'ft_state_run'}
        w = self.world({'ft.rows': lambda core: [dict(row)], 'ft.paths': lambda core: {'log_file': 'x.log'}})
        win = FileTransferManager.__new__(FileTransferManager)
        win._owner, win._paths = w.main, {}
        win.winfo_exists = lambda: True
        win.shown = []
        win._show_active = lambda rows: win.shown.append([r['key'] for r in rows or []])
        win._rows_round, win._paths_round = win._round_queries()
        win._ask_bar = mock.Mock()
        self.addCleanup(win._rows_round.close)
        self.addCleanup(win._paths_round.close)

        def read():
            win._refresh_active()
            win._paths_round.get()
            return win.shown
        ok, seen = until(w, read, lambda shown: any('k1' in s for s in shown))
        self.assertTrue(ok, f'FT manager stays empty: {win.shown[-3:]}')

    def _routing_window(self, w):
        """ the routing window as it opens (Tk-free): _ask_health, then its tasker in every GUI round; the visible
        tab is the network tab (its parts), its update_snapshot records what it is given """
        from gui.routing.routing_window import RoutingWindow
        from gui.routing.tab_network import NetworkTab
        win = RoutingWindow.__new__(RoutingWindow)
        win._gui_root, win._ports_cache, win._quit = w.main, None, False
        win._present, win._health_ticket = None, 0
        win._getTabStr = lambda key: key
        win.set_status = mock.Mock()
        win.runner = mock.Mock(poll=mock.Mock(return_value=False))
        win.is_destroyed = False
        win._next_trace, win._frames_ticket = float('inf'), 0
        win._next_data, win._snap_ticket = 0.0, 0
        win._tab_snap_time, win._pending_select = {}, {}
        class Tab:                     # hashable like a widget (the window keys its snapshot times by tab)
            parts, dirty = NetworkTab.parts, False

            def __init__(self):
                self.got = []

            def update_snapshot(self, snap):
                self.got.append(snap)
        tab = Tab()
        win.visible_tab = lambda: tab
        win.monitor = mock.Mock(seq=0)
        return win, tab

    def test_routing_window_net_tab_after_late_health(self):
        """ KOORDINATION (live symptom): routing.health answers too late, the network tab must still get data """
        snap = {'time': 1.0, 'parts': ['status'] + list(__import__('gui.routing.tab_network', fromlist=['x'])
                                                       .NetworkTab.parts), 'status': {}, 'peers': [], 'nodes': []}
        w = self.world({'routing.health': lambda core: {'present': True},
                        'routing.snapshot': (lambda core, parts: dict(snap, time=time.time()), {'parts': (list, [])}),
                        'routing.frames': (lambda core, since: {'entries': []}, {'since': (int, 0)})})
        win, tab = self._routing_window(w)
        win._ask_health()

        def read():
            win.tasker()
            return tab.got
        ok, seen = until(w, read, lambda got: bool(got))
        self.assertTrue(ok, f'network tab got no snapshot: present={win._present!r} '
                            f'status={win.set_status.call_args_list[-1:]!r}')
        self.assertTrue(win._present)

    def test_channels_ports_connections(self):
        """ KOORDINATION: channels, ports, connections - here as round queries of a window """
        answers = {'channels': lambda core: {'1': {'call': 'MD1AAA'}},
                   'ports': lambda core: {'0': {'name': 'P0'}},
                   'connections': lambda core: [{'ch_id': 1, 'call': 'MD1AAA'}]}
        w = self.world(answers)
        qs = {n: ui_round.RoundQuery(w.main, n) for n in answers}
        for q in qs.values():
            self.addCleanup(q.close)
        ok, seen = until(w, lambda: {n: q.get() for n, q in qs.items()}, lambda v: all(v.values()))
        self.assertTrue(ok, f'still empty: {[n for n, v in seen[-1].items() if not v] if seen else seen}')

    def test_never_shows_not_there_for_good(self):
        """ a late first answer must not stick as 'nothing there': the value comes later on its own """
        w = self.world({'tw.state': lambda core: {'present': True}})
        q = ui_round.RoundQuery(w.main, 'tw.state')
        self.addCleanup(q.close)
        ok, seen = until(w, q.get, lambda v: isinstance(v, dict) and v.get('present'))
        self.assertTrue(ok, f'still not there: {short(seen)} error={q.error!r}')
        self.assertEqual(q.error, '')


class SlowCore(_Windows, unittest.TestCase):
    World = SlowWorld


class LateFirstAnswers(_Windows, unittest.TestCase):
    """ the first round of the core takes 6 s (the first answers come too late), then 2.5 s """
    World = LateFirstWorld


class FastCoreCounterCheck(_Windows, unittest.TestCase):
    """ counter-check: with a fast core every window shows its data (the harness itself is right) """
    World = FastWorld


if __name__ == '__main__':
    unittest.main()
