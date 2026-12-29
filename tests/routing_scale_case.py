"""
PRIO 131 (user via KOORDINATION): the routing window, the remote GUI and net.graph with the live node's table blown up
(tests/routing_shape.py: x1 ~ the live node, x10, x20, x50 = 7500 nodes, 74 000 routes, 1100 links). One module per
factor group (tests/test_routing_scale_p131.py x1/x10/x20, tests/test_routing_scale_x50_p131.py) - each test class
sets FACTOR. Measured times go to the log as 'SCALE x<f> <what> <s>' lines (the coordination reads them from the
suite logs); the bounds below fail a hang, not a slow computer.

Per factor:
  * local: routing.snapshot of a LocalClient holds every node; the routing window (Tk-free stand-in, real LocalClient
    and collector) shows them, and after its first ask no tasker round holds the Tk thread longer than TK_ROUND_MAX
    (a big table is copied in a helper thread, gui/routing/snap_fetch);
  * remote admin over the real listener: the network tab gets slim rows (routes_cut, num_routes; nodes_total when
    the list is cut), routing.node_routes gives one node's routes, and no message on the wire is over 256 KiB;
  * net.graph (slow query, worker thread) fits into RESULT_MAX_BYTES and says what it left out;
  * with a display: the real network tab draws list and schema of the local table.
"""
import logging
import os
import time
import unittest
from types import SimpleNamespace
from unittest import mock

import core.routing.routing_ui_port as rup
from cfg.logger_config import logger
from core.ui_port import queries, wire
from routing_shape import counts, make_engine, publish
from tests.display_ok import display_ok

WIRE_MAX = 256 * 1024       # one message on the wire (core/ui_port/wire.MAX_TEXT_BYTES)
TK_ROUND_MAX = 0.5          # s: one tasker round of the window after the first ask (vps: Python 3.8, slow)
FIRST_MAX = 30.0            # s: the first snapshot is shown at the latest (local and remote)
WORKER_MAX = 120.0          # s: the routing worker's publish of the table (a hang, not a slow computer)
_TABLES = {}


def table(factor):
    """ (engine, publish time) - built once per factor and process """
    if factor not in _TABLES:
        t0 = time.perf_counter()
        eng = make_engine(factor)
        built = time.perf_counter() - t0
        took = publish(eng)
        say(factor, 'table', built, f'links/nodes/routes {counts(eng)}')
        say(factor, 'worker_publish', took)
        _TABLES[factor] = (eng, took)
    return _TABLES[factor]


def say(factor, what, seconds, extra=''):
    logger.log(logging.WARNING, f'SCALE x{factor:g} {what} {seconds:.3f} s {extra}'.rstrip())


def parts():
    from gui.routing.tab_network import NetworkTab
    return sorted({'status'} | set(NetworkTab.parts))


class Tab:
    """ the network tab as the window sees it: parts, update_snapshot """
    dirty = False

    def __init__(self):
        from gui.routing.tab_network import NetworkTab
        self.parts = NetworkTab.parts
        self.got = []

    def update_snapshot(self, snap):
        self.got.append(snap)


def window(main, tab):
    from gui.routing.routing_window import RoutingWindow
    win = RoutingWindow.__new__(RoutingWindow)
    win._gui_root, win._ports_cache, win._quit = main, None, False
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


class ScaleLocal:
    """ mixin: FACTOR; the local routing window """
    FACTOR = 1

    def setUp(self):
        from core_cfg_world import CoreCfgWorld
        super().setUp()
        self.eng, took = table(self.FACTOR)
        self.assertLess(took, WORKER_MAX)
        self.world = CoreCfgWorld(self, {})
        self.world.core.get_routing_engine = lambda: self.eng

    def test_local_snapshot_holds_every_node(self):
        t0 = time.perf_counter()
        got = self.world.main.ui_client.query('routing.snapshot', parts=parts())
        say(self.FACTOR, 'local_query', time.perf_counter() - t0)
        self.assertEqual(len(got['nodes']), len(self.eng.db.nodes))
        self.assertNotIn('routes_cut', got['nodes'][0])

    def test_local_window_shows_all_and_keeps_tk_free(self):
        tab = Tab()
        win = window(self.world.main, tab)
        rounds, first_shown, end = [], None, time.monotonic() + FIRST_MAX
        t_open = time.monotonic()
        while time.monotonic() < end and len(tab.got) < 3:
            t0 = time.perf_counter()
            win.tasker()
            self.world.main.ui_collector.drain()
            rounds.append(time.perf_counter() - t0)
            if tab.got and first_shown is None:
                first_shown = time.monotonic() - t_open
            time.sleep(0.02)
        self.assertTrue(tab.got, 'the local network tab got no snapshot')
        self.assertEqual(len(tab.got[-1]['nodes']), len(self.eng.db.nodes))
        say(self.FACTOR, 'local_first_shown', first_shown or -1)
        say(self.FACTOR, 'local_tk_first_round', rounds[0])
        later = max(rounds[1:] or [0.0])
        aside = getattr(win, '_snap_fetch', None) is not None
        say(self.FACTOR, 'local_tk_round_max_after_first', later, f'aside={aside}')
        self.assertLess(later, TK_ROUND_MAX, f'a tasker round held the Tk thread {later:.2f} s')


class ScaleRemote:
    """ mixin: FACTOR; a remote admin over the real listener (Base of test_gui_net_client_r71) """
    FACTOR = 1

    def setUp(self):
        from gui.guiMain.ui_events_tk import TkUiCollector
        from test_gui_net_client_r71 import ADMIN, PW, wait_for
        super().setUp()
        self.eng, _took = table(self.FACTOR)
        self.core.get_routing_engine = lambda: self.eng
        import web.gui_listener as gl
        self.sizes = []
        respond = gl.wire_response

        def recording(status, data, keep=True):
            resp = respond(status, data, keep)
            self.sizes.append(len(resp.body))           # every answer of the listener as sent on the wire
            return resp
        p = mock.patch.object(gl, 'wire_response', recording)
        p.start()
        self.addCleanup(p.stop)
        self.net = self.client()
        got = []
        self.net.login_async(ADMIN, PW, lambda ok, error, info: got.append((ok, error, info)))
        wait_for(self, self.net, lambda: got and self.net.state == 'connected')
        self.assertTrue(got[0][0], got)
        self.main = SimpleNamespace(ui_client=self.net)
        self.main.ui_collector = TkUiCollector(self.main, self.net)
        self.addCleanup(self.main.ui_collector.close)

    def run_window(self, win, until):
        end = time.monotonic() + FIRST_MAX
        while time.monotonic() < end:
            win._next_data = 0.0
            win.tasker()
            self.main.ui_collector.drain()
            if until():
                return True
            time.sleep(0.02)
        return False

    def test_remote_admin_filled_slim_and_wire_bound(self):
        from gui.routing.full_routes import FullRoutes
        tab = Tab()
        win = window(self.main, tab)
        t0 = time.monotonic()
        self.assertTrue(self.run_window(win, lambda: tab.got), 'the remote network tab got no snapshot')
        say(self.FACTOR, 'remote_first_shown', time.monotonic() - t0)
        snap = tab.got[-1]
        n_nodes = len(self.eng.db.nodes)
        self.assertGreater(len(snap['nodes']), 0)
        self.assertEqual(snap.get('nodes_total', len(snap['nodes'])), n_nodes)
        self.assertTrue(any(n.get('routes_cut') for n in snap['nodes']) or self.FACTOR > 1)
        self.assertTrue(all('num_routes' in n for n in snap['nodes']))
        say(self.FACTOR, 'remote_rows', 0.0, f'nodes {len(snap["nodes"])}/{n_nodes} links {len(snap["peers"])}/'
                                            f'{snap.get("peers_total", len(snap["peers"]))}')
        node = dict(snap['nodes'][0], routes_cut=True)
        drawn = []
        full = FullRoutes(win, lambda: drawn.append(1))
        full.routes(node)
        self.assertTrue(self.run_window(win, lambda: drawn), 'routing.node_routes never answered')
        self.assertEqual(len(full.routes(node)), node['num_routes'])
        biggest = max(self.sizes)
        say(self.FACTOR, 'wire_max_message', 0.0, f'{biggest} bytes')
        self.assertLessEqual(biggest, WIRE_MAX)


class ScaleGraph:
    """ mixin: FACTOR; net.graph of the table (P143 reads it: route audit, Lagebild) """
    FACTOR = 1

    def test_net_graph_fits(self):
        from test_ui_port_s2_facade import fake_core
        import core.netgraph.netgraph_ui_port as ng
        eng, _took = table(self.FACTOR)
        core = fake_core()
        core.get_routing_engine = lambda: eng
        ng.cache_clear()
        t0 = time.perf_counter()
        got = ng._net_graph(core, since_h=24, layers=['ax25', 'netrom'], port_id=-1, call='', depth=0,
                            limit_nodes=ng.GRAPH_NODES_MAX, limit_edges=ng.GRAPH_EDGES_MAX)
        took = time.perf_counter() - t0
        size = len(wire.dumps(got).encode('utf-8'))
        say(self.FACTOR, 'net_graph', took, f'{size} bytes, {len(got["stations"])} stations, '
                                            f'truncated {got["truncated"]}')
        self.assertLessEqual(size, queries.RESULT_MAX_BYTES)
        self.assertGreater(len(got['stations']), min(len(eng.db.nodes), 100))
        if len(eng.db.nodes) > ng.GRAPH_NODES_MAX:
            self.assertGreater(got['truncated']['stations'], 0)
        ng.cache_clear()


class ScaleTk:
    """ mixin: FACTOR; the real network tab draws the local table (list and schema) """
    FACTOR = 1

    def test_network_tab_draws(self):
        if not display_ok():
            raise unittest.SkipTest('needs a display (xvfb-run)')
        import tkinter as tk
        from gui.routing.routing_window import RoutingWindow
        from gui.routing.tab_network import NetworkTab
        eng, _took = table(self.FACTOR)
        snap = RoutingWindow._as_snapshot(rup._routing_snapshot(SimpleNamespace(get_routing_engine=lambda: eng),
                                                               parts()))
        root = tk.Tk()
        self.addCleanup(root.destroy)
        root.geometry('1200x800')
        with mock.patch('gui.routing.tab_network.POPT_CFG.get_guiPARM_main_param_by_key', return_value=None):
            tab = NetworkTab(root, SimpleNamespace(own_station_calls=lambda: ['MD1ABC'], popt=None))
            tab.pack(fill='both', expand=True)
            root.update()
            for view in (0, 1):
                tab._views.select(view)
                root.update()
                tab.dirty = True
                t0 = time.perf_counter()
                tab.update_snapshot(snap)
                root.update()
                while tab.building:                 # PRIO 167: a big table is built aside, the list in blocks
                    root.update()
                    time.sleep(0.005)
                took = time.perf_counter() - t0
                say(self.FACTOR, f'tk_draw_view{view}', took)
                self.assertLess(took, FIRST_MAX)
            dests = sum(1 for n in tab._net.nodes.values() if n.kind == 'dest')
            self.assertEqual(dests, len(eng.db.nodes))
