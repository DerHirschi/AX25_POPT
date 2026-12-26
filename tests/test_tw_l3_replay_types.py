"""
Testwache (KOORDINATION>TESTWACHE-84, TestBBS B2): the replay neighbours get their type as the routing DB sets it
(Peer._apply_type: typ, secured, options) - before, tests/l3_replay.py set peer.typ alone, a type I neighbour
stayed secured=False with route timeouts, so tests with I checked INP wrongly.
"""
import cli  # noqa: F401
import unittest

from core.routing.routing_db import Peer
from tests.l3_replay import TYPES, Replay


class TestReplayPeerTypes(unittest.TestCase):
    def test_every_type_as_the_db_sets_it(self):
        for code, typ in sorted(TYPES.items()):
            with self.subTest(code=code):
                peer = Replay(peers=(('MD2NBR', code),)).peer('MD2NBR')
                ref = Peer(dict(call='MD2NBR', port_id=0, typ=typ))
                ref._apply_type(typ)
                self.assertEqual((peer.typ, peer.secured, peer.options), (ref.typ, ref.secured, ref.options))

    def test_inp_neighbour_secured(self):
        from core.routing.routing_db import is_secured
        peer = Replay(peers=(('MD2NBR', 'I'),)).peer('MD2NBR')
        self.assertEqual(peer.secured, is_secured(TYPES['I']))


if __name__ == '__main__':
    unittest.main()
