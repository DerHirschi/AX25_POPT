import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""
PRIO 131 (KOORDINATION b): a remote admin's routing window on a big node (live: ~150 NET/ROM nodes with ~10 routes
each, routing.snapshot 263 KB - over the wire bound, the remote window stayed empty). routing.snapshot gives a net
client slim node rows (core/routing/routing_ui_port._net_form: at most NET_ROUTES_MAX routes per node, num_routes,
routes_cut; then fewer; then the list cut with nodes_total), a local one all of it. routing.node_routes gives one
node's full routes on click (gui/routing/full_routes).

The way as live: the real gui listener over loopback, a NetClient logged in as admin, its collector and gate, the
routing window's tasker (Tk-free stand-in); the network tab itself with Tk (skipped without a display).
Port 0 (any free port), calls MD<n>xxx, addresses RFC 5737 / loopback only.
"""
import os
import time
import unittest
from types import SimpleNamespace
from unittest import mock

import core.routing.routing_ui_port as rup
from core.ui_port import queries, wire
from core.ui_port.clients import registry
from gui.guiMain.ui_events_tk import TkUiCollector
from gui.routing.full_routes import KEEP_S, FullRoutes
from gui.routing.tab_network import NetworkTab
from test_gui_net_client_r71 import ADMIN, PW, Base, wait_for
from test_gui_routing_big_snap_p131 import PARTS, SimpleCore, Tab, big_engine, routing_window
from tests.display_ok import display_ok


def size(value) -> int:
    return len(wire.dumps(value).encode('utf-8'))


class TestNetForm(unittest.TestCase):
    """ the slim form itself (no wire) """

    def snap(self, **kw):
        return rup._routing_snapshot(SimpleCore(big_engine(**kw)), PARTS)

    def test_three_routes_best_first_and_counts(self):
        full = self.snap()
        slim = rup._net_form(full)
        self.assertLessEqual(size(slim), queries.RESULT_MAX_BYTES * rup.NET_BUDGET)
        self.assertEqual(len(slim['nodes']), 150)
        self.assertNotIn('nodes_total', slim)
        for node in slim['nodes']:
            self.assertEqual(len(node['routes']), rup.NET_ROUTES_MAX)
            self.assertEqual(node['num_routes'], 10)
            self.assertTrue(node['routes_cut'])
            self.assertEqual(node['routes'][0]['peer'], node['best_peer'])
        self.assertEqual(slim['peers'], full['peers'])          # the link rows stay as they are
        self.assertEqual(len(full['nodes'][0]['routes']), 10)   # the full answer is not changed

    def test_few_routes_not_cut(self):
        slim = rup._net_form(self.snap(nodes=20, routes=2, peers=4))
        self.assertTrue(all(not n['routes_cut'] and n['num_routes'] == 2 for n in slim['nodes']))

    def test_full_table_falls_back_and_still_fits(self):
        """ the routing table at its bound (500 nodes, 10 routes each): fewer routes per node, all nodes """
        full = self.snap(nodes=500)
        self.assertEqual(len(full['nodes']), 500)
        slim = rup._net_form(full)
        self.assertLessEqual(size(slim), queries.RESULT_MAX_BYTES * rup.NET_BUDGET)
        self.assertEqual(len(slim['nodes']), 500)
        self.assertNotIn('nodes_total', slim)
        self.assertLess(max(len(n['routes']) for n in slim['nodes']), rup.NET_ROUTES_MAX)
        self.assertTrue(all(n['num_routes'] == 10 for n in slim['nodes']))

    def test_too_many_nodes_cut_the_list(self):
        """ more rows than fit even without routes: the list is cut, nodes_total says how many there are """
        full = self.snap(nodes=200)
        full = dict(full, nodes=[dict(n, call=f'{n["call"]}-{i}') for i in range(10) for n in full['nodes']])
        slim = rup._net_form(full)
        self.assertLessEqual(size(slim), queries.RESULT_MAX_BYTES * rup.NET_BUDGET)
        self.assertEqual(slim['nodes_total'], 2000)
        self.assertGreater(len(slim['nodes']), 100)
        self.assertLess(len(slim['nodes']), 2000)
        self.assertTrue(all(n['routes'] == [] for n in slim['nodes']))

    def test_from_net_is_fail_closed(self):
        core = SimpleCore(None)
        core.ui_events = None
        self.assertFalse(rup._from_net(core, None))             # a direct call (tests)
        self.assertTrue(rup._from_net(core, 'no-such-client'))  # unknown: counts as net

    def test_node_routes(self):
        core = SimpleCore(big_engine())
        got = rup._node_routes(core, call='md2n001')
        self.assertEqual(got['call'], 'MD2N001')
        self.assertEqual(len(got['routes']), 10)
        self.assertIsNone(rup._node_routes(core, call='MD9ZZZ'))
        self.assertIsNone(rup._node_routes(SimpleCore(None), call='MD2N001'))
        q = queries.QUERIES['routing.node_routes']
        self.assertEqual((q.role, q.local_only), ('operator', True))


class TestFullRoutes(unittest.TestCase):
    def setUp(self):
        self.now = [0.0]
        self.asked, self.drawn = [], []
        self.full = FullRoutes('owner', lambda: self.drawn.append(1), clock=lambda: self.now[0],
                               ask=lambda owner, name, done, **a: self.asked.append((name, a, done)) or 7)

    def test_not_cut_never_asks(self):
        self.assertEqual(self.full.routes({'call': 'MD1ABC', 'routes': [{'peer': 'MD2ABC'}]}), [{'peer': 'MD2ABC'}])
        self.assertEqual(self.asked, [])

    def test_cut_asks_once_and_draws(self):
        node = {'call': 'MD1ABC', 'routes': [{'peer': 'MD2ABC'}], 'routes_cut': True}
        self.assertEqual(self.full.routes(node), [{'peer': 'MD2ABC'}])
        self.full.routes(node)
        self.assertEqual(len(self.asked), 1)
        self.assertEqual(self.asked[0][:2], ('routing.node_routes', {'call': 'MD1ABC'}))
        self.assertTrue(self.full.pending(node))
        self.asked[0][2](True, '', {'call': 'MD1ABC', 'routes': [{'peer': 'MD2ABC'}, {'peer': 'MD3ABC'}]})
        self.assertEqual(self.drawn, [1])
        self.assertEqual(len(self.full.routes(node)), 2)
        self.now[0] += KEEP_S
        self.full.routes(node)
        self.assertEqual(len(self.asked), 2)                    # asked again after KEEP_S

    def test_failure_waits(self):
        node = {'call': 'MD1ABC', 'routes': [], 'routes_cut': True}
        self.full.routes(node)
        self.asked[0][2](False, 'timeout', None)
        self.full.routes(node)
        self.assertEqual(len(self.asked), 1)                    # not every redraw
        self.now[0] += KEEP_S
        self.full.routes(node)
        self.assertEqual(len(self.asked), 2)


class RemoteWorld(Base):
    """ a remote admin over the real listener; the core holds a big routing table """

    def setUp(self):
        super().setUp()
        self.eng = big_engine()
        self.core.get_routing_engine = lambda: self.eng
        self.net = self.client()
        got = []
        self.net.login_async(ADMIN, PW, lambda ok, error, info: got.append((ok, error, info)))
        wait_for(self, self.net, lambda: got and self.net.state == 'connected')
        self.assertTrue(got[0][0], got)
        self.main = SimpleNamespace(ui_client=self.net)
        self.main.ui_collector = TkUiCollector(self.main, self.net)
        self.addCleanup(self.main.ui_collector.close)
        self.world = SimpleNamespace(main=self.main)

    def run_window(self, win, until, budget=8.0):
        end = time.monotonic() + budget
        while time.monotonic() < end:
            win._next_data = 0.0
            win.tasker()
            self.main.ui_collector.drain()
            if until():
                return True
            time.sleep(0.02)
        return False


class TestRemoteAdmin(RemoteWorld):
    def test_the_table_is_over_the_wire_bound(self):
        full = rup._routing_snapshot(SimpleCore(self.eng), PARTS)
        self.assertGreater(size(full), queries.RESULT_MAX_BYTES)

    def test_remote_admin_gets_all_nodes(self):
        """ the coordination's test: a remote admin with 150 nodes and 10 routes each gets a filled network view """
        tab = Tab()
        win = routing_window(self.world, tab)
        self.assertTrue(self.run_window(win, lambda: tab.got), 'the remote network tab got no snapshot')
        snap = tab.got[-1]
        self.assertEqual(len(snap['nodes']), 150)
        self.assertEqual(len(snap['peers']), 25)
        self.assertTrue(all(n['num_routes'] == 10 and n['routes_cut'] for n in snap['nodes']))
        self.assertNotIn('axip', snap['peers'][0])              # still the operator view (no addresses)

    def test_full_routes_on_click(self):
        tab = Tab()
        win = routing_window(self.world, tab)
        drawn = []
        full = FullRoutes(win, lambda: drawn.append(1))
        node = {'call': 'MD2N001', 'routes': [], 'routes_cut': True}
        full.routes(node)
        self.assertTrue(self.run_window(win, lambda: drawn), 'routing.node_routes never answered')
        self.assertEqual(len(full.routes(node)), 10)

    def test_local_client_keeps_the_full_rows(self):
        """ the same core asked by a client in this process: every route, no slim marks """
        from core.ui_port import LocalClient
        local = LocalClient(self.core, role='admin')
        cid = local.client_id
        self.assertEqual(registry(self.core).get(cid).origin, 'local')
        got = rup._routing_snapshot(self.core, PARTS, client=cid)
        self.assertEqual(len(got['nodes'][0]['routes']), 10)
        self.assertNotIn('routes_cut', got['nodes'][0])


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class TestRemoteNetworkTab(RemoteWorld):
    """ the real network tab of a remote admin: list, count line, link choice, and the detail with all 10 ways """

    def test_filled_and_detail_loads_all_ways(self):
        import tkinter as tk
        root = tk.Tk()
        self.addCleanup(root.destroy)
        p = mock.patch('gui.routing.tab_network.POPT_CFG.get_guiPARM_main_param_by_key', return_value=None)
        p.start()
        self.addCleanup(p.stop)
        tab = NetworkTab(root, SimpleNamespace(own_station_calls=lambda: ['MD1ABC'], popt=None))
        tab.pack(fill='both', expand=True)
        root.update()
        win = routing_window(self.world, tab)
        tab._win = win                                          # the routing window (owner of its queries)
        self.assertTrue(self.run_window(win, lambda: len(tab._f_link['values']) > 1))
        root.update()
        self.assertEqual(len(tab._f_link['values']), 26)
        self.assertGreaterEqual(len(tab._list.tree.get_children()), 150)
        self.assertIn('150', tab._count.cget('text'))
        tab._selected = 'MD2N001'
        tab._show_detail()

        def ways():
            return tab._detail.text.get('1.0', 'end-1c').count('timeout')
        self.assertEqual(ways(), rup.NET_ROUTES_MAX)            # first what the slim row carries
        self.assertTrue(self.run_window(win, lambda: ways() == 10), f'detail: {ways()} ways')


if __name__ == '__main__':
    unittest.main()
