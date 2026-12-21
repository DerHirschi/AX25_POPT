"""
Live bug 2026-12-21 (KOORDINATION, L4 over the node failed for ~30 min after a restart): a new
neighbour A was reported to an INP neighbour C with a MaxTime only after ~30 min. A first report
needs a time <= MaxTime/2 (TNN l3netrom.c); the smoothing starts at 3x the first measurement and
loses 1/8 per measurement, every 180 s. Meanwhile C's network had no way back to A, every
connect from A through the node got no answer. PoPT now measures a new or reset link every
L3_RTT_FAST_TIME s for the first L3_RTT_FAST_COUNT measurements.
Simulation like tests/test_routing_sim.py: B (the node) - C (INP, MaxTime 120) first, A later
over a slow link (B has A as N, A sends $N: N -> I).
"""
import cli  # noqa: F401  # Must be imported before UserDB/cfg to avoid circular imports.
import unittest

from core.routing import engine as engine_mod
from core.routing.constants import (INP, NETROM, L3_RTT_TIME, L3_RTT_FAST_TIME, L3_RTT_FAST_COUNT,
                                    L3_RTT_FAST_MAX, L3_RTT_FAST_WINDOW)
from tests import test_routing_sim as S

SLOW = 25           # extra ticks (10 ms) per frame on the wire: A-B round trip ~0.5 s


class FirstReportBase(unittest.TestCase):
    def setUp(self):
        S.WIRE.clear()
        S.ENGINES.clear()
        self.addCleanup(S.WIRE.clear)
        self.addCleanup(S.ENGINES.clear)
        self.a = S.make_engine('AAA', 'NODEA', [('BBB', INP)])
        self.b = S.make_engine('BBB', 'NODEB', [('AAA', NETROM), ('CCC', INP)])
        self.c = S.make_engine('CCC', 'NODEC', [('BBB', INP)])
        self.engines = (self.a, self.b, self.c)
        for eng in self.engines:
            S.ENGINES[eng.node_call] = eng
            eng._sim_t = 0
            eng.tic10 = (lambda e: (lambda: e._sim_t))(eng)
        self.c.params['l3_max_time'] = 120          # C tells B: MaxTime 1.2 s ($M)
        self.clock = 0
        self.extra = 0
        S.link(self.b, self.c)
        self.pump()
        self.tick(200)
        self.assertEqual(self.b.db.find_peer('CCC').maxtime, 120)

    def pump(self):
        while S.WIRE:
            target, conn, pid, data = S.WIRE.pop(0)
            for eng in self.engines:
                eng._sim_t += 1 + self.extra
            if pid != 'UI':
                target._handle(('rx', conn, pid, data))

    def tick(self, seconds):
        for _ in range(seconds):
            self.clock += 1
            for eng in self.engines:
                eng._sim_t += 100
                eng.l4.fast_service()
                eng.l3.l3rtt_service()
                eng.l4.second_tick()
            self.pump()
            if self.clock % 10 == 0:
                for eng in self.engines:
                    for peer in eng.db.peers:
                        eng.l3.brosrv10(peer)
                self.pump()

    def seconds_until_c_knows_a(self, limit):
        self.extra = SLOW
        S.link(self.a, self.b)
        self.pump()
        for second in range(1, limit + 1):
            self.tick(1)
            if self.c.db.iscall('AAA')[1] is not None:
                return second
        return None


class TestFirstReport(FirstReportBase):
    def test_new_neighbour_reaches_the_inp_neighbour_soon(self):
        seconds = self.seconds_until_c_knows_a(1800)
        self.assertIsNotNone(seconds, 'A never reported to C')
        self.assertLessEqual(seconds, 180)          # was ~730 s here, ~30 min live
        peer = self.b.db.find_peer('AAA')
        self.assertEqual(peer.typ, INP)
        self.assertLessEqual(self.b.db.find_best('AAA')[0], 60)     # <= MaxTime / 2

    def test_way_back_exists(self):
        """C can route to A once it is reported (the CONACK of a connect from A)."""
        self.assertIsNotNone(self.seconds_until_c_knows_a(1800))
        node, peer, quality = self.c.db.iscall('AAA')
        self.assertEqual(peer.call, 'BBB')
        self.assertTrue(quality)


class TestMeasureCadence(FirstReportBase):
    def test_fast_then_normal(self):
        S.link(self.a, self.b)
        self.pump()
        peer = self.b.db.find_peer('AAA')
        self.assertEqual(peer.rtt_fast, L3_RTT_FAST_COUNT)
        measured = []
        last = None
        for _ in range(L3_RTT_FAST_COUNT * L3_RTT_FAST_TIME + 400):
            self.tick(1)
            if peer.last_rtt and peer.rttstart == 0 and peer.rtt_time > 0 and peer.rtt_time != last:
                measured.append(peer.rtt_time)
            last = peer.rtt_time
        self.assertEqual(peer.rtt_fast, 0)
        self.assertIn(L3_RTT_FAST_TIME, measured)
        self.assertEqual(peer.rtt_time > L3_RTT_FAST_TIME, True)       # back to the TNN interval
        self.assertLessEqual(peer.rtt_time, L3_RTT_TIME)

    def test_link_reset_measures_fast_again(self):
        S.link(self.a, self.b)
        self.pump()
        self.tick(L3_RTT_FAST_COUNT * L3_RTT_FAST_TIME + 200)
        peer = self.b.db.find_peer('AAA')
        self.assertEqual(peer.rtt_fast, 0)
        self.b._link_reset(peer.conn)
        self.assertEqual(peer.rtt_fast, L3_RTT_FAST_COUNT)
        self.assertEqual(peer.rtt_time, 0)



class TestFlappingDamped(FirstReportBase):
    """Security review R25 SOLL-2: at most L3_RTT_FAST_MAX fast phases per hour and neighbour."""
    def setUp(self):
        super().setUp()
        self.now = 1000.0
        saved = engine_mod._fast_clock
        engine_mod._fast_clock = lambda: self.now
        self.addCleanup(setattr, engine_mod, '_fast_clock', saved)
        S.link(self.a, self.b)
        self.pump()
        self.peer = self.b.db.find_peer('AAA')

    def reset(self):
        self.b._link_reset(self.peer.conn)

    def test_three_fast_phases_then_tnn_interval(self):
        self.assertEqual(self.peer.rtt_fast, L3_RTT_FAST_COUNT)          # 1st: link up
        for _ in range(L3_RTT_FAST_MAX - 1):
            self.now += 60
            self.reset()
            self.assertEqual(self.peer.rtt_fast, L3_RTT_FAST_COUNT)
        self.now += 60
        self.reset()                                                     # one too many this hour
        self.assertEqual(self.peer.rtt_fast, 0)
        self.assertEqual(len(self.peer.rtt_fast_starts), L3_RTT_FAST_MAX)

    def test_flapping_link_measures_every_180_s(self):
        for _ in range(L3_RTT_FAST_MAX):
            self.now += 60
            self.reset()
        self.tick(1)                                                     # measurement at once
        self.tick(5)
        self.assertGreater(self.peer.rtt_time, L3_RTT_FAST_TIME)
        self.assertLessEqual(self.peer.rtt_time, L3_RTT_TIME)

    def test_window_slides(self):
        for _ in range(L3_RTT_FAST_MAX):
            self.now += 60
            self.reset()
        self.assertEqual(self.peer.rtt_fast, 0)
        self.now += L3_RTT_FAST_WINDOW                                   # an hour later
        self.reset()
        self.assertEqual(self.peer.rtt_fast, L3_RTT_FAST_COUNT)

    def test_per_neighbour(self):
        for _ in range(L3_RTT_FAST_MAX):
            self.now += 60
            self.reset()
        other = self.b.db.find_peer('CCC')
        self.now += 60
        self.b._link_reset(other.conn)
        self.assertEqual(other.rtt_fast, L3_RTT_FAST_COUNT)


if __name__ == '__main__':
    unittest.main()
