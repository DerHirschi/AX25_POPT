import cli  # noqa: F401
"""R49 Testwache NETROM-110: unreachable ways (quality >= HORIZON) and the damping in find_best()."""
import unittest

from core.routing.constants import HORIZON, INP
from core.routing.routing_db import Peer, RoutingDB
from tests.test_routing_flap_damp_r49 import _damp, _flap

A, B, DEST = 'MD1FPA', 'MD2FPB', 'MD9FPD'


class TestHorizonWays(unittest.TestCase):
    def setUp(self):
        self.db = RoutingDB()
        self.damp, _log = _damp()
        self.db.flap_damp = self.damp
        self.a, self.b = Peer(dict(call=A, port_id=1, typ=INP)), Peer(dict(call=B, port_id=1, typ=INP))
        self.a.quality, self.b.quality = 100, 150
        self.db.set_peers([self.a, self.b])

    def _wobble(self, peer):
        t = 0
        for _ in range(3):
            t = _flap(self.damp, peer, t + 10)

    def test_unreachable_other_way_is_no_alternative(self):
        """B sums to HORIZON (unreachable): A is the only real way and must stay unchanged"""
        self.db.update_route(self.a, DEST, 50)
        self.db.update_route(self.b, DEST, HORIZON - 100)
        self.assertEqual(self.db.getquality(self.b.routes[DEST].quality, self.b), HORIZON)
        self.assertEqual(self.db.find_best(DEST), (150, self.a))      # counter-check undamped
        self._wobble(self.a)
        self.assertEqual(self.db.find_best(DEST), (150, self.a))

    def test_damping_never_makes_unreachable_reachable(self):
        self.db.update_route(self.a, DEST, HORIZON - 50)
        self.db.update_route(self.b, DEST, HORIZON - 100)
        before = self.db.find_best(DEST)[0]
        self.assertEqual(before, HORIZON)
        self._wobble(self.a)
        self.assertGreaterEqual(self.db.find_best(DEST)[0], HORIZON)


if __name__ == '__main__':
    unittest.main()
