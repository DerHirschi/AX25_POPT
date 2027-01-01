"""
KOORDINATION>CORE-340/341: the NET/ROM L4 window of a circuit, both ways of the setup
(doc/protokolle/foreign_protocols_netrom.md 2: the smaller value of both sides applies, 7 bits).
- CONREQ (we are the far end): the caller's window byte 4 / 20 / 200 -> our circuit and our CONACK carry
  min(window & 0x7F, t_window); 0 is no window: the CONREQ is not taken (no circuit, no CONACK).
- CONACK (we called): the far end's window byte 0 / 4 / 20 / 200 -> our circuit's window min(window & 0x7F,
  t_window), 0 taken as 1. Before the fix the byte was taken as it came: 20 and 200 open frames, 0 hung the
  circuit until the no-activity timeout (3600 s).
Two real PoPT nodes on the simulated net of the Testwache (tests/tw243_nr_sim.py), only the window byte is
rewritten on the wire. Calls MD<n>xxx.
"""
import unittest

from ax25.ax25_netrom import codec
from tests.tw243_nr_sim import NetSim

OWN_WINDOW = 10         # params t_window (DEFAULT_PARAMS)
WINDOW_AT = 20          # L3 header 15 + L4 header 5: first info byte of CONREQ and CONACK


def _window(op, value):
    def rewrite(payload, fr):
        if fr['op'] == op and not fr['choke'] and fr['info']:
            data = bytearray(payload)
            data[WINDOW_AT] = value
            return [bytes(data)]
        return [payload]
    return rewrite


class TestConreqWindow(NetSim):

    def _far(self, value):
        self.tap('MD1NDA', 'MD2NDB', _window(codec.OP_CONNECT_REQUEST, value))
        session, cir = self.connect(self.a, self.c)
        return session, cir

    def test_windows(self):
        for value, want in ((4, 4), (20, OWN_WINDOW), (200, OWN_WINDOW)):
            with self.subTest(window=value):
                self.setUp()
                try:
                    session, cir = self._far(value)
                    self.assertEqual(session.state, 'connected')
                    self.assertEqual(self.far_circuit(self.c).window, want)
                    self.assertEqual(cir.window, want)          # our CONACK carried it back
                finally:
                    self.tearDown()

    def test_window_zero_not_taken(self):
        session, _cir = self._far(0)
        self.assertNotEqual(session.state, 'connected')
        self.assertEqual(self.c.l4.active(), [])
        acks = [fr for _s, _d, fr in self.log if fr['op'] == codec.OP_CONNECT_ACK]
        self.assertEqual(acks, [])


class TestConackWindow(NetSim):

    def test_windows(self):
        for value, want in ((0, 1), (4, 4), (20, OWN_WINDOW), (200, OWN_WINDOW)):
            with self.subTest(window=value):
                self.setUp()
                try:
                    self.tap('MD2NDB', 'MD1NDA', _window(codec.OP_CONNECT_ACK, value))
                    session, cir = self.connect(self.a, self.c)
                    self.assertEqual(session.state, 'connected')
                    self.assertEqual(cir.window, want)
                finally:
                    self.tearDown()


if __name__ == '__main__':
    unittest.main()
