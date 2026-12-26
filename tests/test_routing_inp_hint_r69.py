"""R69 B3 (TestBBS replay, decision KOORDINATION 26.12.): a neighbour that speaks INP ($N in L3RTT, RIF) on a link
of type N+ (or N-) keeps unsecured routes. INP reports only changes, so in a quiet net they expire after
ROUTE_TIMEOUT minutes. The type stays the sysop's choice (no automatic switch): one WARNING per neighbour and run,
flag inp_hint in the link row (snapshot, for the GUI link view) and 'inp?' in the status block of routing.log.
Not for type I (after a link reset 'N' until $N comes) and not for 'N' with L4NOBAKE ($N turns it into I).
Calls made up (MD<n>xxx)."""
import unittest
from unittest import mock

import cli  # noqa: F401  (import order: avoids circular imports)
from ax25.ax25_netrom import codec, netrom_l3
from core.routing.constants import INP, NETROM, THENET, TNN, L4NOBAKE
from tests import test_routing_sim as rsim

NODE = 'MD1NOD'
PEER = 'MD2NBA'


class TestInpHint(unittest.TestCase):
    def setUp(self):
        self.eng = rsim.make_engine(NODE, 'NODEA', [(PEER, TNN)])
        self.peer = self.eng.db.find_peer(PEER, 0)
        self.peer._apply_type(TNN)          # N+ detected (LEVEL3_V2.1)
        warn = mock.patch.object(netrom_l3.logger, 'warning')
        self.warn = warn.start()
        self.addCleanup(warn.stop)

    def rif(self):
        payload = codec.encode_RIF([dict(call='MD3DST', hop_count=1, transport_time=20, alias='DST3')])
        self.eng.l3.rx_inp_broadcast(self.peer, payload)

    def l3rtt(self, inp=True):
        frame = codec.encode_l3rtt(PEER, 100, 0, 0, 7, 'NBA', version='TNN', inp=inp)
        self.eng.l3.rx_l3rtt_frame(self.peer, PEER, 2, frame)

    def hints(self):
        return [c for c in self.warn.call_args_list if 'speaks INP' in str(c)]

    def test_rif_on_n_plus_warns_once(self):
        self.rif()
        self.rif()
        self.assertEqual(len(self.hints()), 1)
        self.assertIn('set link type I', str(self.hints()[0]))
        self.assertTrue(self.peer.inp_hint)
        self.assertEqual(self.peer.typ, TNN)                        # no switch
        self.assertFalse(self.peer.secured)

    def test_dollar_n_in_l3rtt_on_n_plus(self):
        self.l3rtt(inp=True)
        self.assertEqual(len(self.hints()), 1)
        self.assertEqual(self.peer.typ, TNN)

    def test_l3rtt_without_dollar_n_no_hint(self):
        self.l3rtt(inp=False)
        self.assertEqual(self.hints(), [])
        self.assertFalse(self.peer.inp_hint)

    def test_n_minus_warns(self):
        self.peer.soll_typ = THENET
        self.peer._apply_type(THENET)
        self.rif()
        self.assertEqual(len(self.hints()), 1)

    def test_type_i_never(self):
        """ type I: no hint, also after a link reset ('N' until $N comes) """
        self.peer.soll_typ = INP
        self.peer._apply_type(NETROM)
        self.rif()
        self.l3rtt()
        self.assertEqual(self.peer.typ, INP)                        # the detection as before
        self.assertEqual(self.hints(), [])

    @unittest.skipUnless(L4NOBAKE, 'L4NOBAKE off')
    def test_n_with_l4nobake_turns_into_i_without_hint(self):
        self.peer.soll_typ = NETROM
        self.peer._apply_type(NETROM)
        self.rif()
        self.l3rtt()
        self.assertEqual(self.peer.typ, INP)
        self.assertEqual(self.hints(), [])

    def test_link_views(self):
        self.rif()
        self.assertTrue(self.peer.snapshot()['inp_hint'])
        with self.eng.db.lock:
            line = [ln for ln in self.eng.status_block().split('\n') if PEER in ln]
        self.assertIn('inp?', line[0])                              # status block of routing.log

    def test_peer_without_the_field(self):
        """ stand-ins of other tests: no inp_hint yet, no soll_typ -> nothing raised """
        from types import SimpleNamespace
        netrom_l3.inp_hint(SimpleNamespace(typ=TNN, soll_typ=TNN, call=PEER, port_id=0), 'RIF')
        netrom_l3.inp_hint(SimpleNamespace(), 'RIF')
        self.assertEqual(len(self.hints()), 1)


if __name__ == '__main__':
    unittest.main()
