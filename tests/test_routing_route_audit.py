"""Route audit (PRIO 73 R3): E2 'best' events of the routing and the provider 'netrom_routes'."""
import unittest
from unittest import mock
from types import SimpleNamespace

from core.routing import history as H
from core.routing import route_stat_provider as R
from core.routing.constants import DEFAULT_PARAMS, INP
from core.routing.engine import RoutingEngine
from core.routing.routing_db import Peer


class _Clock:
    def __init__(self, t=100000.0):
        self.t = t

    def __call__(self):
        return self.t


class TestBestTracker(unittest.TestCase):
    def setUp(self):
        self.clock = _Clock()
        self.best = H.BestTracker(self.clock)
        self.db = SimpleNamespace(nodes={'MD4FAR': None})
        self.now = {'MD4FAR': 'MD2NBR'}
        self.log = []

    def tick(self, peer=None, minutes=1):
        if peer is not None:
            self.now['MD4FAR'] = peer
        self.clock.t += 60 * minutes
        self.best.update(self.db, lambda d: self.now.get(d, ''), lambda k, x: self.log.append((k, x)))

    def test_first_sight_logs_nothing(self):
        self.tick()
        self.assertEqual(self.log, [])

    def test_change_is_logged(self):
        self.tick()
        self.tick('MD3ALT')
        self.assertEqual(self.log, [('best', 'MD4FAR MD2NBR>MD3ALT')])
        self.assertEqual(H.parse_best(self.log[0][1]), ('MD4FAR', 'MD2NBR', 'MD3ALT', 0))

    def test_unreachable_is_dash(self):
        self.tick()
        self.tick('')
        self.assertEqual(self.log, [('best', 'MD4FAR MD2NBR>-')])
        self.assertEqual(H.parse_best('MD4FAR MD2NBR>-')[2], '')

    def test_throttled_to_one_per_gap(self):
        self.tick()
        self.tick('MD3ALT')                 # logged
        self.tick('MD2NBR')                 # within the gap: counted only
        self.tick('MD3ALT')
        self.tick('MD5OTH')
        self.assertEqual(len(self.log), 1)
        self.tick(minutes=H.BEST_MIN_GAP / 60)
        self.assertEqual(self.log[-1], ('best', 'MD4FAR MD3ALT>MD5OTH +2'))
        self.assertEqual(H.parse_best(self.log[-1][1])[3], 2)

    def test_back_to_logged_within_gap_and_quiet_after(self):
        self.tick()
        self.tick('MD3ALT')
        self.tick('MD2NBR')
        self.tick('MD3ALT', minutes=H.BEST_MIN_GAP / 60)   # current equals logged: nothing new
        self.assertEqual(len(self.log), 1)

    def test_changes_keep_both_neighbours(self):
        """R6 N4/N5: every change keeps the old and the new neighbour ('' = not reachable), capped."""
        self.tick()
        self.tick('MD3ALT')
        self.tick('')
        t = self.clock.t
        self.assertEqual(self.best.changes(0), {'MD4FAR': [(t - 60, 'MD2NBR', 'MD3ALT'), (t, 'MD3ALT', '')]})
        self.assertEqual(self.best.changes(t), {'MD4FAR': [(t, 'MD3ALT', '')]})
        for i in range(H.BestTracker.RECENT_MAX + 5):
            self.tick(f'MD{i % 2 + 5}XX')
        self.assertEqual(len(self.best.changes(0)['MD4FAR']), H.BestTracker.RECENT_MAX)

    def test_counts_in_memory_and_removed_destination(self):
        self.tick()
        self.tick('MD3ALT')
        self.tick('MD2NBR')
        self.assertEqual(self.best.counts(0), {'MD4FAR': 2})
        self.assertEqual(self.best.counts(self.clock.t + 1), {})
        self.db.nodes = {}
        self.tick()
        self.assertEqual(self.best.counts(0), {})

    def test_parse_best_garbage(self):
        self.assertEqual(H.parse_best('nonsense'), ('', '', '', 0))


def make_engine():
    eng = RoutingEngine(popt_handler=None)
    eng.enabled = True
    eng.node_call = 'MD1NOD'
    eng.params = dict(DEFAULT_PARAMS)
    nbr = Peer(dict(call='MD2NBR', alias='NBR', port_id=2, typ=INP))
    alt = Peer(dict(call='MD3ALT', alias='ALT', port_id=3, typ=INP))
    eng.db.set_peers([nbr, alt])
    for peer in (nbr, alt):
        peer.link_state = 'up'
        peer.quality = peer.my_quality = 200
    eng.db.add_node('MD4FAR').alias = 'FAR'
    eng.db.update_route(nbr, 'MD4FAR', 150)
    eng.db.update_route(alt, 'MD4FAR', 100)
    return eng, nbr, alt


class TestEngineE2(unittest.TestCase):
    def test_minute_tick_logs_best_change(self):
        eng, nbr, alt = make_engine()
        eng.history.enabled = False
        eng._check_node_call = lambda: None         # no PoPT station config in this test
        eng.best = H.BestTracker(_Clock())
        with eng.db.lock:
            eng._second_tick(60)
            first = eng._best_peer('MD4FAR')
            other = alt if first == nbr.call else nbr
            eng.db.update_route(nbr if other is alt else alt, 'MD4FAR', 0)
            eng.best._clock.t += H.BEST_MIN_GAP
            eng._second_tick(120)
        best = [x for _t, k, x in eng.db.changes if k == 'best']
        self.assertEqual(best, [f'MD4FAR {first}>{other.call}'])


class _FakeEngine:
    def __init__(self, snap, events=(), paths=None, counts=None):
        self.snap, self.wanted = snap, []
        self.history = SimpleNamespace(path='/nonexistent/routing')
        self.check = SimpleNamespace(paths=paths or {})
        self.best = SimpleNamespace(counts=lambda since: dict(counts or {}))
        self.events = list(events)

    def want_snapshot(self, *parts):
        self.wanted.extend(parts)

    def latest_snapshot(self):
        return self.snap


SNAP = dict(
    nodes=[dict(call='MD4FAR', alias='FAR', best_peer='MD2NBR', routes=[
        dict(peer='MD2NBR', port_id=2, typ='I', route_quality=150, quality=153, lt=3, updated=99000.0),
        dict(peer='MD3ALT', port_id=3, typ='I', route_quality=100, quality=0, lt=4, updated=98000.0)]),
        dict(call='MD2NBR', alias='NBR', best_peer='MD2NBR', routes=[
            dict(peer='MD2NBR', port_id=2, typ='I', route_quality=255, quality=255, lt=1, updated=99500.0)])],
    check=dict(pairs=[dict(dest='MD4FAR', nbr='MD3ALT', state='dead')]))
EVENTS = [dict(t=99100.0, k='best', x='MD4FAR MD3ALT>MD2NBR +2', l=''),
          dict(t=99200.0, k='node-', x='MD5GON', l=''),
          dict(t=99300.0, k='link', x='MD2NBR up', l='MD2NBR'),
          dict(t=99400.0, k='node+', x='MD4FAR FAR', l='')]


def make_provider(snap=SNAP, events=EVENTS, **kw):
    eng = _FakeEngine(snap, events, **kw)
    ports = {2: SimpleNamespace(portname='AXIP'), 3: SimpleNamespace(portname='CB')}
    prov = R.NetRomRoutesProvider(get_engine=lambda: eng, get_ports=lambda: ports, clock=_Clock(),
                                  loader=lambda path, since, until, events=True: dict(hours=[], events=list(eng.events)))
    return prov, eng


class TestProvider(unittest.TestCase):
    def test_kind_and_area(self):
        prov, _eng = make_provider()
        self.assertEqual((prov.id, prov.area, prov.route_kind), ('netrom_routes', 'routes', 'netrom'))
        self.assertEqual(prov.available(), (True, ''))
        self.assertEqual(R.NetRomRoutesProvider(get_engine=lambda: None).available()[0], False)

    def test_rows_follow_route_columns(self):
        prov, eng = make_provider()
        rows = prov.routes(0, 100000.0).rows
        self.assertIn('nodes', eng.wanted)
        self.assertEqual(rows[0], ['MD2NBR|MD2NBR|2', 'MD2NBR', [], '2 AXIP', 99500.0, 99500.0, None, None, 100.0])
        far = [r for r in rows if r[1] == 'MD4FAR']
        self.assertEqual([r[2] for r in far], [['MD2NBR'], ['MD3ALT']])          # best first
        self.assertEqual(far[0][8], R.percent(153))
        self.assertEqual(far[1][8], 0.0)

    def test_filters(self):
        prov, _eng = make_provider()
        self.assertEqual([r[0] for r in prov.routes(0, 1e9, {'port': 3}).rows], ['MD4FAR|MD3ALT|3'])
        self.assertEqual([r[0] for r in prov.routes(0, 1e9, {'port': '3 CB'}).rows], ['MD4FAR|MD3ALT|3'])
        self.assertEqual(len(prov.routes(0, 1e9, {'search': 'alt'}).rows), 1)
        self.assertEqual(len(prov.routes(0, 1e9, {'search': 'far'}).rows), 2)     # alias

    def test_detail_chain_events_and_facts(self):
        prov, _eng = make_provider(paths={'MD4FAR': ['MD2NBR', 'MD7MID', 'MD4FAR']})
        det = prov.route_detail('MD4FAR|MD2NBR|2', 0, 100000.0)
        self.assertEqual(det['chain'], ['*', 'MD2NBR', 'MD7MID', 'MD4FAR'])      # NRR path
        self.assertEqual([r[1] for r in det['rows']], ['ra_d_nr_best', 'ra_d_nr_link', 'ra_d_nr_node_up'])
        self.assertEqual(det['rows'][0][2], {'old': 'MD3ALT', 'new': 'MD2NBR', 'more': 2})
        facts = det['facts']
        self.assertEqual((facts['best'], facts['hops'], facts['check'], facts['best_changes_24h']),
                         (True, 3, 'ok', 3))
        alt = prov.route_detail('MD4FAR|MD3ALT|3', 0, 100000.0)
        self.assertEqual(alt['chain'], ['*', 'MD3ALT', 'MD4FAR'])                 # NRR path is another one
        self.assertEqual((alt['facts']['best'], alt['facts']['check']), (False, 'dead'))
        self.assertIsNone(prov.route_detail('broken', 0, 1))

    def test_kpis_and_facts(self):
        prov, _eng = make_provider(counts={'MD4FAR': 7})
        kpis = {k.id: k.value for k in prov.kpis(0, 100000.0)}
        self.assertEqual(kpis, {'destinations': 2.0, 'alternatives': 0.0, 'best_changes': 3.0, 'dead': 1.0})
        facts = prov.facts()
        self.assertEqual(facts['flapping'], ['MD4FAR'])
        self.assertEqual(facts['check'], {'MD4FAR|MD3ALT': {'state': 'dead', 'since': 0.0, 'blocked': False}})
        self.assertEqual((facts['suspects'], facts['pingpong']), ({}, []))  # tracker without neighbours

    def test_facts_n3_since_and_blocked(self):
        snap = dict(SNAP, check=dict(pairs=[dict(dest='MD4FAR', nbr='MD3ALT', state='dead', since=1000.0,
                                                 blocked=True)]))
        prov, _eng = make_provider(snap=snap)
        self.assertEqual(prov.facts()['check'],
                         {'MD4FAR|MD3ALT': {'state': 'dead', 'since': 1000.0, 'blocked': True}})

    def test_facts_n4_suspects_and_n5_pingpong(self):
        prov, eng = make_provider()
        hist = {'MD4FAR': [(99000.0, 'MD2NBR', 'MD3ALT'), (99100.0, 'MD3ALT', 'MD2NBR'),
                           (99200.0, 'MD2NBR', 'MD3ALT')],
                'MD6ONE': [(99300.0, 'MD2NBR', 'MD3ALT')],                    # one change: no ping-pong
                'MD7GON': [(99000.0, 'MD2NBR', ''), (99100.0, '', 'MD2NBR')]}  # unreachable between
        eng.best = SimpleNamespace(changes=lambda since: {d: [c for c in v if c[0] >= since] for d, v in hist.items()})
        facts = prov.facts()
        self.assertEqual(facts['best_changes_24h'], {'MD4FAR': 3, 'MD6ONE': 1, 'MD7GON': 2})
        self.assertEqual(facts['suspects'], {'MD2NBR': {'changes': 6, 'dests': 3},
                                             'MD3ALT': {'changes': 4, 'dests': 2}})
        self.assertEqual(facts['pingpong'], [{'dest': 'MD4FAR', 'a': 'MD2NBR', 'qa': 153, 'b': 'MD3ALT', 'qb': 0,
                                              'changes': 3}])

    def test_without_snapshot_or_history(self):
        # user find 24.12.: no snapshot published (yet) is no answer (None), not 'no routes' - the window
        # keeps what it shows; with a snapshot but without history the detail has no rows
        prov, eng = make_provider(snap=None, events=[])
        with mock.patch.object(R, 'SNAP_WAIT_S', 0.05), mock.patch.object(R, 'SNAP_POLL_S', 0.005):
            self.assertIsNone(prov.routes(0, 1))
            self.assertIsNone(prov.facts())
            self.assertIsNone(prov.route_detail('MD4FAR|MD2NBR|2', 0, 1))
        eng.snap = dict(SNAP)
        self.assertEqual(prov.facts()['best_changes_24h'], {})
        eng.history = None
        self.assertEqual(prov.route_detail('MD4FAR|MD2NBR|2', 0, 1)['rows'], [])

    def test_make(self):
        self.assertIsNone(R.make(None))
        core = SimpleNamespace(get_routing_engine=lambda: None, port_manager=SimpleNamespace(ax25_ports={}))
        self.assertEqual(R.make(core).available()[0], False)


if __name__ == '__main__':
    unittest.main()
