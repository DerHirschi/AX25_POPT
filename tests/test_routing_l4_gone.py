"""
NR-F2 (DEV-Testwache 22.12.): DISREQ for a circuit we no longer know.

TNN (and PoPT before) answered INFO/INFOACK for an unknown circuit with a DISREQ to index/id b2/b3 of the
frame. In INFO/INFOACK these are the sequence numbers, so the DISREQ never reached the partner's circuit
(it stayed open until its own retries failed, or until no-activity) and could hit a foreign circuit.
Now PoPT keeps the partner address of an ended circuit for L4_GONE_KEEP and answers with it; without such
an entry it sends nothing. Spec: doc/protokolle/netrom_popt_deviations.md 3.9.
"""
import unittest
from unittest import mock

from ax25.ax25_netrom import codec, l4 as l4mod
from ax25.ax25_netrom.l4 import CONNECTED, DISCONNECTED
from core.routing.constants import L4_GONE_KEEP
from tests.test_routing_sim import RoutingSimBase, WIRE, pump


class TestGone(RoutingSimBase):
    def _circuit(self):
        self.advance(15)
        session = mock.Mock()
        cir = self.a.l4.connect(session, 'CCC', 'AAA-1')
        pump()
        self.advance(2)
        self.assertEqual(cir.state, CONNECTED)
        remote = self.c.l4.active()[0]
        self.assertEqual(remote.state, CONNECTED)
        return cir, remote

    def _end_locally(self, cir):
        """AAA forgets the circuit without telling CCC (e.g. 'failure' on a broken way)."""
        with self.a.db.lock:
            self.a.l4._end(cir, 'failure')
        self.assertEqual(cir.state, DISCONNECTED)

    def test_late_info_gets_a_disreq_that_reaches_the_partner(self):
        cir, remote = self._circuit()
        self._end_locally(cir)
        self.c.l4.queue_user_data(remote, b'still there?\r')
        self.advance(3)
        self.assertEqual(remote.state, DISCONNECTED)            # ended by AAA's DISREQ, not by retries
        self.assertEqual(remote.stats['retries'], 0)

    def test_no_entry_no_disreq(self):
        """INFO for a circuit we never had: nothing is sent (TNN sent a DISREQ to the sequence numbers)."""
        self.advance(15)
        peer = self.a.db.find_peer('BBB', 0)
        sent = []
        with mock.patch.object(self.a.l4, '_to_l3', side_effect=lambda *a, **k: sent.append(a)):
            frame = codec.l4_header(7, 0x42, 3, 5, codec.OP_INFO) + b'x'
            self.a.l4.rx_frame(peer, 'CCC', 'AAA', b'\x00' * 15 + frame)
        self.assertEqual(sent, [])

    def test_entry_expires(self):
        cir, remote = self._circuit()
        now = [1000.0]
        with mock.patch.object(l4mod.time, 'monotonic', lambda: now[0]):
            self._end_locally(cir)
            key = ('CCC', cir.index, cir.my_id)
            self.assertIn(key, self.a.l4._gone)
            self.assertEqual(self.a.l4._gone_partner(*key), (remote.index, remote.my_id))
            now[0] += L4_GONE_KEEP + 1
            self.assertIsNone(self.a.l4._gone_partner(*key))
            self.assertNotIn(key, self.a.l4._gone)

    def test_full_memory_drops_the_oldest(self):
        """Review DEV-Plan-Protokoll: with no expired entry left the oldest goes, not the newest."""
        cir, remote = self._circuit()
        full = 4 * len(self.a.l4.circuits)
        self.a.l4._gone = {('XXX', i, 0): (0, 0, 1e18) for i in range(full)}
        self._end_locally(cir)
        self.assertEqual(len(self.a.l4._gone), full)
        self.assertNotIn(('XXX', 0, 0), self.a.l4._gone)
        self.assertEqual(self.a.l4._gone_partner('CCC', cir.index, cir.my_id), (remote.index, remote.my_id))

    def test_circuit_in_setup_is_not_kept(self):
        self.advance(15)
        cir = self.a.l4.connect(mock.Mock(), 'CCC', 'AAA-1')
        WIRE.clear()                                            # the CONREQ never arrives
        with self.a.db.lock:
            self.a.l4._end(cir, 'aborted')
        self.assertEqual(self.a.l4._gone, {})


if __name__ == '__main__':
    unittest.main()
