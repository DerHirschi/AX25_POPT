"""
PRP-145 (L1 rest, interop R82: PoPT against LinBPQ without INP3, link type N+): PoPT still reset the link exactly
180 s after the link set-up although it had logged 'link reset deferred: L2 still makes progress' just before. The
only L2 progress on the quiet link was the acknowledgement of our first L3RTT frame; at the timeout it was ~179 s old
(deferred), one second later older than L3_RTT_TIMEOUT (reset, without a line). The neighbour answered our polls
all the time. Now, until the neighbour's first echo on this link, every frame of it counts as live L2; a neighbour
that has echoed keeps the strict rule (NR-F4: only V(A) / V(R) count). A reset after a logged deferral logs a line.
Follow-up (KOORDINATION, PRP-313): such a neighbour whose L2 lived up to L3_RTT_DEFER_MAX without an echo works as
N- for this run instead of a reset, without a NODES of its own (LinBPQ with a NODES interval of 60 min); never one
that has echoed on the link; a later L3RTT echo makes it N+ again. K7: the poll answers count after an echo too.
Course of the capture with made-up calls (BBB of the simulation). Spec: doc/protokolle/netrom_popt_deviations.md.
"""
import logging
import unittest

from ax25.ax25_netrom import codec
from cfg import log_helpers
from core.routing.constants import L3_RTT_DEFER_MAX, L3_RTT_TIMEOUT, NETROM, THENET, TNN
from tests.test_routing_sim import WIRE, RoutingSimBase

POLL_S = 60         # the neighbour answers our T3 poll (RR) once a minute; no I frame of it


class PollsKeepTheLink(RoutingSimBase):
    typ_ab = TNN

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
        self.peer.soll_typ, self.peer.rtt_echoes = TNN, 0
        self.peer._apply_type(NETROM)

    def run_link(self, seconds, polls=True, i_frames=False):
        """ link just up; our first L3RTT goes out and is acknowledged after 1 s; no echo, no NODES of the
        neighbour; with polls it answers our poll every POLL_S s """
        self.a.l3.send_l3srtt_frame(self.peer)
        WIRE.clear()
        start = self.a._sim_t // 100
        for second in range(1, seconds + 1):
            self.a._sim_t += 100
            if second == 1:
                self.conn.vs += 1           # our L3RTT I frame acknowledged: V(A) moves
            if polls and second % POLL_S == 0:
                self.conn.rx_frame_count += 1
                if i_frames:
                    self.conn.vr = (self.conn.vr + 1) % 8      # an I frame of the neighbour in sequence
            self.a.l3.l3rtt_service()
            WIRE.clear()
        return [t - start for t in self.resets]

    def test_capture_course_no_disc_in_10_minutes(self):
        self.assertEqual(self.run_link(600), [])
        self.assertTrue(self.peer.rtt_deferred)

    def test_quiet_neighbour_still_reset_and_logged(self):
        """ no frame at all from the neighbour: reset as before, now with its own line after 'deferred' """
        with self.assertLogs('', level='INFO') as logs:
            got = self.run_link(L3_RTT_TIMEOUT + 10, polls=False)
        self.assertEqual(len(got), 1, got)
        self.assertTrue(L3_RTT_TIMEOUT <= got[0] <= L3_RTT_TIMEOUT + 2, got)
        text = '\n'.join(logs.output)
        self.assertIn('reset deferred', text)
        self.assertIn('deferral ends', text)

    def test_neighbour_that_echoed_is_held_by_its_polls_too(self):
        """ K7 (KOORDINATION): it echoed once on this link (Xnet): its answers to our polls hold the link as well;
        before, the strict NR-F4 rule reset it 1 s after an answered poll """
        self.peer.rtt_echoes = 1
        self.assertEqual(self.run_link(L3_RTT_TIMEOUT + 10), [])
        self.assertTrue(self.peer.rtt_deferred)

    def test_nodes_interval_60_min_no_disc_and_n_minus_after_defer_max(self):
        """ LinBPQ NODESINTERVAL 60: no NODES in the first 30 min; before: a reset at DEFER_MAX """
        with self.assertLogs('', level='WARNING') as logs:
            got = self.run_link(L3_RTT_DEFER_MAX + 120)
        self.assertEqual(got, [])
        self.assertEqual((self.peer.typ, self.peer.soll_typ), (THENET, TNN), 'N- for this run, the config N+')
        self.assertEqual(self.a.counters.get('l3rtt_no_partner_l2_nminus', 0), 1)
        self.assertEqual(self.a.counters.get('l3rtt_no_partner_nminus', 0), 0)
        self.assertTrue([r for r in logs.output if 'configured N+' in r and 'L2 lived' in r], logs.output)

    def test_not_before_defer_max(self):
        self.run_link(L3_RTT_DEFER_MAX - 10)
        self.assertEqual(self.peer.typ, NETROM)

    def test_echoed_neighbour_with_live_l2_reset_at_defer_max(self):
        """ it echoed on this link: never N- - the reset at DEFER_MAX stays (L3 of the neighbour gone) """
        self.peer.rtt_echoes = 1
        got = self.run_link(L3_RTT_DEFER_MAX + 10, i_frames=True)
        self.assertEqual(len(got), 1, got)
        self.assertEqual(self.peer.typ, NETROM)
        self.assertEqual(self.a.counters.get('l3rtt_no_partner_l2_nminus', 0), 0)

    def test_back_to_n_plus_on_a_later_echo(self):
        self.run_link(L3_RTT_DEFER_MAX + 10)
        self.assertEqual(self.peer.typ, THENET)
        frame = codec.encode_l3rtt(origin='BBB', tic10=5, srtt=0, rtt=0, ident=7, alias='LBQ5',
                                   version='MD5TNN', inp=False)
        self.a.l3.rx_l3rtt_frame(self.peer, 'BBB', 2, frame)
        self.assertEqual(self.peer.typ, TNN)


if __name__ == '__main__':
    unittest.main()
