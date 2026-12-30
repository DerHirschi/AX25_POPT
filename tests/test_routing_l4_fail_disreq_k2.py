"""
K2 (interop R82 against Xnet): a circuit whose INFO stays unanswered after L4_RETRY tries ends with one DISREQ to
the partner (no wait for its DISACK). Before, it ended without a word and the partner kept its circuit ('con' via
us) until it sent something itself. Simulation A - B - C, the circuit A -> C; C takes no more INFO (as the partner
that stopped answering), its DISREQ handling stays. Spec: doc/protokolle/netrom_popt_deviations.md 3.23.
"""
import unittest

from ax25.ax25_netrom import codec
from ax25.ax25_netrom import l4 as L4
from core.routing.constants import INP
from tests import test_routing_sim as S


class TestFailDisreq(unittest.TestCase):
    def setUp(self):
        S.WIRE.clear()
        S.ENGINES.clear()
        self.a = S.make_engine('AAA', 'NODEA', [('BBB', INP)])
        self.b = S.make_engine('BBB', 'NODEB', [('AAA', INP), ('CCC', INP)])
        self.c = S.make_engine('CCC', 'NODEC', [('BBB', INP)])
        self.all = (self.a, self.b, self.c)
        for eng in self.all:
            S.ENGINES[eng.node_call] = eng
            eng._sim_t = 0
            eng.tic10 = (lambda e: (lambda: e._sim_t))(eng)
        S.link(self.a, self.b)
        S.link(self.b, self.c)
        S.pump()
        self.advance(30)

    def tearDown(self):
        S.WIRE.clear()
        S.ENGINES.clear()

    def advance(self, seconds):
        for sec in range(seconds):
            for eng in self.all:
                eng._sim_t += 100
            S.run_seconds(self.all, 1)
            for eng in self.all:
                eng.dispatch_sessions()
            if sec % 10 == 9:
                for eng in self.all:
                    for peer in eng.db.peers:
                        eng.l3.brosrv10(peer)
                S.pump()

    def scenario(self):
        session = S.FakeSession()
        cir = self.a.l4.connect(session, 'CCC', 'MD5USR')
        S.pump()
        self.advance(2)
        self.assertEqual(session.state, 'connected')
        remote = self.c.sessions[0]
        self.a.l4.queue_user_data(cir, b'one\r')
        self.advance(2)
        self.assertEqual(bytes(remote.rx), b'one\r')
        seen = []
        real = self.c.l4.rx_frame

        def deaf(peer, origin, dest, payload):
            op = payload[19] & codec.OP_MASK if len(payload) >= 20 else None
            seen.append(op)
            if op == codec.OP_INFO:
                return                          # the partner takes no more INFO
            real(peer, origin, dest, payload)
        self.c.l4.rx_frame = deaf
        self.a.l4.queue_user_data(cir, b'two\r')
        self.advance(600)
        return session, remote, seen

    def test_last_retry_sends_disreq_and_the_partner_ends(self):
        session, remote, seen = self.scenario()
        self.assertEqual(session.state, 'disc:failure')
        self.assertIn(codec.OP_DISCONNECT_REQUEST, seen)
        self.assertEqual(remote.state, 'disc:disc', 'the partner ends its circuit too')
        self.assertEqual(self.a.counters.get('l4_fail_disreq', 0), 1)
        self.assertEqual(bytes(remote.rx), b'one\r')

    def test_one_disreq_only(self):
        _session, _remote, seen = self.scenario()
        self.assertEqual(seen.count(codec.OP_DISCONNECT_REQUEST), 1, 'no repeat, no wait for DISACK')

    def test_disreq_failing_still_ends(self):
        def broken(self_l4, cir):
            raise OSError('no way')
        orig = L4.NetRomL4._sdisrq
        L4.NetRomL4._sdisrq = broken
        try:
            with self.assertLogs('', level='WARNING') as logs:
                session, _remote, _seen = self.scenario()
        finally:
            L4.NetRomL4._sdisrq = orig
        self.assertEqual(session.state, 'disc:failure')
        self.assertTrue([r for r in logs.output if 'after the last retry failed' in r], logs.output)


if __name__ == '__main__':
    unittest.main()
