import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""
PRIO 131 (KOORDINATION, live log: Routing window > Netz > network map - list, schema, map and the link choice
empty on a Pi with ~150 NET/ROM nodes, no line in the log; fine on a PC with fewer nodes).

Cause: routing.snapshot's answer of a big table (~150 nodes with several routes each) is over RESULT_MAX_BYTES in
the wire form; the query failed (JobFailed 'result too large', not logged) and the window dropped the failed
answer without a word. routing.snapshot is local_only - it never goes on the wire. Now a local_only query asked
in this process has no wire bound (core/ui_port/queries._wire_bound), and the window logs why a tab shows no
snapshot (gui/routing/snap_diag.py).

The way as live: a real RoutingEngine with a big table, the real routing.snapshot query, a real LocalClient with
its collector and gate (tests/core_cfg_world), the routing window's tasker (Tk-free stand-in as in
test_tw_slow_core_gui_r73); the network tab itself with Tk (skipped without a display).
Hypotheses of the coordination: (1) size / time budget - test_big_table_*; (2) an empty first answer, never asked
again - test_late_publish_*; (3) odd records (aliases, port -1) - test_odd_records_*.
Calls MD<n>xxx only.
"""
import logging
import os
import threading
import time
import unittest
from unittest import mock

import core.routing.routing_ui_port  # noqa: F401  (registers routing.snapshot; the core loads it at start)
from core.routing.engine import RoutingEngine
from core.routing.routing_db import Peer
from core.ui_port import queries, wire
from core_cfg_world import CoreCfgWorld
from gui.routing.routing_window import RoutingWindow
from gui.routing.snap_diag import EMPTY_WARN_S, SnapDiag
from gui.routing.tab_network import NetworkTab
from tests.display_ok import display_ok

PARTS = sorted({'status'} | set(NetworkTab.parts))
ODD_ALIASES = ('', '#TEST', 'ÄÖÜ', '<>&', 'X' * 10, 'A B', '{x}', '\\')


def big_engine(peers=25, nodes=150, routes=10, odd=False, publish=True):
    """ a routing engine (no worker) whose published snapshot holds a table like the live one """
    eng = RoutingEngine(popt_handler=None)
    links = [Peer({'call': f'MD{i % 9 + 1}L{i:02d}', 'alias': f'L{i}', 'typ': 2,
                   'port_id': (i % 3) - 1 if odd else i % 3}) for i in range(peers)]
    eng.db.set_peers(links)
    for p in links:
        p.link_state, p.quality = 'up', 50
    for n in range(nodes):
        for r in range(routes):
            node = eng.db.add_route(links[(n + r) % peers], f'MD{n % 9 + 1}N{n:03d}', 100 + n + r)
            if node is not None:
                eng.db.update_alias(node, ODD_ALIASES[n % len(ODD_ALIASES)] if odd else f'AL{n}')
    if publish:
        publish_now(eng)
    return eng


def publish_now(eng):
    eng.want_snapshot(*PARTS)
    with eng.db.lock:
        eng._publish_snapshot(time.monotonic())


class Tab:
    """ the network tab as the window sees it (hashable like a widget): parts, update_snapshot """
    parts, dirty = NetworkTab.parts, False

    def __init__(self):
        self.got = []

    def update_snapshot(self, snap):
        self.got.append(snap)


def routing_window(world, tab):
    """ the routing window after routing.health said present (Tk-free): its tasker asks routing.snapshot """
    win = RoutingWindow.__new__(RoutingWindow)
    win._gui_root, win._ports_cache, win._quit = world.main, None, False
    win._present, win._health_ticket = True, 0
    win._getTabStr = lambda key: key
    win.set_status = mock.Mock()
    win.runner = mock.Mock(poll=mock.Mock(return_value=False))
    win.is_destroyed = False
    win._next_trace, win._frames_ticket = float('inf'), 0
    win._next_data, win._snap_ticket = 0.0, 0
    win._tab_snap_time, win._pending_select = {}, {}
    win.visible_tab = lambda: tab
    win.monitor = mock.Mock(seq=0)
    return win


def run_window(world, win, until, budget=6.0):
    """ the window's loop: its tasker, the core's jobs and events, the collector's drain - until until() """
    end = time.monotonic() + budget
    while time.monotonic() < end:
        win._next_data = 0.0            # every round asks (the window: every DATA_INTERVAL)
        win.tasker()
        world.core.ui_jobs.run_fast()
        world.core.ui_events.drain_owned()
        world.main.ui_collector.drain()
        if until():
            return True
        time.sleep(0.02)
    return False


class _World(unittest.TestCase):
    def world(self, eng):
        w = CoreCfgWorld(self, {})
        w.core.get_routing_engine = lambda: eng
        return w


class TestBigTable(_World):
    def test_big_table_is_over_the_wire_bound(self):
        """ the test's table is as big as the live one: its answer is over RESULT_MAX_BYTES (else no test) """
        eng = big_engine()
        snap = core.routing.routing_ui_port._routing_snapshot(SimpleCore(eng), PARTS)
        self.assertGreater(len(wire.dumps(snap).encode('utf-8')), queries.RESULT_MAX_BYTES)
        self.assertEqual(len(snap['nodes']), 150)

    def test_big_table_reaches_the_tab(self):
        """ hypothesis (1): the window's query_async of a big table gives the tab all nodes and links """
        eng = big_engine()
        w, tab = self.world(eng), Tab()
        win = routing_window(w, tab)
        self.assertTrue(run_window(w, win, lambda: tab.got), 'the network tab got no snapshot of a big table')
        self.assertEqual(len(tab.got[-1]['nodes']), 150)
        self.assertEqual(len(tab.got[-1]['peers']), 25)

    def test_big_table_waiting_way(self):
        """ the old way (client.query, the window's fetch_snapshot) - also all of it """
        eng = big_engine()
        w = self.world(eng)
        win = routing_window(w, Tab())
        got = []
        t = threading.Thread(target=lambda: got.append(win.fetch_snapshot(set(PARTS))), daemon=True)
        t.start()
        end = time.monotonic() + 5
        while t.is_alive() and time.monotonic() < end:
            w.core.ui_jobs.run_fast()
            w.core.ui_events.drain_owned()
            time.sleep(0.01)
        t.join(1)
        self.assertTrue(got and got[0], f'fetch_snapshot: {got!r}')
        self.assertEqual(len(got[0]['nodes']), 150)

    def test_wire_bound_stays_for_the_net_and_for_open_queries(self):
        """ the bound is gone only where no wire is: a local caller of a local_only query """
        q = queries.QUERIES['routing.snapshot']
        self.assertTrue(q.local_only)
        self.assertFalse(queries._wire_bound(q, 'local'))
        self.assertTrue(queries._wire_bound(q, 'net'))
        open_q = next(x for x in queries.QUERIES.values() if not x.local_only)
        self.assertTrue(queries._wire_bound(open_q, 'local'))
        with self.assertRaises(queries.JobFailed):
            queries._sized('zz.p131_bound', 'x' * (queries.RESULT_MAX_BYTES + 1))

    def test_too_large_is_logged_with_name_and_size(self):
        """ KOORDINATION P131 (3): every 'result too large' writes a log line - name and size, for any query """
        with self.assertLogs('PoPT', level='WARNING') as cm:
            with self.assertRaises(queries.JobFailed):
                queries._sized('zz.p131_logged', 'x' * (queries.RESULT_MAX_BYTES + 5))
        self.assertTrue(any("'zz.p131_logged' result too large" in line and str(queries.RESULT_MAX_BYTES + 7) in line
                            for line in cm.output), cm.output)


class SimpleCore:
    def __init__(self, eng):
        self.get_routing_engine = lambda: eng


class TestLatePublish(_World):
    def test_late_publish_is_shown_later(self):
        """ hypothesis (2): the worker publishes the parts only later (slow Pi) - the window keeps asking and the
        tab gets them, the empty answers before do not stick """
        eng = big_engine(publish=False)
        w, tab = self.world(eng), Tab()
        win = routing_window(w, tab)
        timer = threading.Timer(1.0, publish_now, (eng,))
        timer.start()
        self.addCleanup(timer.cancel)
        self.assertTrue(run_window(w, win, lambda: tab.got, budget=8.0), 'a late snapshot never reached the tab')
        self.assertEqual(len(tab.got[-1]['nodes']), 150)


class TestOddRecords(_World):
    def test_odd_records_reach_the_tab(self):
        """ hypothesis (3): odd aliases and a link on port -1 do not stop the snapshot on its way """
        eng = big_engine(odd=True)
        w, tab = self.world(eng), Tab()
        win = routing_window(w, tab)
        self.assertTrue(run_window(w, win, lambda: tab.got), 'odd records: no snapshot')
        self.assertEqual(len(tab.got[-1]['nodes']), 150)
        self.assertEqual({r['port_id'] for r in tab.got[-1]['peers']}, {-1, 0, 1})


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class TestNetworkTabBig(unittest.TestCase):
    """ the network tab itself with the big, odd table: list and schema filled, the link choice too """

    def setUp(self):
        import tkinter as tk
        self.root = tk.Tk()
        self.addCleanup(self.root.destroy)
        p = mock.patch('gui.routing.tab_network.POPT_CFG.get_guiPARM_main_param_by_key', return_value=None)
        p.start()
        self.addCleanup(p.stop)
        from types import SimpleNamespace
        self.tab = NetworkTab(self.root, SimpleNamespace(own_station_calls=lambda: ['MD1ABC'], popt=None))
        self.tab.pack(fill='both', expand=True)
        self.root.geometry('900x600')
        self.root.update()
        eng = big_engine(odd=True)
        self.snap = RoutingWindow._as_snapshot(core.routing.routing_ui_port._routing_snapshot(SimpleCore(eng), PARTS))

    def test_list_schema_and_links(self):
        for view in (0, 1):
            with self.subTest(view=view):
                self.tab._views.select(view)
                self.root.update()
                self.tab.dirty = True
                self.tab.update_snapshot(self.snap)
                self.root.update()
                dests = sum(1 for n in self.tab._net.nodes.values() if n.kind == 'dest')
                self.assertEqual(dests, 150)
                self.assertEqual(len([v for v in self.tab._f_link['values'] if v]), 25)


class TestEmptyProtocolKeepsAll(unittest.TestCase):
    def test_empty_protocol_and_link_filter_nothing(self):
        """ live screenshot: 'Protokoll' and 'Link' combos empty - '' is 'all' (TYPES[0]), not a filter """
        from gui.routing.tab_network import TYPES
        from gui.routing.topology import NetFilter, build_network
        self.assertEqual(TYPES[0], '')
        snap = core.routing.routing_ui_port._routing_snapshot(SimpleCore(big_engine(odd=True)), PARTS)
        net = build_network(snap, flt=NetFilter(link='', protocol=''))
        self.assertEqual(sum(1 for n in net.nodes.values() if n.kind == 'dest'), 150)


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class TestRealTabThroughWindow(_World):
    """ live screenshot: no count line, link combo empty - update_snapshot never ran. The real network tab as the
    visible tab of the window, the big table on the real way: count line and link choice filled """

    def test_count_line_and_link_combo_filled(self):
        import tkinter as tk
        from types import SimpleNamespace
        root = tk.Tk()
        self.addCleanup(root.destroy)
        p = mock.patch('gui.routing.tab_network.POPT_CFG.get_guiPARM_main_param_by_key', return_value=None)
        p.start()
        self.addCleanup(p.stop)
        tab = NetworkTab(root, SimpleNamespace(own_station_calls=lambda: ['MD1ABC'], popt=None))
        tab.pack(fill='both', expand=True)
        root.update()
        self.assertEqual(tab._count.cget('text'), '')               # before the first snapshot: as live
        self.assertEqual(tuple(tab._f_link['values']), ('',))
        self.assertEqual(tab._f_proto.get(), '')
        w = self.world(big_engine())
        win = routing_window(w, tab)
        ok = run_window(w, win, lambda: len(tab._f_link['values']) > 1)
        root.update()
        self.assertTrue(ok, f'link combo stayed empty: {tuple(tab._f_link["values"])!r}')
        self.assertEqual(len(tab._f_link['values']), 26)
        self.assertNotEqual(tab._count.cget('text'), '')
        self.assertGreaterEqual(len(tab._list.tree.get_children()), 150)       # the list: every destination


class FakeLog:
    def __init__(self):
        self.lines = []

    def info(self, text):
        self.lines.append((logging.INFO, text))

    def log(self, level, text):
        self.lines.append((level, text))

    def debug(self, text):
        self.lines.append((logging.DEBUG, text))


class TestSnapDiag(unittest.TestCase):
    """ the log line for the live case: why a tab shows nothing, and what it showed """

    def setUp(self):
        self.now = [100.0]
        self.log = FakeLog()
        self.diag = SnapDiag(clock=lambda: self.now[0], wall=lambda: 1000.0, log=self.log)
        self.tab = Tab()

    def warnings(self):
        return [t for lvl, t in self.log.lines if lvl == logging.WARNING]

    def test_refused_said_after_the_wait(self):
        for _ in range(3):
            self.diag.asked(self.tab)
            self.diag.refused(self.tab, 'routing.snapshot: result too large (263148 bytes, at most 196608)')
        self.assertEqual(self.warnings(), [])
        self.now[0] += EMPTY_WARN_S
        self.diag.asked(self.tab)
        self.assertEqual(len(self.warnings()), 1)
        text = self.warnings()[0]
        self.assertIn('Tab', text)
        self.assertIn('4 asks', text)
        self.assertIn('3 refused', text)
        self.assertIn('too large', text)
        self.now[0] += 1
        self.diag.asked(self.tab)
        self.assertEqual(len(self.warnings()), 1)               # at most every WARN_EVERY_S

    def test_empty_and_missing_said(self):
        self.diag.asked(self.tab)
        self.diag.empty(self.tab)
        self.diag.missing(self.tab, {'nodes', 'nrr'}, {'time': 990.0})
        self.now[0] += EMPTY_WARN_S
        self.diag.asked(self.tab)
        text = self.warnings()[0]
        self.assertIn('1 empty answers', text)
        self.assertIn('1 without the parts nodes,nrr', text)
        self.assertIn('built 10.0 s ago', text)

    def test_shown_once_with_rows(self):
        self.diag.asked(self.tab)
        self.diag.shown(self.tab, {'time': 999.5, 'nodes': [{}] * 150, 'peers': [{}] * 25}, 0.02)
        self.diag.shown(self.tab, {'time': 999.5, 'nodes': [{}] * 150, 'peers': [{}] * 25}, 0.02)
        infos = [t for lvl, t in self.log.lines if lvl == logging.INFO]
        self.assertEqual(len(infos), 1)
        self.assertIn('150 nodes, 25 links', infos[0])
        self.now[0] += EMPTY_WARN_S * 2
        self.diag.asked(self.tab)
        self.assertEqual(self.warnings(), [])                   # shown: no 'none shown' warning any more

    def test_slow_draw_and_stale_said(self):
        self.diag.shown(self.tab, {'time': 980.0, 'nodes': [], 'peers': []}, 1.5)
        self.assertEqual(len(self.warnings()), 1)
        self.assertIn('built 20.0 s ago', self.warnings()[0])
        self.assertIn('drawn in 1.5 s', self.warnings()[0])

    def test_never_raises(self):
        self.diag.shown(self.tab, None, 'x')            # broken input: a debug line, no exception
        self.assertEqual(self.log.lines[-1][0], logging.DEBUG)


class TestWindowLogsRefusal(_World):
    def test_failed_answer_is_logged(self):
        """ the window used to drop done(False, ...) without a word: now the diagnosis counts it """
        w, tab = self.world(None), Tab()
        win = routing_window(w, tab)
        win._diag = SnapDiag(clock=lambda: 0.0)
        win._snapshot_done(False, 'routing.snapshot: result too large', None)
        rec = win._diag._tabs['Tab']
        self.assertEqual(rec.refused, 1)
        self.assertIn('too large', rec.last_error)

    def test_shown_is_logged(self):
        eng = big_engine(nodes=10, routes=1, peers=3)
        w, tab = self.world(eng), Tab()
        win = routing_window(w, tab)
        with self.assertLogs('', level='INFO') as cm:
            self.assertTrue(run_window(w, win, lambda: tab.got))
        self.assertTrue(any('shows the routing snapshot: 10 nodes, 3 links' in line for line in cm.output),
                        cm.output)


if __name__ == '__main__':
    unittest.main()
