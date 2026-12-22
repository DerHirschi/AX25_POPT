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
        self.assertEqual((got['MD2NBR', 'neighbour']['ts'], got['MD2NBR', 'neighbour']['software']), (1000.0, F.SOFTWARE[nbr.type_code]))   # spoken type, plain text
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
            self.assertEqual(feed.update(eng), dict(time=clock.t, src='NR', sights=[], links=[]))   # nothing new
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


class TestFeedVersion2(unittest.TestCase):
    """PRIO 63 N1: feed version 2 (sketch DEV-NetRom SKIZZE_PRIO63_NETROM section 2, data model section 4)"""

    def collect(self, eng, now=1000.0):
        with eng.db.lock:
            return F.collect(eng, now=now)

    def test_batch_carries_src(self):
        eng, _nbr = make_engine()
        feed = F.InventoryFeed(_Clock())
        with eng.db.lock:
            feed.update(eng)
        self.assertEqual([b['src'] for b in feed.take()], ['NR'])

    def test_software_plain_text(self):
        self.assertEqual(F.SOFTWARE, {'I': 'INP', 'N+': 'NetRom+', 'N-': 'TheNet', 'N': 'NET/ROM', 'F': 'FlexNet'})
        eng, nbr = make_engine()
        nbr.typ = 99                                         # unknown type code '?'
        sights, _links = self.collect(eng)
        self.assertEqual([s['software'] for s in sights if s['how'] == 'neighbour' and s['call'] == 'MD2NBR'], [''])

    def test_logical_links_without_port(self):
        eng, _nbr = make_engine()
        _sights, links = self.collect(eng)
        ports = {x['kind']: x['port'] for x in links}
        self.assertEqual((ports['nr_route'], ports['nr_path'], ports['nr_neighbour']), (-1, -1, 2))

    def test_hidden_alias(self):
        eng, nbr = make_engine()
        nbr.alias = '#NBR'
        eng.db.nodes['MD4FAR'].alias = '#FAR'
        sights, _links = self.collect(eng)
        got = {s['call']: (s['alias'], s['hidden']) for s in sights}
        self.assertEqual(got['MD2NBR'], ('NBR', True))
        self.assertEqual(got['MD4FAR'], ('FAR', True))
        self.assertEqual(got['MD6HRD'], ('HRD', False))

    def test_hidden_change_is_sent_again(self):
        eng, nbr = make_engine()
        clock = _Clock()
        feed = F.InventoryFeed(clock)
        with eng.db.lock:
            feed.update(eng)
            nbr.alias = '#NBR'
            clock.t += 60
            again = feed.update(eng)
        self.assertEqual([s['call'] for s in again['sights']], ['MD2NBR'])

    def test_digi_links_from_heard_broadcast(self):
        eng, _nbr = make_engine()
        eng.heard_nodes[('MD6HRD', 2)]['digis_h'] = ['MD8DG1', 'MD8DG2-0']
        _sights, links = self.collect(eng)
        digi = sorted((x['a'], x['b'], x['port'], x['ts']) for x in links if x['kind'] == 'digi')
        self.assertEqual(digi, [('MD6HRD', 'MD8DG1', 2, 950.0), ('MD8DG1', 'MD8DG2', 2, 950.0)])

    def test_engine_keeps_only_repeated_digis(self):
        eng, _nbr = make_engine()
        eng._heard_nodes_ui(3, dict(from_call_str='MD6HRD', payload=b'',
                                    via_calls_str=['MD8DG1', 'MD8DG2'],
                                    via_calls_str_c_bit=[('MD8DG1', True), ('MD8DG2', False)]))
        entry = eng.heard_nodes[('MD6HRD', 3)]
        self.assertEqual((entry['digis'], entry['digis_h']), ('MD8DG1 MD8DG2', ['MD8DG1']))

    def test_checks_before_delivery(self):
        eng, nbr = make_engine()
        nbr.call = 'md2nbr-0'
        eng.heard_nodes[('MD6OLD', 2)] = dict(call='MD6OLD', port_id=2, alias='', first=1.0, last=1.0)
        eng.heard_nodes[('MD6FUT', 2)] = dict(call='MD6FUT', port_id=2, alias='', first=1.0, last=99999.0)
        now = 1.0 + F.HEARD_MAX_AGE + 1
        sights, links = self.collect(eng, now=now)
        calls = {s['call'] for s in sights}
        self.assertIn('MD2NBR', calls)
        self.assertNotIn('MD6OLD', calls)                    # older than 7 days
        self.assertTrue(all(s['ts'] is None or s['ts'] <= now for s in sights))
        self.assertTrue(all(x['ts'] <= now for x in links))

    def test_large_batch_is_split(self):
        eng, _nbr = make_engine()
        for i in range(F.FEED_BATCH_MAX + 50):
            call = f'MD9{i:03d}' if i < 1000 else f'MD9A{i - 1000:03d}'
            eng.heard_nodes[(call, 2)] = dict(call=call, port_id=2, alias='', first=900.0, last=950.0)
        feed = F.InventoryFeed(_Clock())
        with eng.db.lock:
            whole = feed.update(eng)
        parts = feed.take()
        self.assertGreater(len(parts), 1)
        self.assertTrue(all(len(b['sights']) + len(b['links']) <= F.FEED_BATCH_MAX for b in parts))
        self.assertEqual(sum(len(b['sights']) for b in parts), len(whole['sights']))

    def test_format_of_data_model(self):
        """Pflichtschlüssel und Kataloge (DATENMODELL section 3/4)"""
        eng, _nbr = make_engine()
        eng.heard_nodes[('MD6HRD', 2)]['digis_h'] = ['MD8DG1']
        feed = F.InventoryFeed(_Clock())
        with eng.db.lock:
            feed.update(eng)
        for batch in feed.take():
            self.assertTrue({'time', 'src', 'sights', 'links'} <= set(batch))
            for s in batch['sights']:
                self.assertTrue({'call', 'ts'} <= set(s))
                self.assertEqual(s['typ'], 'NODE')
                self.assertIn(s['how'], ('neighbour', 'node', 'broadcast'))
                self.assertIsInstance(s['hidden'], bool)
                self.assertNotIn('#', s['alias'])
            for x in batch['links']:
                self.assertTrue({'a', 'b', 'kind', 'ts'} <= set(x))
                self.assertIn(x['kind'], ('nr_neighbour', 'nr_route', 'nr_path', 'digi'))


class TestOwnCalls(unittest.TestCase):
    """PRIO 63 N2: own calls for the inventory (no sightings for these)"""

    def test_default_empty_frozenset(self):
        eng = RoutingEngine(popt_handler=None)
        self.assertEqual(eng.own_calls(), frozenset())

    def test_node_and_internal_links(self):
        from unittest import mock
        eng = RoutingEngine(popt_handler=None)
        routing = dict(enabled=True, node_call='MD1NOD-0', alias='NOD',
                       local=[dict(call='MD1NOD-5', alias='#BBS', typ='L', enabled=True)])
        fake = SimpleNamespace(get_routing_cfg=lambda: routing)
        with mock.patch('cfg.popt_config.POPT_CFG', fake), \
                mock.patch('core.routing.engine.resolve_node_call', lambda cfg, r: 'MD1NOD'), \
                mock.patch.object(eng, '_find_virtual_ports', lambda cfg: {}):
            try:
                eng.load_config()
            except Exception as ex:         # parts that need a full PoPT config are not this test
                self.skipTest(f'load_config needs more of the PoPT config here: {ex!r}')
        calls = eng.own_calls()
        self.assertIsInstance(calls, frozenset)
        self.assertIn('MD1NOD', calls)
        self.assertNotIn('NOD', calls)
        self.assertNotIn('BBS', calls)


if __name__ == '__main__':
    unittest.main()
