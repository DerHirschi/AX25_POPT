"""
PRP-120 (live log 2.127.97: L4 events of a NET/ROM CLI session up to 2.5 s in the core thread): NODES, DEST and
ROUTES asked find_best with a walk over every link per node - and ROUTES once more per link for its Dst column
(x10 net, 230 links x 1820 nodes: 27 s; x50 over 90 s). The candidates of find_best come once from
RoutingDB.route_index(), ROUTES counts the best ways once for the table. The same text as before. Invented calls only.
"""
import time
import unittest
from unittest import mock

import cli  # noqa: F401  # Must be imported before UserDB/cfg to avoid circular imports.
from core.routing import cli_view
from core.routing.cli_view import OPTIONS_MASK
from core.routing.constants import DEFAULT_PARAMS, NETROM
from core.routing.engine import RoutingEngine
from core.routing.routing_db import Peer, RoutingDB


def net(links=40, nodes=400):
    """ links NET/ROM neighbours MD<n>L, nodes destinations MD<n>N, each over three of the links """
    eng = RoutingEngine(popt_handler=None)
    eng.enabled, eng.node_call, eng.alias = True, 'MD9NOD', 'NOD9'
    eng.params = dict(DEFAULT_PARAMS)
    eng.db.max_nodes = nodes + links + 10
    peers = [Peer(dict(call=f'MD{n}L', alias=f'L{n}', port_id=0, typ=NETROM)) for n in range(links)]
    eng.db.set_peers(peers)
    for n, peer in enumerate(peers):
        peer.link_state, peer.quality = 'up', 10 + n % 7
    for n in range(nodes):
        for k in range(3):
            peer = peers[(n * 7 + k * 13) % links]
            node = eng.db.add_route(peer, f'MD{n}N', 20 + (n * 31 + k * 17) % 150)
            if node is not None:
                node.alias = f'N{n}'
    return eng


def reference_dst(db, peer) -> int:
    """ the old Dst column: one walk over all nodes and all links for this link """
    count = 0
    for node in db.nodes.values():
        quality, best = db.find_best(node.call, OPTIONS_MASK)
        if best is not None and quality and best.call == peer.call:
            count += 1
    return count


class TestTablesScale(unittest.TestCase):
    def setUp(self):
        self.eng = net()

    def counted(self, fn):
        calls = []
        orig = RoutingDB.find_best

        def spy(db, call, *a, **k):
            calls.append(k.get('candidates'))
            return orig(db, call, *a, **k)
        with mock.patch.object(RoutingDB, 'find_best', spy):
            fn()
        return calls

    def test_routes_asks_once_per_node(self):
        calls = self.counted(lambda: cli_view.show_routes(self.eng))
        self.assertEqual(len(calls), len(self.eng.db.nodes))
        self.assertTrue(all(c is not None for c in calls))
        self.assertTrue(all(len(c) <= 3 for c in calls))

    def test_routes_version_table_too(self):
        calls = self.counted(lambda: cli_view.show_routes(self.eng, printver=True))
        self.assertEqual(len(calls), len(self.eng.db.nodes))

    def test_nodes_and_dest_with_candidates(self):
        for args, dest in (('', False), ('*', False), ('*', True)):
            calls = self.counted(lambda: cli_view.show_nodes(self.eng, args, dest=dest))
            self.assertEqual(len(calls), len(self.eng.db.nodes), (args, dest))
            self.assertTrue(all(c is not None and len(c) <= 3 for c in calls), (args, dest))

    def test_dst_column_as_before(self):
        db = self.eng.db
        text = cli_view.show_routes(self.eng)
        for peer in db.peers:
            line = next(ln for ln in text.split('\r') if ln.startswith(peer.call + ' '))
            self.assertIn(f'{peer.num_routes:4d}/{reference_dst(db, peer):<4d}', line, peer.call)

    def test_nodes_as_with_every_link(self):
        """ the candidates give the same best way as the walk over every link """
        db = self.eng.db
        via = db.route_index()
        for node in db.nodes.values():
            self.assertEqual(db.find_best(node.call, OPTIONS_MASK, candidates=via.get(node.call, ())),
                             db.find_best(node.call, OPTIONS_MASK), node.call)

    def test_route_index_order_of_the_links(self):
        db = self.eng.db
        order = {peer.call: n for n, peer in enumerate(db.peers)}
        for call, peers in db.route_index().items():
            self.assertEqual([p.call for p in peers], sorted((p.call for p in peers), key=order.get), call)
            self.assertTrue(all(call in p.routes for p in peers))

    def test_big_table_in_time(self):
        """ 150 links x 1500 nodes: ROUTES and NODES well under a core round (old: several seconds) """
        eng = net(links=150, nodes=1500)
        cli_view.show_nodes(net(links=2, nodes=2), '*')       # first call: imports of the local station line
        for fn in (lambda: cli_view.show_routes(eng), lambda: cli_view.show_nodes(eng, '*')):
            t = time.perf_counter()
            fn()
            self.assertLess(time.perf_counter() - t, 0.5)


if __name__ == '__main__':
    unittest.main()
