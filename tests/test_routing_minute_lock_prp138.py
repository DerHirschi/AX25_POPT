"""
PRP-138 (live log: L4 events of the core thread up to 4 s; they wait for db.lock): the routing worker holds the lock
through its minute tick. Two parts walked every link per node - the best way of each node for its history
(find_best without candidates) and drop_unreachable_nodes: in live form x50 (tests/routing_shape.py, 1100 links,
6500 nodes) 2.2 s under the lock, x10 0.11 s. The peers with a route to a node now come once from route_index():
x50 0.11 s, x10 0.02 s. The same answers as the walk over every link. Invented calls only.
"""
import unittest
from unittest import mock

import cli  # noqa: F401  # Must be imported before UserDB/cfg to avoid circular imports.
from core.routing.routing_db import RoutingDB
from routing_shape import make_engine


def old_drop(db):
    """ the walk before PRP-138: every link per node """
    dropped = []
    for call in list(db.nodes):
        if not any((e := p.routes.get(call)) and (e.quality or e.reported_quality) for p in db.peers):
            del db.nodes[call]
            for peer in db.peers:
                peer.routes.pop(call, None)
            dropped.append(call)
    return dropped


def engine(factor=2, seed=138):
    eng = make_engine(factor, seed=seed)
    eng.enabled = True
    return eng


def lose_some(eng, every=5):
    """ every 5th node: all its routes dead (quality 0, nothing reported) - unreachable """
    lost = set()
    for n, call in enumerate(sorted(eng.db.nodes)):
        if n % every == 0:
            lost.add(call)
            for peer in eng.db.peers:
                entry = peer.routes.get(call)
                if entry is not None:
                    entry.quality = entry.reported_quality = 0
    return lost


class TestMinuteLock(unittest.TestCase):
    def test_best_ways_as_the_walk(self):
        eng = engine()
        lose_some(eng, every=7)
        with eng.db.lock:
            walk = {dest: eng._best_peer(dest) for dest in eng.db.nodes}
            eng._best_update()
        self.assertEqual({dest: entry[3] for dest, entry in eng.best._best.items()}, walk)
        self.assertTrue(any(walk.values()) and not all(walk.values()), 'reachable and unreachable ones')

    def test_find_best_gets_the_candidates(self):
        eng = engine()
        calls = []
        orig = RoutingDB.find_best

        def spy(db, call, *a, **k):
            calls.append((call, k.get('candidates')))
            return orig(db, call, *a, **k)
        with eng.db.lock, mock.patch.object(RoutingDB, 'find_best', spy):
            eng._best_update()
        self.assertEqual(len(calls), len(eng.db.nodes))
        via = eng.db.route_index()
        for call, cands in calls:
            self.assertIsNotNone(cands, 'no walk over every link')
            self.assertEqual(list(cands), via.get(call, []))

    def test_drop_unreachable_as_the_walk(self):
        eng, ref = engine(), engine()
        lost = lose_some(eng)
        self.assertEqual(lose_some(ref), lost)
        with eng.db.lock:
            dropped = eng.db.drop_unreachable_nodes()
        self.assertEqual(sorted(dropped), sorted(old_drop(ref.db)))
        self.assertLessEqual(lost, set(dropped))       # the shape has dead routes too (dead_route_share)
        self.assertEqual(set(eng.db.nodes), set(ref.db.nodes))
        self.assertEqual({p.call: set(p.routes) for p in eng.db.peers}, {p.call: set(p.routes) for p in ref.db.peers})

    def test_route_lookups_grow_with_the_routes_not_links_x_nodes(self):
        """ the minute tick's lookups of a node in a link's routes: about the number of routes (x4: 88 links,
        ~600 nodes - the walk made links x nodes, over 50 000) """
        eng = engine(4)
        with eng.db.lock:
            eng._second_tick(60)            # first round: the history learns every node
        routes = sum(len(p.routes) for p in eng.db.peers)
        looked = []
        for peer in eng.db.peers:
            peer.routes = _Counting(peer.routes, looked)
        with eng.db.lock:
            eng._second_tick(120)
        self.assertLess(len(looked), 6 * routes, (len(looked), routes, len(eng.db.peers) * len(eng.db.nodes)))


class _Counting(dict):
    """ a link's routes that count get() """
    def __init__(self, data, looked):
        super().__init__(data)
        self._looked = looked

    def get(self, key, default=None):
        self._looked.append(key)
        return super().get(key, default)


if __name__ == '__main__':
    unittest.main()
