"""
NR-F4 (R42): past the L3RTT timeout (180 s) a link is only reset if its L2 made no progress (V(A) or V(R)
moved) within the last 180 s; hard limit L3_RTT_STALL_MAX. An echo older than 100 s that belongs to the open
measurement is taken (TNN drops it). TNN reset a slow but live link whose echo waited behind user data.
Spec: doc/protokolle/netrom_popt_deviations.md.
"""
import logging
import unittest

from core.routing.constants import L3_RTT_STALL_MAX, L3_RTT_TIMEOUT
from tests.log_assert import assert_no_logs
from tests.test_routing_sim import WIRE, RoutingSimBase, pump


class TestL3rttL2Alive(RoutingSimBase):
    def setUp(self):
        super().setUp()
        disabled = logging.root.manager.disable     # logging on, whatever an earlier test left behind
        logging.disable(logging.NOTSET)
        self.addCleanup(logging.disable, disabled)
        self.peer = self.a.db.find_peer('BBB')
        self.conn = self.peer.conn
        self.conn.vs = self.conn.vr = 0             # the fake link gets L2 sequence variables
        self.resets = []
        self.a.links.disconnect = lambda peer: self.resets.append((self.a._sim_t // 100, peer.call))
        self.start = None

    def _measure(self):
        """A starts a measurement whose echo does not come back (held in the queues)."""
        self.peer.rttstart = 0
        self.a.l3.send_l3srtt_frame(self.peer)
        self.start = self.a._sim_t // 100
        self.held = list(WIRE)
        WIRE.clear()

    def _tick(self, seconds, on_second=None):
        """Only A's L3RTT service runs; nothing goes over the wire."""
        for _ in range(seconds):
            self.a._sim_t += 100
            if on_second is not None:
                on_second(self.a._sim_t // 100 - self.start)
            self.a.l3.l3rtt_service()
            WIRE.clear()
            if self.resets:
                return

    def _ack_every(self, period, until=None):
        """Our I frames get acknowledged every `period` s (V(A) moves) up to second `until`."""
        conn = self.conn

        def step(sec):
            if sec % period == 0 and (until is None or sec <= until):
                conn.vs = (conn.vs + 1) % 8         # one frame sent and acknowledged: V(A) = V(S) moves
        return step

    def test_no_l2_progress_resets_at_180s_as_tnn(self):
        self._measure()
        with self.assertLogs('', level='INFO') as logs:
            logging.getLogger().info('mark')
            self._tick(L3_RTT_TIMEOUT + 5)
        self.assertEqual(self.resets, [(self.start + L3_RTT_TIMEOUT, 'BBB')])
        self.assertEqual(self.peer.last_error, 'L3RTT timeout')
        self.assertEqual(self.peer.stats['rtt_deferred'], 0)
        self.assertFalse([r for r in logs.output if 'deferred' in r])

    def test_live_l2_defers_the_reset(self):
        self._measure()
        with self.assertLogs('', level='INFO') as logs:
            self._tick(400, self._ack_every(30))
        self.assertEqual(self.resets, [])
        self.assertTrue(self.peer.rtt_deferred)
        self.assertEqual(self.peer.stats['rtt_deferred'], 1)
        deferred = [r for r in logs.output if 'link reset deferred' in r]
        self.assertEqual(len(deferred), 1, logs.output)         # once per measurement
        self.assertIn('BBB', deferred[0])

    def test_received_i_frames_count_as_progress(self):
        self._measure()
        conn = self.conn

        def step(sec):
            if sec % 40 == 0:
                conn.vr = (conn.vr + 1) % 8         # an I frame of the neighbour taken in sequence
        with assert_no_logs(self, 'ERROR'):
            self._tick(400, step)
        self.assertEqual(self.resets, [])

    def test_reset_180s_after_the_last_progress(self):
        self._measure()
        self._tick(1000, self._ack_every(30, until=300))
        self.assertEqual(self.resets, [(self.start + 300 + L3_RTT_TIMEOUT, 'BBB')])

    def test_hard_limit(self):
        self._measure()
        self._tick(L3_RTT_STALL_MAX + 10, self._ack_every(20))
        self.assertEqual(self.resets, [(self.start + L3_RTT_STALL_MAX, 'BBB')])

    def test_sending_alone_is_no_progress(self):
        """Frames go out but none is acknowledged (V(S) moves, V(A) stays); polls/RR without new N(R)."""
        self._measure()
        conn = self.conn
        conn.tx_buf_unACK = {0: object()}

        def step(sec):
            if sec % 20 == 0 and len(conn.tx_buf_unACK) < 7:
                conn.tx_buf_unACK[conn.vs] = object()
                conn.vs = (conn.vs + 1) % 8
            conn.rx_frame_count = getattr(conn, 'rx_frame_count', 0) + 1     # RR / polls of the neighbour
        self._tick(L3_RTT_TIMEOUT + 5, step)
        self.assertEqual(self.resets, [(self.start + L3_RTT_TIMEOUT, 'BBB')])

    def test_late_echo_is_taken(self):
        """The echo waited 300 s behind user data: it ends the measurement and sets the quality."""
        self._measure()
        self._tick(300, self._ack_every(30))
        self.assertEqual(self.resets, [])
        WIRE.extend(self.held)          # A's frame reaches B, B's echo comes back
        with self.assertLogs('', level='INFO') as logs:
            pump()
        self.assertEqual(self.peer.rttstart, 0)
        self.assertGreaterEqual(self.peer.last_rtt, 300 * 100)
        self.assertGreater(self.peer.quality, 0)
        self.assertEqual(self.peer.stats['rtt_late'], 1)
        self.assertTrue([r for r in logs.output if 'late L3RTT echo taken' in r])

    def test_echo_beyond_the_hard_limit_is_dropped(self):
        self._measure()
        rttstart = self.peer.rttstart
        self.a._sim_t = rttstart + L3_RTT_STALL_MAX * 100 + 100     # clock only, no service run
        WIRE.extend(self.held)
        pump()
        self.assertEqual(self.peer.rttstart, rttstart)                # measurement still open
        self.assertEqual(self.peer.stats['rtt_late'], 0)

    def test_link_without_sequence_variables_keeps_tnn_behaviour(self):
        del self.conn.vs, self.conn.vr        # foreign fake / link type without L2 sequence
        self._measure()
        self._tick(L3_RTT_TIMEOUT + 5)
        self.assertEqual(self.resets, [(self.start + L3_RTT_TIMEOUT, 'BBB')])


if __name__ == '__main__':
    unittest.main()
