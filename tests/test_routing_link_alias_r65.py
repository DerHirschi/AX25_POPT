"""
R65 routing find (live log): "L" showed links without their own alias as " :CALL" (I links, fixed ones without INFO
and AutoRoute ones). TNN shows the alias the neighbour reports for itself. PoPT learns it already (NODES header,
L3RTT, INP RIF -> node table); show_links now uses it when the link has no alias of its own. A configured alias
always wins; a hidden link still shows '#'. The routing log line of an INP RIF shows ALIAS:CALL/hN/tN.
Invented calls MD<n>xxx.
"""
import unittest

import cli  # noqa: F401  (import order: avoids circular imports)
from ax25.ax25_netrom import codec
from core.routing import cli_view, frame_text
from tests import test_routing_sim as rsim

NODE = 'MD1NOD'
INP_N, FIXED, OWN = 'MD2INP', 'MD3FIX', 'MD4OWN'


def link_line(eng, call):
    for line in cli_view.show_links(eng, sysop=False).split('\r'):
        if call in line:
            return line.rstrip()
    return ''


class TestLearnedAlias(unittest.TestCase):
    def setUp(self):
        self.eng = rsim.make_engine(NODE, 'NODEA', [(INP_N, rsim.INP), (FIXED, rsim.INP), (OWN, rsim.INP)])
        for peer in self.eng.db.peers:
            peer.alias = ''
            peer.info = ''
        self.eng.db.find_peer(OWN, 0).alias = 'MINE'

    def rif(self, peer_call, alias):
        peer = self.eng.db.find_peer(peer_call, 0)
        peer._apply_type(rsim.INP)
        payload = codec.encode_RIF([dict(call=peer_call, hop_count=0, transport_time=1, alias=alias)])
        self.eng.l3.rx_inp_broadcast(peer, payload)

    def test_alias_from_the_inp_rif_shown(self):
        self.assertIn(' :' + INP_N, link_line(self.eng, INP_N))           # before: nothing learned yet
        self.rif(INP_N, 'INPA')
        self.assertEqual(self.eng.db.nodes[INP_N].alias, 'INPA')          # (a): learned into the node table
        self.assertIn('INPA:' + INP_N, link_line(self.eng, INP_N))

    def test_configured_alias_wins(self):
        self.rif(OWN, 'OTHER')
        self.assertIn('MINE:' + OWN, link_line(self.eng, OWN))
        self.assertNotIn('OTHER', link_line(self.eng, OWN))

    def test_nothing_learned_stays_empty(self):
        self.assertIn(' :' + FIXED, link_line(self.eng, FIXED))

    def test_hidden_link_keeps_the_hash(self):
        peer = self.eng.db.find_peer(INP_N, 0)
        peer.hidden = True
        self.rif(INP_N, 'INPA')
        self.assertIn('#INPA:' + INP_N, link_line(self.eng, INP_N))

    def test_alias_from_a_nodes_header(self):
        peer = self.eng.db.find_peer(FIXED, 0)
        peer._apply_type(rsim.NETROM)
        self.eng.l3.rx_ui_broadcast(peer, codec.encode_nodes_broadcast('FIXA', []))
        self.assertIn('FIXA:' + FIXED, link_line(self.eng, FIXED))

    def test_learned_alias_found_by_name(self):
        """ N/C by alias use the node table, where the alias already was """
        self.rif(INP_N, 'INPA')
        self.assertEqual(self.eng.db.find_alias('inpa').call, INP_N)


class TestRifLogLine(unittest.TestCase):
    def test_alias_in_the_log_line(self):
        frame = codec.encode_RIF([dict(call='MD5AAA', hop_count=2, transport_time=30, alias='AAA'),
                                  dict(call='MD6BBB', hop_count=1, transport_time=10)])
        text = frame_text.describe('rx', frame)
        self.assertIn('AAA:MD5AAA/h2/t30', text)
        self.assertIn(' MD6BBB/h1/t10', text)

    def test_control_characters_never_reach_the_line(self):
        frame = codec.encode_RIF([dict(call='MD5AAA', hop_count=2, transport_time=30, alias='A\x1bB')])
        self.assertNotIn('\x1b', frame_text.describe('rx', frame))


if __name__ == '__main__':
    unittest.main()
