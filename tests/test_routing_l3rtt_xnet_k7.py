"""
K7 (interop R82, PoPT a07c5a784 against Xnet, link type I): the link was reset every ~3.5-4 min although Xnet
answered every poll at once (RR F). The capture: Xnet reflects each L3RTT frame of PoPT within 2 ms. A frame that
PoPT sends on its own (not together with a delayed RR) came back so fast that its echo was handled in the same
10 ms tick as its send; the echo check wanted a later tick (tic >) and dropped it. The measurement stayed open, no
new one was sent, and 180 s later only Xnet's poll answer was left on the quiet link - which did not count after
the first echo (strict NR-F4 rule): 'deferral ends: no L2 progress for 180 s, link reset'.
Now an echo in the tick of its send counts (measured 2 = 20 ms, the minimum), and every frame of the neighbour
counts as live L2 also after its first echo (KOORDINATION): a reset for a missing echo only when its L2 stands still.
Course of the capture with the calls of the simulation. Spec: doc/protokolle/netrom_popt_deviations.md 3.22.
"""
import logging
import unittest

from ax25.ax25_netrom import codec
from cfg import log_helpers
from core.routing.constants import INP, L3_RTT_DEFER_MAX, L3_RTT_TIMEOUT, THENET
from tests.test_routing_sim import WIRE, RoutingSimBase

T3_S = 180          # our T3 poll on the quiet link: the neighbour answers at once (RR F)


class XnetCourse(RoutingSimBase):
    typ_ab = INP

    def setUp(self):
        super().setUp()
        disabled = logging.root.manager.disable
        logging.disable(logging.NOTSET)
        self.addCleanup(logging.disable, disabled)
        log_helpers._THROTTLE.reset()
        self.peer = self.a.db.find_peer('BBB')
        self.conn = self.peer.conn
        self.conn.vs = self.conn.vr = 0
        self.conn.rx_frame_count = 0
        self.resets = []
        self.a.links.reset = lambda peer, why='': self.resets.append(self.a._sim_t // 100)
        self.echoes = 0

    def our_rtt_frames(self):
        out = []
        for _eng, _conn, _pid, data in WIRE:
            head = codec.parse_l3(data)
            if head and head['destination'] == codec.L3RTT_CALL and head['origin'] == 'AAA':
                out.append(data)
        WIRE.clear()
        return out

    def run_link(self, seconds, echo=True, polls=True):
        """ link just up; the neighbour reflects each L3RTT frame of ours in the tick of its send (echo) and
        answers our T3 poll at once (polls); no other frame on the link """
        self.peer.rttstart, self.peer.rtt_time, self.peer.rtt_echoes = 0, 0, 0
        WIRE.clear()
        start = self.a._sim_t // 100
        self.a.l3.rtt_now(self.peer)
        for second in range(seconds + 1):
            if second:
                self.a._sim_t += 100
                if polls and second % T3_S == 0:
                    self.conn.rx_frame_count += 1
                self.a.l3.l3rtt_service()
            for data in self.our_rtt_frames():
                self.conn.vs = (self.conn.vs + 1) % 8           # ours acknowledged
                if echo:
                    self.conn.vr = (self.conn.vr + 1) % 8       # the echo, an I frame in sequence, same tick
                    self.conn.rx_frame_count += 1
                    self.a.l3.rx_frame(self.peer, codec.set_ttl(data, 1))
                    self.echoes += 1
        return [t - start for t in self.resets]

    def test_echo_in_the_tick_of_its_send_counts(self):
        WIRE.clear()
        self.peer.rtt_echoes = 0
        self.a.l3.send_l3srtt_frame(self.peer)
        data = self.our_rtt_frames()[0]
        self.a.l3.rx_frame(self.peer, codec.set_ttl(data, 1))     # no tick in between
        self.assertEqual(self.peer.rttstart, 0)
        self.assertEqual(self.peer.rtt_echoes, 1)
        self.assertEqual(self.peer.last_rtt, 2)

    def test_capture_course_no_reset_in_40_minutes(self):
        """ before: reset 180 s after the first echo handled in its own tick (here: the very first) """
        self.assertEqual(self.run_link(40 * 60), [])
        self.assertGreater(self.echoes, 12)                    # the fast series and one every 180 s after it
        self.assertEqual(self.a.counters.get('l3rtt_reset_deferred', 0), 0)

    def test_echoed_neighbour_answering_polls_is_not_reset_at_the_timeout(self):
        """ its L3 is silent after the first echo, its L2 answers every poll: deferred, no reset at 180 s """
        self.run_link(1)
        self.assertEqual(self.peer.rtt_echoes, 1)
        self.peer.rtt_fast = 0
        resets_before = list(self.resets)
        start = self.a._sim_t // 100
        self.peer.rtt_time = 0
        for second in range(1, L3_RTT_TIMEOUT * 3):
            self.a._sim_t += 100
            if second % T3_S == 0 or second == 1:
                self.conn.rx_frame_count += 1
            self.a.l3.l3rtt_service()
            self.our_rtt_frames()            # no echo any more
        self.assertEqual(self.resets, resets_before, [t - start for t in self.resets])
        self.assertTrue(self.peer.rtt_deferred)

    def test_echoed_neighbour_with_l2_standstill_is_reset(self):
        """ unchanged: after an echo, no frame of the neighbour at all - reset 180 s after the last one """
        self.run_link(1)
        self.peer.rtt_fast = 0
        start = self.a._sim_t // 100
        self.peer.rtt_time = 0
        for _second in range(1, L3_RTT_TIMEOUT + 10):
            self.a._sim_t += 100
            self.a.l3.l3rtt_service()
            self.our_rtt_frames()
        got = [t - start for t in self.resets]
        self.assertEqual(len(got), 1, got)
        self.assertTrue(L3_RTT_TIMEOUT <= got[0] <= L3_RTT_TIMEOUT + 3, got)

    def test_echoed_neighbour_silent_l3_still_reset_at_defer_max(self):
        """ unchanged: L2 answers, its L3 never echoes again - reset at L3_RTT_DEFER_MAX (L3 gone), not N- """
        self.run_link(1)
        self.peer.rtt_fast = 0
        start = self.a._sim_t // 100
        self.peer.rtt_time = 0
        with self.assertLogs('', level='WARNING') as logs:
            for second in range(1, L3_RTT_DEFER_MAX + 30):
                self.a._sim_t += 100
                if second % T3_S == 0 or second == 1:
                    self.conn.rx_frame_count += 1
                self.a.l3.l3rtt_service()
                self.our_rtt_frames()
                if self.resets:
                    break
        got = [t - start for t in self.resets]
        self.assertEqual(len(got), 1, got)
        self.assertTrue(L3_RTT_DEFER_MAX <= got[0] <= L3_RTT_DEFER_MAX + 3, got)
        self.assertNotEqual(self.peer.typ, THENET, 'an echoed neighbour never becomes N- (PRP-145)')
        self.assertTrue([r for r in logs.output if 'L3 of the neighbour gone' in r], logs.output)


if __name__ == '__main__':
    unittest.main()
