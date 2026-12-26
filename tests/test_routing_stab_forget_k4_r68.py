"""R68 review K4 (DEV-Core, KOORDINATION; doc/protokolle/ROUTING_STABILITAET.md §6.1): the hysteresis state of a
destination (Stability._cur, the way chosen last) goes when the destination leaves the table
(RoutingDB.drop_unreachable_nodes -> engine._on_nodes_lost -> Stability.forget). Before, only route_lost (with
echo_hold_s > 0) and a choice without candidates removed it: with echo_hold_s 0 _cur grew with nodes long gone up to
STATE_MAX, then new destinations got no hysteresis. A running hold-down (6.2) stays.
Counter check: on the old engine.py/stability.py test_dropped_node_forgotten and test_many_gone_nodes_no_growth fail.
Calls made up: MD1NOD own node, MD2NBA/MD3NBB neighbours, MD4DST and MD5xxx destinations."""
import cli  # noqa: F401  (import order)
import time
import unittest
from unittest import mock

from core.routing.routing_db import Node
from log_assert import assert_no_logs
from tests.l3_replay import Replay

T0 = (int(time.time()) // 3600 + 2) * 3600 + 30


class TestStabilityForget(unittest.TestCase):
    def setUp(self):
        self.t = T0
        p = mock.patch('time.time', lambda: self.t)
        p.start()
        self.addCleanup(p.stop)
        self.rp = Replay(node='MD1NOD', peers=[('MD2NBA', 'N'), ('MD3NBB', 'N')])
        self.e, self.db = self.rp.e, self.rp.e.db
        self.stab = self.e.stability
        self.stab.configure(dict(mode='active', hyst_pct=20, hyst_min=10, echo_hold_s=0, report_min_s=0,
                                 demote_factor=1))
        for call in ('MD2NBA', 'MD3NBB'):
            self.rp.peer(call).quality = 10

    def way(self, dest, quality=300, peer='MD2NBA'):
        with self.db.lock:
            self.db.nodes.setdefault(dest, Node(call=dest, alias='DST'))
            self.db.update_route(self.rp.peer(peer), dest, quality)
            q, p = self.db.find_best(dest)
        self.assertEqual(p.call, peer)

    def gone(self, *dests):
        with self.db.lock:
            for dest in dests:
                for peer in self.db.peers:
                    entry = peer.routes.get(dest)
                    if entry is not None:
                        entry.quality = entry.reported_quality = 0
            self.db.drop_unreachable_nodes()

    def test_dropped_node_forgotten(self):
        self.way('MD4DST')
        self.assertIn('MD4DST', self.stab._cur)
        with assert_no_logs(self, 'PoPT', level='WARNING'):
            self.gone('MD4DST')
        self.assertNotIn('MD4DST', self.db.nodes)
        self.assertNotIn('MD4DST', self.stab._cur)

    def test_many_gone_nodes_no_growth(self):
        dests = [f'MD5{chr(65 + i // 26)}{chr(65 + i % 26)}' for i in range(200)]
        for dest in dests:
            self.way(dest)
        self.gone(*dests)
        self.assertEqual([d for d in dests if d in self.stab._cur], [])

    def test_back_again_chosen_fresh(self):
        self.way('MD4DST', 300, 'MD2NBA')
        self.gone('MD4DST')
        self.way('MD4DST', 300, 'MD3NBB')       # only MD3NBB now: chosen, its state stored anew
        self.assertEqual(self.stab._cur['MD4DST'], {next(iter(self.stab._cur['MD4DST'])): 'MD3NBB'})

    def test_other_nodes_kept(self):
        self.way('MD4DST')
        self.way('MD4DSU')
        self.gone('MD4DST')
        self.assertIn('MD4DSU', self.stab._cur)

    def test_hold_down_stays(self):
        self.stab._hold['MD4DST'] = dict(t=time.time(), lost=self.rp.peer('MD2NBA'), before={}, down=set(),
                                         since=None)
        self.stab.forget(['MD4DST'])
        self.assertIn('MD4DST', self.stab._hold)

    def test_forget_never_raises(self):
        self.stab.forget(None)
        self.stab.forget([None, 7])


if __name__ == '__main__':
    unittest.main()
