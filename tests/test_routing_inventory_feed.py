"""NET/ROM side of the network inventory (Netz-Lagebild): pulled batches of sights and links."""
import unittest
from types import SimpleNamespace

from core.routing import inventory_feed as F
from core.routing.constants import INP, DEFAULT_PARAMS
from core.routing.engine import RoutingEngine
from core.routing.routing_db import Peer


class _Clock:
    def __init__(self, t=10000.0):
        self.t = t

    def __call__(self):
        return self.t


def make_engine():
    eng = RoutingEngine(popt_handler=None)
    eng.enabled = True
    eng.node_call = 'MD1NOD'
    eng.params = dict(DEFAULT_PARAMS)
    nbr = Peer(dict(call='MD2NBR', alias='NBR', port_id=2, typ=INP))
    down = Peer(dict(call='MD3DWN', port_id=3, typ=INP))
    local = Peer(dict(call='MD1NOD-5', port_id=-1, typ=INP, internal=True))
    eng.db.set_peers([nbr, down, local])
    nbr.link_state = 'up'
    nbr.quality = nbr.my_quality = 200
    eng.db.add_node('MD4FAR').alias = 'FAR'
    eng.db.update_route(nbr, 'MD4FAR', 150)
    eng.db.add_node('MD5GON')                    # no route: not seen now
    eng.heard_nodes[('MD6HRD', 2)] = dict(call='MD6HRD', port_id=2, alias='HRD', count=1, entries=3,
                                          first=900.0, last=950.0, digis='')
    eng.check.paths['MD4FAR'] = ['MD2NBR', 'MD7MID', 'MD4FAR']
    return eng, nbr


class TestCollect(unittest.TestCase):
    def test_sights_and_links(self):
        eng, nbr = make_engine()
        with eng.db.lock:
            sights, links = F.collect(eng, now=1000.0)
        got = {(s['call'], s['how']): s for s in sights}
        self.assertEqual(sorted(got), [('MD2NBR', 'neighbour'), ('MD3DWN', 'neighbour'),
                                       ('MD4FAR', 'node'), ('MD6HRD', 'broadcast')])   # internal left out
        self.assertEqual((got['MD2NBR', 'neighbour']['ts'], got['MD2NBR', 'neighbour']['software']), (1000.0, nbr.type_code))   # spoken type
        self.assertIsNone(got['MD3DWN', 'neighbour']['ts'])                            # link down: not seen
        self.assertEqual((got['MD4FAR', 'node']['alias'], got['MD4FAR', 'node']['port']), ('FAR', 2))
        self.assertEqual(got['MD6HRD', 'broadcast']['ts'], 950.0)
        self.assertTrue(all(s['src'] == 'NR' and s['typ'] == 'NODE' for s in sights))
        self.assertEqual(sorted((x['kind'], x['a'], x['b']) for x in links),
                         [('nr_neighbour', 'MD1NOD', 'MD2NBR'), ('nr_path', 'MD2NBR', 'MD7MID'),
                          ('nr_path', 'MD7MID', 'MD4FAR'), ('nr_route', 'MD2NBR', 'MD4FAR')])


class TestFeed(unittest.TestCase):
    def test_changed_or_due_only(self):
        eng, _nbr = make_engine()
        clock = _Clock()
        feed = F.InventoryFeed(clock)
        with eng.db.lock:
            first = feed.update(eng)
        self.assertEqual(len(first['sights']), 3)                  # MD3DWN (down) not sent
        self.assertEqual(len(first['links']), 4)
        clock.t += 60
        with eng.db.lock:
            self.assertEqual(feed.update(eng), dict(time=clock.t, sights=[], links=[]))   # nothing new
            eng.db.nodes['MD4FAR'].alias = 'FAR2'
            second = feed.update(eng)
        self.assertEqual([s['call'] for s in second['sights']], ['MD4FAR'])
        clock.t += F.REFRESH
        with eng.db.lock:
            third = feed.update(eng)
        self.assertEqual(len(third['sights']), 3)                  # refresh keeps last_seen current
        self.assertEqual(len(feed.take()), 3)                      # empty batch not queued
        self.assertEqual(feed.take(), [])

    def test_no_taker_keeps_few_batches(self):
        eng, _nbr = make_engine()
        clock = _Clock()
        feed = F.InventoryFeed(clock)
        with eng.db.lock:
            for _ in range(F.BATCH_KEEP + 3):
                clock.t += F.REFRESH
                feed.update(eng)
        self.assertEqual(len(feed.take()), F.BATCH_KEEP)
        self.assertEqual(feed.dropped, 3)

    def test_dropped_entries_are_sent_again(self):
        eng, _nbr = make_engine()
        clock = _Clock()
        feed = F.InventoryFeed(clock)
        with eng.db.lock:
            feed.update(eng)                                       # full batch, never taken
            for i in range(F.BATCH_KEEP):
                eng.db.nodes['MD4FAR'].alias = f'F{i}'
                clock.t += 30                                      # stays below REFRESH
                feed.update(eng)                                   # pushes the full batch out
            clock.t += 30
            again = feed.update(eng)
        self.assertEqual(feed.dropped, 2)                          # the full one, then one alias batch
        self.assertEqual(sorted(s['call'] for s in again['sights']), ['MD2NBR', 'MD6HRD'])


class TestEngine(unittest.TestCase):
    def test_runs_only_while_taken(self):
        eng, _nbr = make_engine()
        calls = []
        eng.inventory = SimpleNamespace(update=lambda e: calls.append(1), take=lambda: ['batch'])
        eng.history.enabled = False
        with eng.db.lock:
            eng._second_tick(60)
        self.assertEqual(calls, [])                                # nobody takes: no work
        self.assertEqual(eng.take_inventory(), ['batch'])
        with eng.db.lock:
            eng._second_tick(120)
        self.assertEqual(calls, [1])


if __name__ == '__main__':
    unittest.main()
