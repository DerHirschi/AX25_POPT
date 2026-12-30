"""
PRP-143 L1 (interop R82: PoPT against LinBPQ without INP3, link type N+): the neighbour never sent our L3RTT frames
back, so its type stayed unknown (N) - no broadcast to it (L4NOBAKE) and an L3RTT reset every L3_RTT_TIMEOUT s
(DISC/SABM every ~3 min in the capture, 'link reset deferred' only while L2 moved). Now: a neighbour configured N+
that never echoed on this link but sends classic NODES UI broadcasts (within OBC_BRO) works as N- for this run -
no reset, UI NODES both ways, quality from the L2 times; the config keeps N+. A TNN neighbour (it echoes) and one
that sends nothing are reset as before (TNN). The course of the capture, made-up calls (MD<n>xxx stand for the
neighbours AAA/BBB of the simulation). Spec: doc/protokolle/netrom_popt_deviations.md.
"""
import logging
import unittest
from unittest import mock

from ax25.ax25_netrom import codec
from cfg import log_helpers
from core.routing.constants import L3_RTT_TIMEOUT, NETROM, OBC_BRO, THENET, TNN
from tests.test_routing_sim import WIRE, RoutingSimBase


class NPlusWithoutL3rtt(RoutingSimBase):
    typ_ab = TNN

    def setUp(self):
        super().setUp()
        disabled = logging.root.manager.disable
        logging.disable(logging.NOTSET)
        self.addCleanup(logging.disable, disabled)
        log_helpers._THROTTLE.reset()       # throttled lines of earlier tests must not hide ours
        self.peer = self.a.db.find_peer('BBB')
        self.conn = self.peer.conn
        self.conn.vs = self.conn.vr = 0
        self.resets = []
        self.a.links.reset = lambda peer, why='': self.resets.append((self.a._sim_t // 100, peer.call))
        # the link is up, the neighbour's type not known yet (no LEVEL3_V2.1 L3RTT, as after every link up)
        self.peer.soll_typ, self.peer.rtt_echoes = TNN, 0
        self.peer._apply_type(NETROM)

    def classic_nodes(self):
        """ a classic NODES UI broadcast of the neighbour (LinBPQ: header, its own alias, no entries) """
        self.a.l3.rx_ui_broadcast(self.peer, codec.encode_nodes_broadcast('LBQ5', []))

    def measure_unanswered(self, seconds):
        """ a measurement starts now; its echo, as every later one, never comes; only A's L3RTT service runs """
        if not self.peer.rttstart:
            self.a.l3.send_l3srtt_frame(self.peer)
            WIRE.clear()
        for _ in range(seconds):
            self.a._sim_t += 100
            self.a.l3.l3rtt_service()
            WIRE.clear()

    def test_classic_nodes_speaker_becomes_n_minus_without_a_reset(self):
        self.classic_nodes()
        with self.assertLogs('', level='WARNING') as logs:
            self.measure_unanswered(L3_RTT_TIMEOUT + 5)
        self.assertEqual(self.resets, [])
        self.assertEqual((self.peer.typ, self.peer.soll_typ), (THENET, TNN), 'N- for this run, the config N+')
        self.assertEqual(self.a.counters.get('l3rtt_no_partner_nminus', 0), 1)
        self.assertTrue([r for r in logs.output if 'configured N+' in r and 'BBB' in r], logs.output)

    def test_the_capture_course_no_reset_in_30_minutes(self):
        """ NODES UI before the link (05:29:33), link up, then every 5 min one; before: a reset each 180 s """
        self.classic_nodes()
        for minute in range(30):
            if minute % 5 == 0:
                self.classic_nodes()
            self.measure_unanswered(60)
        self.assertEqual(self.resets, [])
        self.assertEqual(self.peer.typ, THENET)

    def test_then_it_gets_nodes_ui(self):
        self.classic_nodes()
        self.measure_unanswered(L3_RTT_TIMEOUT + 5)
        sent = []
        with mock.patch.object(self.a, 'send_nodes_ui', side_effect=lambda peer, *_a, **_k: sent.append(peer.call)):
            for _ in range(int(self.a.params['broadcast']) + 1):
                self.a.l3.broadcast_bake()
        self.assertIn('BBB', sent)

    def test_n_minus_stays_over_a_link_reset(self):
        self.classic_nodes()
        self.measure_unanswered(L3_RTT_TIMEOUT + 5)
        self.a._netrom_status_tail(self.peer)
        self.assertEqual(self.peer.typ, THENET)

    def test_a_tnn_neighbour_that_echoed_is_reset_as_before(self):
        self.classic_nodes()                    # TNN's mini beacon is a NODES UI too
        self.peer.rtt_echoes = 1                # it answered on this link: an L3RTT partner whose L3 went
        self.measure_unanswered(L3_RTT_TIMEOUT + 5)
        self.assertEqual(len(self.resets), 1)
        self.assertEqual(self.peer.typ, NETROM)

    def test_without_nodes_ui_reset_as_before(self):
        self.measure_unanswered(L3_RTT_TIMEOUT + 5)
        self.assertEqual(len(self.resets), 1)
        self.assertEqual(self.peer.last_error, 'L3RTT timeout')

    def test_an_old_nodes_ui_does_not_count(self):
        self.classic_nodes()
        self.a._sim_t += (OBC_BRO * 60 + 10) * 100
        self.measure_unanswered(L3_RTT_TIMEOUT + 5)
        self.assertEqual(len(self.resets), 1)

    def test_an_echo_counts_on_the_link(self):
        """ our own frame back: rtt_echoes counts, so this neighbour is never taken for one without L3RTT """
        self.peer.rttstart = 0
        self.a.l3.send_l3srtt_frame(self.peer)
        frame = [d for _e, _c, _p, d in WIRE][-1]
        WIRE.clear()
        self.a._sim_t += 50
        self.a.l3.rx_l3rtt_frame(self.peer, self.a.l3.myid, 2, frame)
        self.assertEqual(self.peer.rtt_echoes, 1)

    def test_back_to_n_plus_once_it_measures(self):
        """ the neighbour gets L3RTT (an update, INP3 off): its first TNN measurement makes the link N+ again """
        self.classic_nodes()
        self.measure_unanswered(L3_RTT_TIMEOUT + 5)
        self.assertEqual(self.peer.typ, THENET)
        frame = codec.encode_l3rtt(origin='BBB', tic10=5, srtt=0, rtt=0, ident=7, alias='LBQ5',
                                   version='MD5TNN', inp=False)
        self.a.l3.rx_l3rtt_frame(self.peer, 'BBB', 2, frame)
        self.assertEqual(self.peer.typ, TNN)

    def test_configured_n_unchanged(self):
        """ a link configured N: its unknown type gets no L3RTT (L4NOBAKE) - nothing of this applies """
        self.peer.soll_typ = NETROM
        self.classic_nodes()
        self.assertEqual(self.peer.typ, THENET, 'THENETMOD as before: UI NODES of a N neighbour make it N-')
        self.assertEqual(self.a.counters.get('l3rtt_no_partner_nminus', 0), 0)


if __name__ == '__main__':
    unittest.main()
