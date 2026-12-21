"""PRIO 64 A2 (PoPT, not in TNN): L4 retry grace when the best neighbour to a circuit's node changes.

Simulation, four engines in a square:  AAA - BBB - CCC  and  AAA - DDD - CCC.
A circuit AAA -> CCC loses frames on its first hop; the route changes to the other neighbour only after the
last L4 retry went out. Without the grace the circuit ends at the next timeout, with it the data arrives."""
import unittest
from unittest import mock

from ax25.ax25_netrom import l4 as L4
from core.routing.constants import INP, L4_RETRY
from tests import test_routing_sim as S


class TestRetryGrace(unittest.TestCase):
    def setUp(self):
        S.WIRE.clear()
        S.ENGINES.clear()
        self.a = S.make_engine('AAA', 'NODEA', [('BBB', INP), ('DDD', INP)])
        self.b = S.make_engine('BBB', 'NODEB', [('AAA', INP), ('CCC', INP)])
        self.c = S.make_engine('CCC', 'NODEC', [('BBB', INP), ('DDD', INP)])
        self.d = S.make_engine('DDD', 'NODED', [('AAA', INP), ('CCC', INP)])
        self.all = (self.a, self.b, self.c, self.d)
        for eng in self.all:
            S.ENGINES[eng.node_call] = eng
            eng._sim_t = 0
            eng.tic10 = (lambda e: (lambda: e._sim_t))(eng)
        S.link(self.a, self.b)
        S.link(self.b, self.c)
        S.link(self.a, self.d)
        S.link(self.d, self.c)
        S.pump()
        self.advance(30)

    def tearDown(self):
        S.WIRE.clear()
        S.ENGINES.clear()

    def advance(self, seconds):
        for sec in range(seconds):
            for eng in self.all:
                eng._sim_t += 100
            S.run_seconds(self.all, 1)
            for eng in self.all:
                eng.dispatch_sessions()     # L4 events (end of a circuit) to the sessions
            if sec % 10 == 9:
                for eng in self.all:
                    for peer in eng.db.peers:
                        eng.l3.brosrv10(peer)
                S.pump()

    def _scenario(self):
        """circuit up, then the first hop goes silent; after the last retry the route moves to the other
        neighbour (as A1 or a link-down would do). Returns (session, remote session, circuit)."""
        session = S.FakeSession()
        cir = self.a.l4.connect(session, 'CCC', 'MD5USR')
        S.pump()
        self.advance(2)
        self.assertEqual(session.state, 'connected')
        remote = self.c.sessions[0]
        self.a.l4.queue_user_data(cir, b'one\r')
        self.advance(2)
        self.assertEqual(bytes(remote.rx), b'one\r')
        first = cir.last_peer
        self.assertIsNotNone(first)
        first.conn.send_l3_frame = lambda payload, pid=0xCF: True          # first hop silent
        self.a.l4.queue_user_data(cir, b'two\r')
        for _ in range(600):
            self.advance(1)
            if cir.txq and cir.txq[0][4] >= L4_RETRY - 1:
                break
        self.assertEqual(cir.txq[0][4], L4_RETRY - 1)                      # last retry is out
        other = next(p for p in self.a.db.peers if p is not first)
        first.quality = 0                                                   # route moves to the other one
        for entry in first.routes.values():
            entry.quality = 0
        self.assertIs(self.a.db.iscall('CCC')[1], other)
        return session, remote, cir

    def test_circuit_survives_with_grace(self):
        session, remote, cir = self._scenario()
        self.advance(120)
        self.assertEqual(session.state, 'connected')
        self.assertEqual(bytes(remote.rx), b'one\rtwo\r')
        self.assertTrue(any('retries reset' in x for _t, k, x in self.a.db.changes if k == 'l4'))

    def test_circuit_ends_without_grace(self):
        with mock.patch.object(L4.NetRomL4, '_retry_grace', lambda self, cir: None):
            session, remote, cir = self._scenario()
            self.advance(120)
        self.assertEqual(session.state, 'disc:failure')
        self.assertEqual(bytes(remote.rx), b'one\r')

    def test_route_change_before_first_repeat(self):
        """the route moves while the open frame was sent only once (fast fault detection, A1): the first
        repeat already goes the new way, its tries still count from the old one -> reset once"""
        session = S.FakeSession()
        cir = self.a.l4.connect(session, 'CCC', 'MD5USR')
        S.pump()
        self.advance(2)
        self.a.l4.queue_user_data(cir, b'one\r')
        self.advance(2)
        first = cir.last_peer
        first.conn.send_l3_frame = lambda payload, pid=0xCF: True          # first hop silent
        self.a.l4.queue_user_data(cir, b'two\r')
        self.advance(1)
        self.assertEqual(cir.txq[0][4], 0)                                  # sent once, over the dead hop
        other = next(p for p in self.a.db.peers if p is not first)
        first.quality = 0
        for entry in first.routes.values():
            entry.quality = 0
        self.assertIs(self.a.db.iscall('CCC')[1], other)
        for _ in range(120):
            self.advance(1)
            if cir.grace_at is not None:
                break
        self.assertIsNotNone(cir.grace_at)
        self.assertIs(cir.last_peer, other)
        self.assertTrue(any(f'route {first.call}>{other.call}, retries reset' in x
                            for _t, k, x in self.a.db.changes if k == 'l4'))
        self.advance(60)
        self.assertEqual(session.state, 'connected')

    def test_grace_once_per_gap(self):
        session, remote, cir = self._scenario()
        self.advance(3)
        first_grace = cir.grace_at
        self.assertIsNotNone(first_grace)
        # the route flips back at once: no second grace within L4_GRACE_GAP
        cir.txq.append([b'x', False, 0, 1000, 2])
        cir.vs = (cir.vs + 1) & 0xFF
        cir.last_peer = next(p for p in self.a.db.peers if p is not cir.last_peer)
        self.a.l4._retry_grace(cir)
        self.assertEqual(cir.grace_at, first_grace)


if __name__ == '__main__':
    unittest.main()
