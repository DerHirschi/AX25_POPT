"""PRIO 10: all routing locks as data for the GUI (core/routing/locks.py, snapshot part 'locks')."""
import time
import unittest
from types import SimpleNamespace

from core.routing import locks as L
from core.routing.engine import RoutingEngine
from core.routing.routing_db import Peer
from core.routing.route_check import PairState, DEAD


def _peer(call, port=0, **cfg):
    peer = Peer(dict(call=call, port_id=port, **cfg))
    return peer


class _Clock:
    def __init__(self, t=1000.0):
        self.t = t

    def __call__(self):
        return self.t


class TestCollect(unittest.TestCase):
    def test_link_cfg_and_auto(self):
        a = _peer('MD1AAA', no_export_via=['MD2BBB'], no_transit_with=['MD3CCC'])
        b = _peer('MD2BBB')
        auto = _peer('MD4AUT')
        auto.lock_export_all = auto.lock_transit_all = True
        local = _peer('MD5LOC')
        local.internal = True
        local.lock_export_all = True                 # internal links are never locked
        entries = L.collect([a, b, auto, local])
        got = [(e['kind'], e['source'], e['link'], e['other'], e['both']) for e in entries]
        self.assertEqual(got, [('export', 'link_cfg', 'MD1AAA', 'MD2BBB', False),
                               ('transit', 'link_cfg', 'MD1AAA', 'MD3CCC', True),
                               ('export', 'auto', 'MD4AUT', '*', True),
                               ('transit', 'auto', 'MD4AUT', '*', True)])

    def test_routes_manual_check_probation(self):
        state = PairState('MD7DST', 'MD2BBB')
        state.state, state.blocked, state.since, state.lock = DEAD, True, 500.0, 120.0
        check = SimpleNamespace(cfg={'blocked': [['MD6DST', 'MD1AAA']]}, pairs={('MD7DST', 'MD2BBB'): state})
        db = SimpleNamespace(route_penalty={('MD8DST', 'MD1AAA'): [4, 100]},
                             route_blocks={('MD6DST', 'MD1AAA'): 0, ('MD7DST', 'MD2BBB'): 50,
                                           ('MD9DST', 'MD2BBB'): 0})
        entries = L.collect([], check, db)
        got = [(e['kind'], e['source'], e['dest'], e['via']) for e in entries]
        self.assertEqual(got, [('route', 'manual', 'MD6DST', 'MD1AAA'), ('route', 'check', 'MD7DST', 'MD2BBB'),
                               ('penalty', 'probation', 'MD8DST', 'MD1AAA'),
                               ('route', 'check', 'MD9DST', 'MD2BBB')])     # block without known cause
        self.assertEqual((entries[1]['since'], entries[1]['until'], entries[1]['state']), (500.0, 620.0, 'dead'))
        self.assertEqual(entries[2]['factor'], 4)

    def test_summary_codes(self):
        a = _peer('MD1AAA', no_export_via=['MD2BBB'], no_transit_with=['MD3CCC'])
        db = SimpleNamespace(route_penalty={('MD8DST', 'MD1AAA'): [2, 100]},
                             route_blocks={('MD6DST', 'MD1AAA'): 0, ('MD7DST', 'MD1AAA'): 0})
        res = L.build([a], None, db)
        self.assertEqual(res['links']['MD1AAA']['codes'], 'E< T R2 P1')
        self.assertEqual(res['links']['MD2BBB']['codes'], 'E>')
        self.assertEqual(res['links']['MD3CCC']['codes'], 'T')
        self.assertEqual(res['dests']['MD6DST'], dict(routes=1, penalties=0, vias=['MD1AAA'], codes='R1'))
        self.assertEqual([e['kind'] for e in L.for_link(res, 'MD2BBB')], ['export'])
        self.assertEqual([e['via'] for e in L.for_dest(res, 'MD8DST')], ['MD1AAA'])


class TestSeen(unittest.TestCase):
    def test_since_none_at_start_then_first_seen(self):
        clock = _Clock()
        seen = L.LockSeen(clock)
        a = _peer('MD1AAA', no_export_via=['MD2BBB'])
        self.assertIsNone(L.build([a], seen=seen)['entries'][0]['since'])     # older than PoPT
        clock.t = 1060.0
        a2 = _peer('MD1AAA', no_export_via=['MD2BBB', 'MD3CCC'])
        entries = L.build([a2], seen=seen)['entries']
        self.assertEqual([e['since'] for e in entries], [None, 1060.0])
        clock.t = 1100.0
        L.build([a], seen=seen)                                              # MD3CCC lifted
        clock.t = 1200.0
        self.assertEqual([e['since'] for e in L.build([a2], seen=seen)['entries']], [None, 1200.0])


class TestEngine(unittest.TestCase):
    def test_snapshot_part_locks(self):
        eng = RoutingEngine(popt_handler=None)
        a = _peer('MD1AAA', no_transit_with=['MD2BBB'])
        eng.db.peers = [a]
        eng.check.cfg = {'blocked': [['MD6DST', 'MD1AAA']]}
        with eng.db.lock:
            snap = eng.build_snapshot(['locks'])
        locks = snap['locks']
        self.assertEqual([(e['kind'], e['source']) for e in locks['entries']],
                         [('transit', 'link_cfg'), ('route', 'manual')])
        self.assertEqual(locks['links']['MD1AAA']['codes'], 'T R1')
        self.assertGreater(locks['started'], time.time() - 60)
        self.assertIn('locks', snap['parts'])
        self.assertFalse(hasattr(eng, 'locks'))                  # only via the snapshot (NETROM-60)

    def test_failing_step_does_not_stop_the_minute_tick(self):
        eng = RoutingEngine(popt_handler=None)
        eng.history.enabled = False
        minutes = []
        eng.db.minute_tick = lambda *a: minutes.append(1)
        eng.lock_seen = None
        eng._locks = lambda: 1 / 0
        eng._inventory_wanted = time.monotonic()
        eng.inventory = SimpleNamespace(update=lambda e: [][1])
        with self.assertLogs('PoPT', level='ERROR') as logs:
            with eng.db.lock:
                eng._second_tick(60)
                eng._second_tick(120)                            # same errors: logged once
        self.assertEqual(minutes, [1, 1])
        self.assertEqual(len([r for r in logs.records if 'step failed' in r.getMessage()]), 2)


if __name__ == '__main__':
    unittest.main()
