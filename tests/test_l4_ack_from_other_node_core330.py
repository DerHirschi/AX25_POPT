"""
KOORDINATION>CORE-330..334 (live 2.127.101, routing.log): a Telnet user's 'C <node>' over L4 (5 hops, a TNN node as
the first neighbour). The log showed 'cir 05/7b <user><>MD9ZZZ: Disc -> Setup', then '<user><>MD9NBR: Setup ->
Conn' (the CONNECT ACK came from the neighbour, not from the destination), then nothing for 25 min: no timeout, no
end, also not on input (Enter, H, Q, BYE).

L4 bench (tests/test_routing_sim, three engines AAA - BBB - CCC), against the head:
  1. the CONNECT ACK of a node on the way (BBB answers for CCC, as a node ending the circuit at itself does) is
     taken: the circuit is connected with BBB as its partner, the session hears 'connected';
  2. the partner does not answer any more after the connect (dead way, or a partner without the circuit):
     input is repeated L4_RETRY times, then the circuit ends with 'failure' and the session is told - the user
     gets his node prompt back ('Reconnected'/'Failure with');
  3. without any input the circuit ends by the no-activity timeout (param 'timeout', TNN ininat).
"""
import unittest

from ax25.ax25_netrom import codec
from ax25.ax25_netrom.l4 import CONNECTED, DISCONNECTED
from tests import test_routing_sim as S


class Base(S.RoutingSimBase):
    def connect(self, timeout=None):
        if timeout is not None:
            self.a.params['timeout'] = timeout          # TNN ininat, read when the circuit connects
        self.advance(15)                                # NODES: AAA knows CCC over BBB
        self.session = S.FakeSession()
        self.cir = self.a.l4.connect(self.session, 'CCC', 'MD3USR')
        self.assertIsNotNone(self.cir)

    def dead_way(self):
        """ from now on nothing reaches AAA any more and nothing from AAA goes on (the way is broken) """
        orig = S.FakeConn.send_l3_frame
        self.addCleanup(setattr, S.FakeConn, 'send_l3_frame', orig)
        S.FakeConn.send_l3_frame = lambda conn, payload, pid=0xCF: True

    def until_end(self, seconds):
        for _ in range(seconds):
            self.a.dispatch_sessions()                  # core thread (the bench pumps it only with frames)
            if self.session.state.startswith('disc'):
                break
            self.advance(1)
        return '%s (circuit state %s, tries %s)' % (self.session.state, self.cir.state,
                                                    [item[4] for item in self.cir.txq])


class TestAckFromANodeOnTheWay(Base):
    def ack_from_b(self):
        S.WIRE.clear()                                  # the CONNECT REQUEST never reaches CCC
        peer = self.a.db.find_peer('BBB', 0)
        head = codec.l4_header(self.cir.index, self.cir.my_id, 0x07, 0x55, codec.OP_CONNECT_ACK)
        payload = b'\x00' * 15 + head + bytes((4,))     # L3 header room, the L4 header, window 4
        self.a.l4.rx_frame(peer, 'BBB', 'AAA', payload)
        self.a.dispatch_sessions()

    def test_taken_with_the_node_as_partner(self):
        self.connect()
        self.ack_from_b()
        self.assertEqual(self.cir.state, CONNECTED)
        self.assertEqual(self.cir.l3node, 'BBB')
        self.assertEqual(self.session.state, 'connected')

    def test_input_then_no_answer_ends_it(self):
        """ BBB has no such circuit (it drops our INFO, as the live partner did): the user's input ends it """
        self.connect()
        self.ack_from_b()
        self.dead_way()
        self.a.l4.queue_user_data(self.cir, b'\r')
        self.assertTrue(self.until_end(900).startswith('disc:failure'), self.until_end(0))
        self.assertEqual(self.cir.state, DISCONNECTED)
        self.assertEqual(self.a.l4.active(), [])


class TestDeadWayAfterTheConnect(Base):
    def test_input_ends_it(self):
        self.connect()
        self.advance(2)
        self.assertEqual(self.session.state, 'connected')
        self.dead_way()
        for line in (b'\r', b'H\r', b'Q\r', b'BYE\r'):
            self.a.l4.queue_user_data(self.cir, line)
        self.assertTrue(self.until_end(900).startswith('disc:failure'), self.until_end(0))
        self.assertEqual(self.a.l4.active(), [])

    def test_no_input_no_activity_timeout(self):
        self.connect(timeout=60)                        # the lower bound of the param; default 3600 s
        self.advance(2)
        self.dead_way()
        # no-activity timeout, then DISREQ repeated L4_RETRY times T3 apart (TNN BSYTIM: long, as TNN)
        t3 = max(30, (self.cir.srtt // 100 + 1) * self.a.params['l4_bsytim'])
        self.assertTrue(self.until_end(60 + 3 * t3 + 30).startswith('disc'), self.until_end(0))
        self.assertEqual(self.a.l4.active(), [])


if __name__ == '__main__':
    unittest.main()
