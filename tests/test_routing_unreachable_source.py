"""
Plan-Protokoll (R42): an L3 frame for our L4 whose source node has no datagram route is dropped, like TNN
('unreachable source node'). Before, our L4 accepted the CONREQ, built a session and answered into the void.
Spec: doc/protokolle/netrom_popt_deviations.md (closed deviations).
"""
import logging
import unittest
from unittest import mock

from ax25.ax25_netrom.l4 import CONNECTED, DISCONNECTED
from cfg import log_helpers
from tests.test_routing_sim import FakeSession, RoutingSimBase, pump


class TestUnreachableSource(RoutingSimBase):
    def setUp(self):
        super().setUp()
        disabled = logging.root.manager.disable     # logging on, whatever an earlier test left behind
        logging.disable(logging.NOTSET)
        self.addCleanup(logging.disable, disabled)
        patcher = mock.patch.object(log_helpers, '_THROTTLE', log_helpers.Throttle())    # fresh throttle per test
        patcher.start()
        self.addCleanup(patcher.stop)

    def _no_route_back(self, call):
        """C knows node `call` but has no datagram route to it (e.g. neighbour quality still 0)."""
        real = self.c.db.iscall

        def iscall(node_call, *args, **kwargs):
            node, best, quality = real(node_call, *args, **kwargs)
            return (node, None, 0) if node_call == call else (node, best, quality)
        return mock.patch.object(self.c.db, 'iscall', iscall)

    def test_conreq_without_route_back_builds_no_session(self):
        self.advance(15)
        session = FakeSession()
        with self._no_route_back('AAA'), self.assertLogs('PoPT', 'INFO') as cm:
            cir = self.a.l4.connect(session, 'CCC', 'AAA-1')
            pump()
            self.advance(2)
        self.assertEqual(self.c.l4.active(), [])                      # no circuit, no session at C
        self.assertEqual(self.c.sessions, [])
        self.assertGreaterEqual(self.c.counters.get('l3_unreachable_source', 0), 1)
        self.assertTrue(any('unreachable source node' in line for line in cm.output))
        self.assertNotEqual(cir.state, CONNECTED)
        # the route back is there again: A repeats its CONREQ after T3 (as in TNN) and gets through
        self.advance(cir.traout + 2)
        self.assertEqual(cir.state, CONNECTED)
        self.assertEqual(len(self.c.l4.active()), 1)

    def test_info_of_a_circuit_without_route_back_is_dropped(self):
        self.advance(15)
        session = FakeSession()
        cir = self.a.l4.connect(session, 'CCC', 'AAA-1')
        pump()
        self.advance(2)
        remote = self.c.l4.active()[0]
        with self._no_route_back('AAA'):
            self.a.l4.queue_user_data(cir, b'lost\r')
            self.a.l4.fast_service()
            pump()
        self.assertEqual(bytes(self.c.sessions[0].rx), b'')
        self.assertNotEqual(remote.state, DISCONNECTED)
        self.advance(60)                                             # route back again: A repeats
        self.assertEqual(bytes(self.c.sessions[0].rx), b'lost\r')

    def test_log_is_throttled(self):
        self.advance(15)
        with self._no_route_back('AAA'), self.assertLogs('PoPT', 'INFO') as cm:
            for _ in range(5):
                self.a.l4.connect(FakeSession(), 'CCC', 'AAA-1')
                pump()
        lines = [line for line in cm.output if 'unreachable source node' in line]
        self.assertEqual(len(lines), 1)
        self.assertGreaterEqual(self.c.counters.get('l3_unreachable_source', 0), 5)


if __name__ == '__main__':
    unittest.main()
