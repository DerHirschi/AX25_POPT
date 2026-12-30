"""
NR-F1 (DEV-Testwache 22.12.): NET/ROM L4 over a slow link (1200 Bd).

The L4 handed its whole window to the link at once and its T1 ran from that moment; the link needed longer
than T1 to send the window, so the L4 repeated frames that still waited in the L2 queue, the repeats queued
up behind the originals, and after L4_RETRY the circuit failed - even on a clean channel.

Now:
  (a) back pressure: no new frame goes to a link whose L2 queue holds params['l4_l2_queue'] frames or more;
  (b) the T1 of a frame still waiting in the L2 queue does not run (it is set anew from the current SRTT,
      so it starts in full when the frame leaves the queue);
  (c) params['l4_irtt']: start SRTT of a new circuit, default L4_IRTT (TNN) unchanged.
The L2 queue is read through the public query AX25Conn.l3_tx_queue_len only.

Here the link AAA->BBB of the routing simulation holds the L3 frames in a queue of its own (the slow link);
release() lets them go out. The end-to-end check on the radio channel model is tests/test_proto_funk_l4.py.
"""
import logging
import unittest
from types import SimpleNamespace

from ax25.ax25_netrom.l4 import NetRomL4 as L4, CONNECTED
from core.routing.constants import DEFAULT_PARAMS, L4_IRTT, L4_L2_WAIT_MAX, L4_RETRY, PARAM_LIMITS
from tests.test_routing_sim import FakeSession, RoutingSimBase, WIRE, pump


class _SlowLink:
    """Wraps the fake connection AAA->BBB: L3 frames wait until release()."""

    def __init__(self, conn):
        self.conn = conn
        self.held = []
        conn.send_l3_frame = self._send
        conn.l3_tx_queue_len = 0

    def _send(self, payload, pid=0xCF):
        self.held.append((pid, bytes(payload)))
        self.conn.l3_tx_queue_len = len(self.held)
        return True

    def release(self, n=None):
        n = len(self.held) if n is None else n
        out, self.held = self.held[:n], self.held[n:]
        self.conn.l3_tx_queue_len = len(self.held)
        for pid, payload in out:
            WIRE.append((self.conn.other.owner, self.conn.other, pid, payload))
        pump()
        return len(out)


class TestSlowLink(RoutingSimBase):
    def _circuit(self, **params):
        # the link drains nothing for minutes, our L3RTT frame waits too: the L3RTT reset at 180 s would end the
        # circuit before the L4 wait these tests measure (K8: the reset acts at once; before it was only queued
        # for the core task, which the simulation does not run). These tests are about the L4 side only.
        self.a.links.reset = lambda peer, why='': None
        self.advance(15)                                    # routes learnt
        for eng in (self.a, self.b, self.c):
            eng.params.update(params)
        session = FakeSession()
        cir = self.a.l4.connect(session, 'CCC', 'AAA-1')
        self.assertIsNotNone(cir)
        pump()
        self.advance(2)
        self.assertEqual(cir.state, CONNECTED)
        peer = self.a.db.find_peer('BBB', 0)
        return cir, _SlowLink(peer.conn)

    def _run(self, slow, seconds):
        """The link drains every second (other L3 frames, L3RTT and NODES, use it too)."""
        for _ in range(seconds):
            slow.release()
            self.advance(1)

    def _remote_rx(self):
        return bytes(self.c.sessions[0].rx) if self.c.sessions else b''

    def test_back_pressure(self):
        cir, slow = self._circuit(l4_l2_queue=3)
        data = bytes(range(256)) * 8                        # 2048 bytes: 9 L4 frames, window 10
        self.a.l4.queue_user_data(cir, data)
        self.a.l4.fast_service()
        self.assertEqual(len(slow.held), 3)                 # the link takes 3, the rest waits in the L4
        self.assertEqual(cir.unacked, 3)
        slow.release(2)
        self.a.l4.fast_service()
        self.assertEqual(len(slow.held), 3)                 # refilled up to the limit
        for _ in range(40):
            slow.release()
            self.advance(1)
        self.assertEqual(self._remote_rx(), data)
        self.assertEqual(cir.stats['retries'], 0)

    def test_back_pressure_off(self):
        cir, slow = self._circuit(l4_l2_queue=0)
        self.a.l4.queue_user_data(cir, bytes(2048))
        self.a.l4.fast_service()
        self.assertEqual(len(slow.held), 9)                 # TNN: the whole window at once

    def test_no_repeat_while_the_frame_waits_on_l2(self):
        """Frames held 5 minutes (far beyond T1 x L4_RETRY): no L4 repeat, no failure."""
        cir, slow = self._circuit(l4_l2_queue=0)
        data = b'x' * 600
        self.a.l4.queue_user_data(cir, data)
        self.a.l4.fast_service()
        self.assertGreater(len(slow.held), 1)
        self.advance(300)
        self.assertEqual(cir.state, CONNECTED)
        self.assertEqual(cir.stats['retries'], 0)
        slow.release()
        self.advance(5)
        self.assertEqual(self._remote_rx(), data)
        self.assertEqual(cir.stats['retries'], 0)

    def test_t1_starts_in_full_when_the_frame_leaves_the_queue(self):
        """The waiting frame's T1 follows the current SRTT, it runs only from the release on."""
        cir, slow = self._circuit(l4_l2_queue=0)
        self.a.l4.queue_user_data(cir, b'y' * 100)
        self.a.l4.fast_service()
        self.advance(100)
        item = cir.txq[0]
        cir.srtt = 3000                                     # SRTT grew meanwhile (measured on other frames)
        self.advance(1)
        self.assertEqual(item[3], self.a.l4._t1(cir, 0))    # 93 s: from the current SRTT, not yet running
        slow.held.clear()                                   # the frame leaves the queue ... and is lost
        slow.conn.l3_tx_queue_len = 0
        self._run(slow, self.a.l4._t1(cir, 0) - 2)
        self.assertEqual(cir.stats['retries'], 0)           # the full T1 runs after the release
        self._run(slow, 3)
        self.assertEqual(cir.stats['retries'], 1)

    def test_lost_on_the_link_is_still_repeated(self):
        """A frame that left the queue and was lost: the L4 repeats it as before."""
        cir, slow = self._circuit(l4_l2_queue=0)
        self.a.l4.queue_user_data(cir, b'z' * 50)
        self.a.l4.fast_service()
        slow.held.clear()                                   # gone without reaching BBB
        slow.conn.l3_tx_queue_len = 0
        t1 = self.a.l4._t1(cir, 0)
        self._run(slow, t1 - 2)
        self.assertEqual(cir.stats['retries'], 0)
        self._run(slow, 3)                                  # other L3 frames (L3RTT) do not hold it up
        self.assertEqual(cir.stats['retries'], 1)
        self._run(slow, 3)
        self.assertEqual(self._remote_rx(), b'z' * 50)

    def test_start_srtt(self):
        cir, _slow = self._circuit(l4_irtt=2500)
        self.assertEqual(cir.srtt, 2500)

    def test_start_srtt_default(self):
        cir, _slow = self._circuit()
        self.assertEqual(cir.srtt, L4_IRTT)


    def test_other_traffic_behind_the_frame(self):
        """FIFO: once as many L3 frames followed it as the queue holds, the frame has left the queue."""
        cir, slow = self._circuit(l4_l2_queue=0)
        self.a.l4.queue_user_data(cir, b'w' * 40)
        self.a.l4.fast_service()
        seq = cir.txq[0][2] & 0xFF
        peer = self.a.db.find_peer('BBB', 0)
        self.assertTrue(self.a.l4._waits_on_l2(cir, seq))
        slow.held.pop(0)                                    # the frame left, one other frame follows it
        self.a.l3._send_i(peer, b'\x00' * 20)
        slow.conn.l3_tx_queue_len = len(slow.held)
        self.assertEqual(len(slow.held), 1)
        self.assertFalse(self.a.l4._waits_on_l2(cir, seq))
        self.assertNotIn(seq, cir.l2_mark)                  # gone for good


    def test_link_that_does_not_drain_fails_the_circuit(self):
        """Review DEV-Plan-Protokoll: the link stays up but never drains (RNR, DAMA without poll). The frame
        waits at most params l4_l2_wait, then T1 runs as in TNN: the circuit fails, not after the 3600 s timeout."""
        cir, slow = self._circuit(l4_l2_queue=0)
        session = cir.session
        disabled = logging.root.manager.disable     # logging on, whatever an earlier test left behind
        logging.disable(logging.NOTSET)
        self.addCleanup(logging.disable, disabled)
        self.a.l4.queue_user_data(cir, b'v' * 30)
        self.a.l4.fast_service()
        self.assertEqual(len(slow.held), 1)
        limit = max(L4_L2_WAIT_MAX, L4_RETRY * self.a.l4._t1(cir, 0))
        self.advance(limit - 5)
        self.assertEqual(cir.stats['retries'], 0)
        with self.assertLogs(level='WARNING') as cm:
            self.advance(7)
        self.assertTrue(any('waited' in line for line in cm.output))
        self.advance(L4_RETRY * 2 * self.a.l4._t1(cir, 2) + 10)
        self.a.dispatch_sessions()
        self.assertEqual(session.state, 'disc:failure')     # long before the 3600 s no-activity timeout
        self.assertLess(limit + L4_RETRY * 2 * self.a.l4._t1(cir, 2), 1200)

    def test_wait_limit_is_a_parameter(self):
        cir, slow = self._circuit(l4_l2_queue=0, l4_l2_wait=200)
        disabled = logging.root.manager.disable     # logging on, whatever an earlier test left behind
        logging.disable(logging.NOTSET)
        self.addCleanup(logging.disable, disabled)
        self.a.l4.queue_user_data(cir, b'w' * 30)
        self.a.l4.fast_service()
        limit = max(200, L4_RETRY * self.a.l4._t1(cir, 0))
        self.advance(limit - 3)
        self.assertEqual(cir.stats['retries'], 0)
        with self.assertLogs(level='WARNING'):
            self.advance(5)
        self.advance(self.a.l4._t1(cir, 0) + 2)
        self.assertGreater(cir.stats['retries'], 0)

    def test_circuits_on_one_link_take_turns(self):
        """Review DEV-Plan-Protokoll: a circuit with a lot of data does not keep a dialogue circuit out."""
        big, slow = self._circuit(l4_l2_queue=2)
        session = FakeSession()
        small = self.a.l4.connect(session, 'CCC', 'AAA-2')
        self._run(slow, 3)
        self.assertEqual(small.state, CONNECTED)
        self.a.l4.queue_user_data(big, bytes(10000))
        self.a.l4.queue_user_data(small, b'hello\r')
        self.a.l4.fast_service()
        for _round in range(2):                             # one place frees up per round
            if small.vs:
                break
            slow.release(1)
            self.a.l4.fast_service()
        self.assertEqual(small.vs, 1)                       # the line went out after at most 2 big frames


class TestParams(unittest.TestCase):
    def test_defaults_and_limits(self):
        self.assertEqual(DEFAULT_PARAMS['l4_irtt'], L4_IRTT)          # factory value as TNN
        self.assertEqual(PARAM_LIMITS['l4_irtt'], (100, 10000))
        self.assertEqual(DEFAULT_PARAMS['l4_l2_queue'], 4)
        self.assertEqual(PARAM_LIMITS['l4_l2_queue'], (0, 50))
        self.assertEqual(DEFAULT_PARAMS['l4_l2_wait'], L4_L2_WAIT_MAX)
        self.assertEqual(PARAM_LIMITS['l4_l2_wait'], (60, 3600))

    def test_l2_queue_query_never_raises(self):
        for conn in (None, SimpleNamespace(), SimpleNamespace(l3_tx_queue_len=None),
                     SimpleNamespace(l3_tx_queue_len='x'), SimpleNamespace(l3_tx_queue_len=-3)):
            self.assertEqual(L4.l2_queue(SimpleNamespace(conn=conn)), 0)
        self.assertEqual(L4.l2_queue(SimpleNamespace(conn=SimpleNamespace(l3_tx_queue_len=5))), 5)
        self.assertEqual(L4.l2_queue(SimpleNamespace()), 0)


if __name__ == '__main__':
    unittest.main()
