"""
Node CLI, cosmetic items of CLI>NETROM-23 #7: 'N :*-4' compares the SSID, an alias used twice answers the same node
every time, 'R * <call>' shows that link only, the links head counts past 32. Calls MD<n>xxx, invented.
"""
import unittest

from core.routing import cli_view
from core.routing.constants import INP
from core.routing.routing_db import Peer
try:
    from test_routing_cli import tnn_like_engine                   # unittest discover -s tests
except ImportError:
    from tests.test_routing_cli import tnn_like_engine


class TestCliC7(unittest.TestCase):
    def setUp(self):
        self.eng = tnn_like_engine()
        db = self.eng.db
        t2 = db.find_peer('TEST02')
        for call, alias in (('MD4SSA-4', 'MD4SA'), ('MD4SSA', 'MD4S0'), ('MD9DUP', 'TWIN'), ('MD3DUP', 'TWIN')):
            node = db.add_route(t2, call, 30)
            node.alias = alias
            db.update_lt(t2, call, 1)

    def nodes(self, args):
        text, _ = cli_view.show_nodes(self.eng, args)
        return text

    def test_mask_with_ssid(self):
        text = self.nodes(':*-4')
        self.assertIn('MD4SSA-4', text)
        self.assertNotIn('MD4S0', text)

    def test_mask_without_ssid_still_base_call(self):
        text = self.nodes(':MD4SS*')
        self.assertIn('MD4SA', text)
        self.assertIn('MD4S0', text)

    def test_twin_alias_lowest_call_every_time(self):
        for _ in range(3):
            self.assertEqual(self.eng.db.find_alias('twin').call, 'MD3DUP')
        self.assertIsNone(self.eng.db.find_alias('NOSUCH'))

    def test_routes_star_with_call(self):
        text = cli_view.show_routes(self.eng, printver=True, only='TEST03')
        self.assertIn('TEST03', text)
        body = text.split('\r', 2)[2]
        self.assertNotIn('TEST02', body)
        self.assertIn('TEST02', cli_view.show_routes(self.eng, printver=True))

    def test_links_head_past_32(self):
        self.assertIn('(4/32)', cli_view.show_routes(self.eng))
        peers = list(self.eng.db.peers) + [Peer(dict(call=f'MD5L{i:02d}', alias='', port_id=0, typ=INP))
                                           for i in range(36)]
        self.eng.db.set_peers(peers)
        self.assertIn('(40/40)', cli_view.show_routes(self.eng))
        self.assertIn('(40/40)', cli_view.show_links(self.eng, sysop=False))


if __name__ == '__main__':
    unittest.main()
