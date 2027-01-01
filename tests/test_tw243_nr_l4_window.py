"""
TW-243 / CORE-340 (DEV-Testwache, blind): the L4 window an outgoing circuit uses comes from the CONACK.

NET/ROM L4: the CONREQ proposes a window, the CONACK carries the window the far end accepts; the caller must not
send more unacknowledged INFO frames than the smaller of the two (doc/protokolle/foreign_protocols_netrom.md 2:
"window negotiation (the smaller value of both sides applies)"). A window of 0 is no valid window: the circuit
must not hang on it (either it works with a sane window or it ends at once).

The far end is a real PoPT node; only the window byte of its CONACK is rewritten on the wire. INFOACKs back to
the caller are dropped while counting, so every INFO the caller sends is an open one. Red here is expected until
the fix for CORE-340 lands (test comes with the fix, coordination TW-243).
"""
import unittest

from ax25.ax25_netrom import codec
from tests.tw243_nr_sim import NetSim, chunks

OWN_WINDOW = 10             # params t_window (DEFAULT_PARAMS), proposed in our CONREQ


class TestConackWindow(NetSim):
    def _open(self, acked_window):
        a, c = self.a, self.c

        def rewrite(payload, fr):
            if fr['op'] == codec.OP_CONNECT_ACK and not fr['choke'] and fr['info']:
                data = bytearray(payload)
                data[20] = acked_window
                return [bytes(data)]
            return [payload]
        self.tap('MD2NDB', 'MD1NDA', rewrite)
        session, cir = self.connect(a, c)
        self.tap('MD2NDB', 'MD1NDA', None)
        return session, cir

    def _open_infos(self, acked_window):
        """distinct sequence numbers of INFO frames the caller puts on the wire with no acknowledgement back"""
        session, cir = self._open(acked_window)
        self.assertEqual(session.state, 'connected')
        self.tap('MD2NDB', 'MD1NDA', lambda p, fr: [] if fr['op'] in (codec.OP_INFO_ACK, codec.OP_INFO) else [p])
        self.log.clear()
        self.a.l4.queue_user_data(cir, chunks(40))
        self.advance(5)                         # far below T1 (>= 30 s): no repeats yet
        return {fr['b2'] for fr in self.infos(src='MD1NDA')}

    def test_proposed_window_is_ours(self):
        conreqs = []
        self.tap('MD1NDA', 'MD2NDB', lambda p, fr: (conreqs.append(fr), [p])[1])
        self.connect(self.a, self.c)
        req = [fr for fr in conreqs if fr['op'] == codec.OP_CONNECT_REQUEST]
        self.assertTrue(req)
        self.assertEqual(req[0]['info'][0], OWN_WINDOW)

    def test_smaller_window_of_the_far_end_applies(self):
        self.assertEqual(len(self._open_infos(4)), 4)

    def test_equal_window(self):
        self.assertEqual(len(self._open_infos(OWN_WINDOW)), OWN_WINDOW)

    def test_larger_window_of_the_far_end_is_capped_at_ours(self):
        self.assertEqual(len(self._open_infos(20)), OWN_WINDOW)

    def test_window_above_127_is_capped_at_ours(self):
        self.assertEqual(len(self._open_infos(200)), OWN_WINDOW)

    def test_window_zero_does_not_hang(self):
        """0 is no window: data flows (with some window >= 1) or the circuit ends at once - no 3600 s hang."""
        session, cir = self._open(0)
        data = chunks(3)
        if session.state == 'connected':
            self.a.l4.queue_user_data(cir, data)
            self.advance(60)
        remote = self.c.sessions[-1] if self.c.sessions else None
        delivered = remote is not None and bytes(remote.rx) == data
        ended = session.state.startswith('disc:')
        self.assertTrue(delivered or ended,
                        f'circuit neither carried data nor ended within 60 s (state {session.state!r})')


if __name__ == '__main__':
    unittest.main()
