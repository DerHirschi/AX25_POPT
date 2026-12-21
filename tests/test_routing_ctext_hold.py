"""U-6 (decision of the coordination): on ports with auto routing the C-Text after a connect to the node
call is held back until the first I-frame shows who calls (engine.ctext_hold, the hold itself is in the
AX.25 connection). Calls are free inventions (MD<n>xxx)."""
import unittest
from types import SimpleNamespace

from core.routing.config import normalize_auto_cfg, AUTO_LIMITS
from core.routing.engine import RoutingEngine
from core.routing.routing_db import Peer

NODE = 'MD1NOD'


def conn(caller='MD5NBR', port_id=1, own=NODE, incoming=True, l3_link=None):
    return SimpleNamespace(is_incoming_conn=incoming, l3_link=l3_link, my_call_str=own, to_call_str=caller,
                           port_id=port_id)


class TestCtextHold(unittest.TestCase):
    def setUp(self):
        eng = RoutingEngine(popt_handler=None)
        eng.enabled = True
        eng.node_call = NODE
        eng.auto.configure({'ports': {1: 2, 2: 4}})
        self.e = eng

    def test_default_three_seconds_on_auto_port(self):
        self.assertEqual(AUTO_LIMITS['ctext_hold'][0], 3)
        self.assertEqual(self.e.ctext_hold(conn()), 3.0)
        self.assertEqual(self.e.ctext_hold(conn(port_id=2)), 3.0)

    def test_send_at_once(self):
        cases = {
            'port without auto routing': conn(port_id=3),
            'not the node call': conn(own='MD1BOX'),
            'outgoing': conn(incoming=False),
            'already claimed': conn(l3_link=object()),
            'own call calls': conn(caller=NODE),
        }
        for name, c in cases.items():
            self.assertEqual(self.e.ctext_hold(c), 0.0, name)
        self.e.enabled = False
        self.assertEqual(self.e.ctext_hold(conn()), 0.0, 'routing off')

    def test_configured_link_is_claimed_at_once(self):
        peer = Peer(dict(call='MD5NBR', port_id=1, typ=2))
        self.e.db.set_peers([peer])
        self.e.refresh_claim_map()
        self.assertEqual(self.e.ctext_hold(conn()), 0.0)

    def test_zero_switches_off_and_limits(self):
        self.e.auto.configure({'ports': {1: 2}, 'ctext_hold': 0})
        self.assertEqual(self.e.ctext_hold(conn()), 0.0)
        self.assertEqual(normalize_auto_cfg({'ctext_hold': 999})['ctext_hold'], 30)
        self.assertEqual(normalize_auto_cfg({'ctext_hold': -5})['ctext_hold'], 0)
        self.assertEqual(normalize_auto_cfg({})['ctext_hold'], 3)

    def test_never_raises(self):
        self.assertEqual(self.e.ctext_hold(SimpleNamespace(is_incoming_conn=True)), 0.0)


if __name__ == '__main__':
    unittest.main()
