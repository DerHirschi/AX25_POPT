"""PRIO 64 A1 (PoPT, not in TNN): a disturbed L2 link counts as quality 0 (core/routing/link_fault.py),
switch params['link_fault'], off by default."""
import unittest

from core.routing import link_fault as F
from core.routing.constants import DEFAULT_PARAMS, INP
from core.routing.routing_db import Peer, RoutingDB


class _Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


class _Conn:
    def __init__(self):
        self.n2 = 0
        self.tx_buf_unACK = {}


class _Port:
    def __init__(self, up=True):
        self.up = up

    def device_up(self):
        return self.up


def _peer(call='MD2NBR'):
    peer = Peer(dict(call=call, port_id=1, typ=INP))
    peer.link_state = 'up'
    peer.conn = _Conn()
    return peer


class TestSignals(unittest.TestCase):
    def setUp(self):
        self.clock = _Clock()
        self.lf = F.LinkFault(self.clock)
        self.peer = _peer()
        self.port = _Port()
        self.log = []

    def tick(self, enabled=True, seconds=1):
        changed = []
        for _ in range(seconds):
            self.clock.t += 1
            changed += self.lf.update([self.peer], lambda _id: self.port, lambda k, x: self.log.append((k, x)),
                                      enabled)
        return changed

    def test_default_off(self):
        self.assertEqual(DEFAULT_PARAMS['link_fault'], 0)
        self.peer.conn.n2 = 5
        self.tick(enabled=False)
        self.assertFalse(self.peer.fault)

    def test_n2_and_hysteresis(self):
        self.peer.conn.n2 = F.FAULT_N2
        self.assertEqual(self.tick(), [self.peer])
        self.assertTrue(self.peer.fault)
        self.assertIn('n2', self.log[-1][1])
        self.peer.conn.n2 = 0
        self.tick(seconds=int(F.FAULT_CLEAR_S) - 2)
        self.assertTrue(self.peer.fault)                 # not good again before FAULT_CLEAR_S
        self.assertEqual(self.tick(seconds=3), [self.peer])
        self.assertFalse(self.peer.fault)

    def test_device_down(self):
        self.port.up = False
        self.tick()
        self.assertTrue(self.peer.fault)
        self.assertIn('device down', self.log[-1][1])

    def test_unacked_standing_still(self):
        self.peer.conn.tx_buf_unACK = {3: 'f', 4: 'g'}
        self.tick(seconds=int(F.FAULT_UNACK_S) - 1)
        self.assertFalse(self.peer.fault)
        self.peer.conn.tx_buf_unACK = {4: 'g', 5: 'h'}  # progress: oldest moved
        self.tick(seconds=int(F.FAULT_UNACK_S) - 1)
        self.assertFalse(self.peer.fault)
        self.tick(seconds=2)
        self.assertTrue(self.peer.fault)

    def test_switched_off_clears_at_once(self):
        self.peer.conn.n2 = 9
        self.tick()
        self.assertTrue(self.peer.fault)
        self.tick(enabled=False)
        self.assertFalse(self.peer.fault)

    def test_link_down_clears(self):
        self.peer.conn.n2 = 9
        self.tick()
        self.peer.link_state = 'down'
        self.tick()
        self.assertFalse(self.peer.fault)

    def test_fakes_without_attributes(self):
        class Bare:
            call, port_id, is_up, conn = 'MD3BAR', 1, True, object()
        self.lf.update([Bare()], lambda _id: object(), lambda k, x: None, True)


class TestQuality(unittest.TestCase):
    def test_disturbed_neighbour_is_not_best(self):
        db = RoutingDB()
        a, b = _peer('MD2AAA'), _peer('MD2BBB')
        a.quality = b.quality = 100
        db.set_peers([a, b])
        db.update_route(a, 'MD4FAR', 150)
        db.update_route(b, 'MD4FAR', 140)
        best = db.find_best('MD4FAR')[1]
        best.fault = True
        other = a if best is b else b
        self.assertIs(db.find_best('MD4FAR')[1], other)
        other.fault = True
        self.assertEqual(db.find_best('MD4FAR'), (0, None))


if __name__ == '__main__':
    unittest.main()
