"""
TW-243 (DEV-Testwache, blind): circuit set-up that gets no answer, that is refused, or that comes twice.

NET/ROM L4:
- a CONREQ without CONACK is repeated a few times (spec: retries fixed at 3 as in TNN), then the set-up fails and
  the user is told ('failure'); the circuit slot is free again;
- a node that has no free circuit answers the CONREQ with a CONACK carrying the choke flag (refusal); the caller
  ends at once ('busy'), without its retries; circuits that exist are not touched;
- a repeated CONREQ (same circuit index/id of the caller) is the same set-up, not a second circuit.
Spec: foreign_protocols_netrom.md 2 (retries, T3 derived from the round trip time).

Chain MD1NDA - MD2NDB - MD3NDC, the far end MD3NDC.
"""
import unittest

from ax25.ax25_netrom import codec
from core.routing.constants import L4_MAX_CIRCUITS
from tests.tw243_nr_sim import NetSim
from tests.test_routing_sim import FakeSession, pump

GIVE_UP_MAX = 1500          # s, upper bound for the set-up to fail (3 tries of a T3 of some minutes)


class TestConreqUnanswered(NetSim):
    def _conreqs(self):
        return [fr for s, d, fr in self.log if s == 'MD1NDA' and fr['op'] == codec.OP_CONNECT_REQUEST]

    def test_set_up_fails_after_retries(self):
        self.tap('MD2NDB', 'MD3NDC', lambda p, fr: [] if fr['op'] == codec.OP_CONNECT_REQUEST else [p])
        session = FakeSession()
        cir = self.a.l4.connect(session, 'MD3NDC', 'MD5USR')
        self.assertIsNotNone(cir)
        hit = self.advance(GIVE_UP_MAX, each=lambda _s: session.state.startswith('disc:'))
        self.assertIsNotNone(hit, f'set-up still pending after {GIVE_UP_MAX} s')
        self.assertEqual(session.state, 'disc:failure')
        self.assertIn(len(self._conreqs()), (3, 4), 'first try plus retries (spec: 3)')
        self.assertEqual(self.a.l4.active(), [], 'slot free again')
        self.assertEqual(self.c.l4.active(), [])

    def test_retries_are_spaced(self):
        """repeats come on a timer, not in a burst"""
        times = []

        def tap(payload, fr):
            if fr['op'] == codec.OP_CONNECT_REQUEST:
                times.append(self.a._sim_t)
                return []
            return [payload]
        self.tap('MD2NDB', 'MD3NDC', tap)
        session = FakeSession()
        self.a.l4.connect(session, 'MD3NDC', 'MD5USR')
        self.advance(GIVE_UP_MAX, each=lambda _s: session.state.startswith('disc:'))
        gaps = [(b - a) / 100 for a, b in zip(times, times[1:])]
        self.assertTrue(gaps)
        self.assertGreaterEqual(min(gaps), 10, f'CONREQ repeats {gaps} s apart')

    def test_first_conreq_lost_second_connects(self):
        lost = []

        def tap(payload, fr):
            if fr['op'] == codec.OP_CONNECT_REQUEST and not lost:
                lost.append(payload)
                return []
            return [payload]
        self.tap('MD2NDB', 'MD3NDC', tap)
        session = FakeSession()
        self.a.l4.connect(session, 'MD3NDC', 'MD5USR')
        hit = self.advance(GIVE_UP_MAX, each=lambda _s: session.state != '')
        self.assertIsNotNone(hit)
        self.assertEqual(session.state, 'connected')
        self.assertEqual(len(self.c.l4.active()), 1)

    def test_lost_conack_no_second_circuit(self):
        """CONACK lost, the caller repeats its CONREQ: the far end answers again, still one circuit"""
        lost = []

        def tap(payload, fr):
            if fr['op'] == codec.OP_CONNECT_ACK and not lost:
                lost.append(payload)
                return []
            return [payload]
        self.tap('MD2NDB', 'MD1NDA', tap)
        session = FakeSession()
        cir = self.a.l4.connect(session, 'MD3NDC', 'MD5USR')
        hit = self.advance(GIVE_UP_MAX, each=lambda _s: session.state != '')
        self.assertIsNotNone(hit)
        self.assertEqual(session.state, 'connected')
        self.assertEqual(len(self.c.l4.active()), 1, 'repeated CONREQ made a second circuit')
        self.a.l4.queue_user_data(cir, b'hello\r')
        self.advance(5)
        self.assertEqual(bytes(self.c.sessions[-1].rx), b'hello\r')

    def test_doubled_conreq_one_circuit(self):
        self.tap('MD2NDB', 'MD3NDC', lambda p, fr: [p, p] if fr['op'] == codec.OP_CONNECT_REQUEST else [p])
        session, cir = self.connect(self.a, self.c)
        self.assertEqual(session.state, 'connected')
        self.assertEqual(len(self.c.l4.active()), 1)
        self.a.l4.queue_user_data(cir, b'one\r')
        self.advance(5)
        self.assertEqual(bytes(self.c.sessions[-1].rx), b'one\r')


class TestConreqFull(NetSim):
    """MD3NDC has L4_MAX_CIRCUITS circuits: half from MD1NDA, half from MD2NDB"""

    def setUp(self):
        super().setUp()
        self.open = []
        for n in range(L4_MAX_CIRCUITS):
            src = self.a if n % 2 else self.b
            session = FakeSession()
            cir = src.l4.connect(session, 'MD3NDC', 'MD5U%02d' % (n % 100))
            self.assertIsNotNone(cir)
            pump()
            self.open.append((src, session, cir))
        self.advance(3)
        self.assertTrue(all(s.state == 'connected' for _src, s, _c in self.open))
        self.assertEqual(len(self.c.l4.active()), L4_MAX_CIRCUITS)
        self.log.clear()

    def test_refused_at_once(self):
        session = FakeSession()
        cir = self.a.l4.connect(session, 'MD3NDC', 'MD5NEW')
        self.assertIsNotNone(cir, 'caller has free circuits')
        pump()
        self.advance(5)
        self.assertEqual(session.state, 'disc:busy')
        refusals = [fr for s, d, fr in self.log
                    if s == 'MD3NDC' and fr['op'] == codec.OP_CONNECT_ACK and fr['choke']]
        self.assertEqual(len(refusals), 1)
        conreqs = [fr for s, d, fr in self.log if s == 'MD1NDA' and fr['op'] == codec.OP_CONNECT_REQUEST]
        self.assertEqual(len(conreqs), 1, 'no retries after a refusal')
        self.assertEqual(len(self.c.l4.active()), L4_MAX_CIRCUITS, 'existing circuits untouched')
        self.assertTrue(all(s.state == 'connected' for _src, s, _c in self.open))

    def test_free_slot_after_one_ends(self):
        src, session, cir = self.open[0]
        src.l4.request_disconnect(cir)
        self.advance(5)
        self.assertEqual(session.state, 'disc:disc')
        new = FakeSession()
        self.a.l4.connect(new, 'MD3NDC', 'MD5NEW')
        pump()
        self.advance(5)
        self.assertEqual(new.state, 'connected')
        self.assertEqual(len(self.c.l4.active()), L4_MAX_CIRCUITS)


if __name__ == '__main__':
    unittest.main()
