"""FlexNet route test ('6' frame): an answer through a NET/ROM-only target carries PoPT's own
gate marker '<poptgate>' (TNN writes '<tnngate>'); the reply is only text for the user."""
import unittest

from core.routing.constants import FLEX_MASK, NETROM
from tests.test_routing_sim import make_engine


class TestGateText(unittest.TestCase):
    def run_query(self, reachable_dg: bool) -> str:
        eng = make_engine('MD1NOD', 'NOD', [('TEST01', NETROM)])
        peer = eng.db.find_peer('TEST01')

        def iscall(call, mask):
            if mask == FLEX_MASK:
                return None, None, 0
            return (object(), peer, 100) if reachable_dg else (None, None, 0)
        eng.db.iscall = iscall
        replies = []
        eng.flex.route_reply = replies.append
        eng.flex.route_query('6!  123MD2SRC MD9DST')
        self.assertEqual(len(replies), 1)
        return replies[0]

    def test_poptgate_when_reachable_by_netrom(self):
        reply = self.run_query(True)
        self.assertEqual(reply, '7"  123MD2SRC <poptgate> MD9DST')
        self.assertNotIn('tnngate', reply)

    def test_unknown_target_unchanged(self):
        self.assertEqual(self.run_query(False), '7"  123MD2SRC ??? MD9DST')


if __name__ == '__main__':
    unittest.main()
