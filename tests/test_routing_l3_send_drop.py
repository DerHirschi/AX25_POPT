"""NetRomL3._send_i() never drops an L3 frame silently (Fehlerjagd R42, DEV-Cleanup CLEANUP>NETROM-5):
- N- link on demand with a full wait queue: False, counted, WARNING (throttled), the link is still asked for;
- the L2 connection refuses the frame (send_l3_frame False): False, no TX counters, ERROR (throttled);
- congested() with an unreadable connection: free, DEBUG instead of a silent except."""
import unittest
from types import SimpleNamespace

from core.routing.constants import THENET, INP, DEMAND_QUEUE_MAX
from tests.log_assert import assert_no_logs
from tests.test_routing_sim import WIRE, ENGINES, make_engine, link


class TestDemandQueueFull(unittest.TestCase):
    def setUp(self):
        WIRE.clear()
        ENGINES.clear()
        self.a = make_engine('MD1AAA', 'NODEA', [('MD2BBB', THENET)])
        self.pa = self.a.db.find_peer('MD2BBB')

    def test_full_queue_returns_false_and_is_counted(self):
        self.assertTrue(self.pa.on_demand)
        for i in range(DEMAND_QUEUE_MAX):
            self.assertTrue(self.a.l3._send_i(self.pa, b'frame%d' % i))
        with self.assertLogs('PoPT', 'WARNING') as logs:
            self.assertFalse(self.a.l3._send_i(self.pa, b'one too many'))
        self.assertIn('MD2BBB link on demand not up yet, wait queue full', '\n'.join(logs.output))
        self.assertEqual(len(self.pa.demand_queue), DEMAND_QUEUE_MAX)
        self.assertNotIn(b'one too many', self.pa.demand_queue)
        self.assertEqual(self.a.counters.get('l3_demand_dropped'), 1)
        self.assertEqual(list(self.a.links._requests), [('connect', self.pa)])   # the link is still wanted


class TestRefusedByTheLink(unittest.TestCase):
    def setUp(self):
        WIRE.clear()
        ENGINES.clear()
        self.a = make_engine('MD1AAA', 'NODEA', [('MD2BBB', INP)])
        self.b = make_engine('MD2BBB', 'NODEB', [('MD1AAA', INP)])
        for eng in (self.a, self.b):
            ENGINES[eng.node_call] = eng
        self.ca, _cb = link(self.a, self.b)
        self.pa = self.a.db.find_peer('MD2BBB')
        WIRE.clear()

    def test_refused_frame_is_not_counted_as_sent(self):
        before = dict(self.pa.stats)
        enq = getattr(self.pa, 'l3_enq', 0)
        self.ca.send_l3_frame = lambda payload, pid=0xCF: False      # e.g. too large for the PID 0x08 segments
        with self.assertLogs('PoPT', 'ERROR') as logs:
            self.assertFalse(self.a.l3._send_i(self.pa, b'x' * 40))
        self.assertIn('MD2BBB L3 frame of 40 bytes refused by the link, dropped', '\n'.join(logs.output))
        self.assertEqual(self.pa.stats['tx_frames'], before['tx_frames'])
        self.assertEqual(self.pa.stats['tx_bytes'], before['tx_bytes'])
        self.assertEqual(getattr(self.pa, 'l3_enq', 0), enq)
        self.assertEqual(self.a.counters.get('l3_tx_refused'), 1)

    def test_queued_frame_is_counted(self):
        before = self.pa.stats['tx_frames']
        with assert_no_logs(self, 'PoPT', 'WARNING'):
            self.assertTrue(self.a.l3._send_i(self.pa, b'x' * 40))
        self.assertEqual(self.pa.stats['tx_frames'], before + 1)
        self.assertEqual(len(WIRE), 1)


class TestCongested(unittest.TestCase):
    def test_unreadable_connection_counts_as_free_and_is_logged(self):
        from ax25.ax25_netrom.netrom_l3 import NetRomL3
        conn = SimpleNamespace(l3_tx_queue_len='not a number', tx_buf_unACK={})
        peer = SimpleNamespace(conn=conn, call='MD2BBB')
        with self.assertLogs('PoPT', 'DEBUG') as logs:
            self.assertFalse(NetRomL3.congested(peer, 5))
        self.assertIn('MD2BBB queue length unreadable', '\n'.join(logs.output))


if __name__ == '__main__':
    unittest.main()
