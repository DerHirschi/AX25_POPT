"""
NR-F5 (R42, DEV-Testwache long run): an L4 frame in the L2 window of the link (numbered I frame, not yet
acknowledged by L2) holds its T1 while the link's L2 makes progress (V(A) or V(R) moved within L4_L2_PROGRESS s),
at most params l4_l2_wait for queue and window together, then T1 runs as in TNN. TNN ran T1 there: on a slow
link with REJ and repeats the circuit failed after L4_RETRY tries although L2 delivered.
Spec: doc/protokolle/netrom_popt_deviations.md 3.8.
"""
import logging
import unittest
from types import SimpleNamespace

from ax25.ax25_netrom.l2_queue import l2_progress, l2_seq_mark, l2_unacked
from ax25.ax25_netrom.l4 import CONNECTED
from core.routing.constants import L4_L2_PROGRESS, L4_L2_WAIT_MAX, L4_RETRY
from tests.test_routing_sim import FakeSession, RoutingSimBase, WIRE, pump


class _WindowLink:
    """The fake connection AAA->BBB with an L3 queue and a numbered L2 window (mod 8, at most 7 frames).
    to_window() numbers queued frames, ack() acknowledges the oldest ones (they reach BBB)."""

    def __init__(self, conn):
        self.conn = conn
        self.held = []
        conn.send_l3_frame = self._send
        conn.l3_tx_queue_len = 0
        conn.vs = conn.vr = 0
        conn.l3_state_id = 5
        conn.tx_buf_unACK = {}

    def _send(self, payload, pid=0xCF):
        self.held.append((pid, bytes(payload)))
        self.conn.l3_tx_queue_len = len(self.held)
        return True

    def to_window(self):
        conn = self.conn
        while self.held and len(conn.tx_buf_unACK) < 7:
            conn.tx_buf_unACK[conn.vs] = self.held.pop(0)
            conn.vs = (conn.vs + 1) % 8
        conn.l3_tx_queue_len = len(self.held)

    def ack(self, n=1):
        conn = self.conn
        for _ in range(n):
            if not conn.tx_buf_unACK:
                break
            ns = next(iter(conn.tx_buf_unACK))
            pid, payload = conn.tx_buf_unACK.pop(ns)
            WIRE.append((conn.other.owner, conn.other, pid, payload))
        pump()


class TestL4InTheL2Window(RoutingSimBase):
    def setUp(self):
        super().setUp()
        disabled = logging.root.manager.disable     # logging on, whatever an earlier test left behind
        logging.disable(logging.NOTSET)
        self.addCleanup(logging.disable, disabled)

    def _circuit(self, **params):
        self.advance(15)                                    # routes learnt
        for eng in (self.a, self.b, self.c):
            eng.params.update(dict(params, l4_l2_queue=0))
        session = FakeSession()
        cir = self.a.l4.connect(session, 'CCC', 'AAA-1')
        pump()
        self.advance(2)
        self.assertEqual(cir.state, CONNECTED)
        self.peer = self.a.db.find_peer('BBB', 0)
        return cir, _WindowLink(self.peer.conn)

    def _frame_in_window_behind(self, cir, link, ahead):
        """`ahead` other L3 frames go into the window first, then one L4 frame of the circuit."""
        for _ in range(ahead):
            self.a.l3._send_i(self.peer, b'\x00' * 20)
        self.a.l4.queue_user_data(cir, b'q' * 40)
        self.a.l4.fast_service()
        link.to_window()
        self.assertEqual(l2_unacked(self.peer), ahead + 1)
        self.assertEqual(self.peer.conn.l3_tx_queue_len, 0)

    def _run(self, link, seconds, ack_every=None):
        for sec in range(1, seconds + 1):
            if ack_every and sec % ack_every == 0:
                link.ack(1)                                 # L2 progress: the oldest frame is acknowledged
            link.to_window()
            self.advance(1)

    def _remote_rx(self):
        return bytes(self.c.sessions[0].rx) if self.c.sessions else b''

    def test_frame_in_the_window_rests_while_l2_makes_progress(self):
        """6 frames ahead, one acknowledged every 50 s: the L4 frame needs 350 s through the window (far
        beyond L4_RETRY x T1), no L4 repeat, no failure."""
        cir, link = self._circuit()
        self.assertGreater(350, L4_RETRY * self.a.l4._t1(cir, 0))
        self._frame_in_window_behind(cir, link, 6)
        self._run(link, 340, ack_every=50)
        self.assertEqual(cir.state, CONNECTED)
        self.assertEqual(cir.stats['retries'], 0)
        self._run(link, 30, ack_every=10)
        self.assertEqual(self._remote_rx(), b'q' * 40)
        self.assertEqual(cir.stats['retries'], 0)

    def test_without_l2_progress_t1_runs_as_in_tnn(self):
        """Nothing acknowledged: the frame rests L4_L2_PROGRESS s from entering the window, then T1 runs."""
        cir, link = self._circuit()
        self._frame_in_window_behind(cir, link, 3)
        t1 = self.a.l4._t1(cir, 0)
        self._run(link, L4_L2_PROGRESS - 2)
        self.assertEqual(cir.stats['retries'], 0)
        self._run(link, t1 + 5)
        self.assertEqual(cir.stats['retries'], 1)

    def test_t1_runs_once_l2_stands_still(self):
        """Progress for a while, then none: T1 runs again after L4_L2_PROGRESS s without progress."""
        cir, link = self._circuit()
        self._frame_in_window_behind(cir, link, 6)
        self._run(link, 60, ack_every=20)                   # 3 acknowledged, ours still in the window
        self.assertEqual(cir.stats['retries'], 0)
        t1 = self.a.l4._t1(cir, 0)
        self._run(link, L4_L2_PROGRESS - 2)
        self.assertEqual(cir.stats['retries'], 0)
        self._run(link, t1 + 5)
        self.assertEqual(cir.stats['retries'], 1)

    def test_queue_and_window_wait_limited_by_l4_l2_wait(self):
        cir, link = self._circuit(l4_l2_wait=200)
        self._frame_in_window_behind(cir, link, 6)
        limit = max(200, L4_RETRY * self.a.l4._t1(cir, 0))
        # progress all the time on the way back (V(R)), ours never acknowledged
        conn = link.conn

        def tick(sec):
            conn.vr = (conn.vr + 1) % 8
        with self.assertLogs(level='WARNING') as cm:
            for sec in range(1, limit + 4):
                tick(sec)
                self.advance(1)
        self.assertTrue(any('waited' in line for line in cm.output))
        self.advance(self.a.l4._t1(cir, 0) + 2)
        self.assertGreater(cir.stats['retries'], 0)

    def test_frame_acknowledged_by_l2_runs_t1_normally(self):
        """Once out of the window the mark is gone: the end-to-end part runs on T1 as before."""
        cir, link = self._circuit()
        self._frame_in_window_behind(cir, link, 0)
        seq = cir.txq[0][2] & 0xFF
        link.conn.tx_buf_unACK.clear()                      # acknowledged by L2 ... and lost behind BBB
        self.assertFalse(self.a.l4._waits_on_l2(cir, seq))
        self.assertNotIn(seq, cir.l2_mark)

    def test_default_limit_unchanged(self):
        self.assertEqual(L4_L2_WAIT_MAX, 600)
        self.assertEqual(L4_L2_PROGRESS, 120)


class TestL2SeqMarkIdentity(unittest.TestCase):
    """Review DEV-Plan-Protokoll: the link is the connection object itself, not its id()."""

    def test_mark_holds_the_link(self):
        conn = SimpleNamespace(vs=3, vr=2, l3_state_id=5, tx_buf_unACK={1: b'x'})
        mark = l2_seq_mark(SimpleNamespace(conn=conn))
        self.assertIs(mark[0], conn)
        self.assertEqual(mark[1:], (2, 1))

    def test_other_link_with_same_numbers_is_no_progress(self):
        peer = SimpleNamespace(conn=SimpleNamespace(vs=3, vr=2, l3_state_id=5, tx_buf_unACK={}))
        self.assertEqual(l2_progress(peer, 100), 0)
        peer.conn = SimpleNamespace(vs=4, vr=2, l3_state_id=5, tx_buf_unACK={})
        self.assertEqual(l2_progress(peer, 200), 0)         # new link: new base
        peer.conn.vr = 3
        self.assertEqual(l2_progress(peer, 300), 300)


class TestL2Progress(unittest.TestCase):
    def _peer(self, **conn):
        base = dict(vs=0, vr=0, tx_buf_unACK={}, l3_state_id=5)
        base.update(conn)
        return SimpleNamespace(conn=SimpleNamespace(**base))

    def test_ack_and_receive_are_progress(self):
        peer = self._peer()
        self.assertEqual(l2_progress(peer, 100), 0)         # first sample: base only
        peer.conn.vs = 1                                    # sent and acknowledged (V(A) = V(S))
        self.assertEqual(l2_progress(peer, 200), 200)
        peer.conn.vr = 1                                    # one received in sequence
        self.assertEqual(l2_progress(peer, 300), 300)

    def test_sending_alone_is_no_progress(self):
        peer = self._peer()
        l2_progress(peer, 100)
        peer.conn.tx_buf_unACK = {0: object()}
        peer.conn.vs = 1
        self.assertEqual(l2_progress(peer, 200), 0)

    def test_gap_new_connection_setup_state_reset(self):
        peer = self._peer()
        l2_progress(peer, 100)
        peer.conn.vs = 1
        self.assertEqual(l2_progress(peer, 500), 0)         # more than 2 s since the last sample: new base
        peer.conn = SimpleNamespace(vs=3, vr=2, tx_buf_unACK={}, l3_state_id=5)
        self.assertEqual(l2_progress(peer, 600), 0)         # another connection: new base
        peer.conn.l3_state_id = 2
        peer.conn.vs = 4
        self.assertEqual(l2_progress(peer, 700), 0)         # link in setup: nothing counts
        self.assertIsNone(peer.l2_track)

    def test_never_raises(self):
        self.assertEqual(l2_progress(SimpleNamespace(conn=None), 1), 0)
        self.assertEqual(l2_progress(object(), 1), 0)
        self.assertIsNone(l2_seq_mark(SimpleNamespace(conn=SimpleNamespace())))
        self.assertEqual(l2_unacked(SimpleNamespace(conn=SimpleNamespace(tx_buf_unACK=None))), 0)
        self.assertEqual(l2_unacked(SimpleNamespace(conn=None)), 0)


if __name__ == '__main__':
    unittest.main()
