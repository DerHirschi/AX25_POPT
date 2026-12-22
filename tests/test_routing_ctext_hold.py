"""U-6 (decision of the coordination): on ports with auto routing the C-Text after a connect to the node
call is held back until the first I-frame shows who calls (engine.ctext_hold, the hold itself is in the
AX.25 connection). U-6a: the time is per port, by default from the port type and baud rate (IP 3 s,
radio up to 1200 Bd 15 s, faster 6 s). Calls are free inventions (MD<n>xxx)."""
import unittest
from types import SimpleNamespace
from unittest import mock

from cfg.popt_config import POPT_CFG
from core.routing.config import normalize_auto_cfg, ctext_hold_default, CTEXT_HOLD_MAX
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

    def _ports(self, cfgs):
        return mock.patch.object(POPT_CFG, 'get_port_CFG_fm_id', side_effect=lambda pid: dict(cfgs.get(pid, {})))

    def test_default_by_port_type_and_baud(self):
        cfgs = {1: dict(parm_PortTyp='AXIP'), 2: dict(parm_PortTyp='KISSSER', parm_baud=1200)}
        with self._ports(cfgs):
            self.assertEqual(self.e.ctext_hold(conn()), 3.0)
            self.assertEqual(self.e.ctext_hold(conn(port_id=2)), 15.0)

    def test_default_table(self):
        cases = [(dict(parm_PortTyp='AXIP'), 3), (dict(parm_PortTyp='axip', parm_baud=1200), 3),
                 (dict(parm_PortTyp='TNC-EMU-TCP-CL'), 3), (dict(parm_PortTyp='TNC-EMU-TCP-SRV'), 3),
                 (dict(parm_PortTyp='KISSSER', parm_baud=300), 15), (dict(parm_PortTyp='KISSSER', parm_baud=1200), 15),
                 (dict(parm_PortTyp='KISSSER', parm_baud=2400), 6), (dict(parm_PortTyp='KISSTCP', parm_baud=9600), 6),
                 (dict(parm_PortTyp='KISSTCP', parm_baud=1200), 15), (dict(parm_PortTyp='AX25KERNEL'), 15),
                 (dict(parm_PortTyp='KISSSER', parm_baud='x'), 15), ({}, 15), (None, 15)]
        for cfg, want in cases:
            self.assertEqual(ctext_hold_default(cfg), want, cfg)

    def test_own_value_per_port_wins(self):
        self.e.auto.configure({'ports': {1: 2, 2: 4}, 'ctext_hold': {2: 9}})
        with self._ports({1: dict(parm_PortTyp='AXIP'), 2: dict(parm_PortTyp='AXIP')}):
            self.assertEqual(self.e.ctext_hold(conn()), 3.0)
            self.assertEqual(self.e.ctext_hold(conn(port_id=2)), 9.0)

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
        self.e.auto.configure({'ports': {1: 2}, 'ctext_hold': {1: 0}})
        self.assertEqual(self.e.ctext_hold(conn()), 0.0)
        self.assertEqual(normalize_auto_cfg({'ctext_hold': {1: 999}})['ctext_hold'], {1: CTEXT_HOLD_MAX})
        self.assertEqual(normalize_auto_cfg({'ctext_hold': {1: -5, 'x': 3, '2': '4'}})['ctext_hold'], {2: 4})
        self.assertEqual(normalize_auto_cfg({})['ctext_hold'], {})
        # a single value (U-6, scripts, tests) counts for every auto routing port; 0 = off at once
        self.assertEqual(normalize_auto_cfg({'ports': {1: 2, 4: 4}, 'ctext_hold': 6})['ctext_hold'], {1: 6, 4: 6})
        self.assertEqual(normalize_auto_cfg({'ports': {1: 2}, 'ctext_hold': 0})['ctext_hold'], {1: 0})
        self.assertEqual(normalize_auto_cfg({'ports': {1: 2}, 'ctext_hold': 'x'})['ctext_hold'], {})
        self.e.auto.configure({'ports': {1: 2}, 'ctext_hold': 0})
        self.assertEqual(self.e.ctext_hold(conn()), 0.0)
        self.e.auto.configure({'ports': {1: 2}, 'ctext_hold': 6})
        self.assertEqual(self.e.ctext_hold(conn()), 6.0)

    def test_validation_and_admin(self):
        from core.routing.config_check import validate
        problems = validate(dict(auto=dict(ctext_hold={1: 99})))
        self.assertTrue(any('ctext_hold' in str(getattr(p, 'where', p)) for p in problems), problems)

    def test_never_raises(self):
        self.assertEqual(self.e.ctext_hold(SimpleNamespace(is_incoming_conn=True)), 0.0)


class TestCallerMeasuresAtOnce(unittest.TestCase):
    """U-6a (2): when we called the neighbour, our first L3 frame (L3RTT) goes out at the link up,
    not on the next second: the neighbour holds its C-Text until it sees one."""
    NBR = 'MD2NBR'

    def setUp(self):
        from tests.test_routing_sim import make_engine, WIRE, ENGINES
        WIRE.clear()
        ENGINES.clear()
        self.e = make_engine('MD1NOD', 'NODE', [])
        routing = dict(links=[dict(call=self.NBR, typ='I', port_id=0, enabled=True)])
        self.e.db.set_peers(self.e.links.build_peers(routing))
        self.e.refresh_claim_map()
        self.sent = []
        self.e.l3.send_l3srtt_frame = lambda peer: self.sent.append(peer.call)

    def up(self, incoming: bool):
        from tests.test_routing_sim import FakeConn
        conn = FakeConn(self.e, 'MD1NOD', self.NBR)
        conn.is_incoming_conn = incoming
        conn.my_call_str = 'MD1NOD'
        conn.l3_state_id = 5
        self.e._handle(('link_up', conn))
        return self.e.db.find_peer(self.NBR, 0)

    def test_outgoing_link_measures_at_link_up(self):
        peer = self.up(incoming=False)
        self.assertTrue(peer.is_up)
        self.assertEqual(self.sent, [self.NBR])

    def test_incoming_link_waits_for_the_second(self):
        peer = self.up(incoming=True)
        self.assertTrue(peer.is_up)
        self.assertEqual(self.sent, [])
        self.e.l3.l3rtt_service()
        self.assertEqual(self.sent, [self.NBR])

    def test_no_double_measure_on_the_next_second(self):
        self.up(incoming=False)
        self.e.l3.l3rtt_service()     # the fake sets no rttstart: the real send does, see below
        peer = self.e.db.find_peer(self.NBR, 0)
        peer.rttstart = 1
        self.sent.clear()
        self.e.l3.l3rtt_service()
        self.assertEqual(self.sent, [])


if __name__ == '__main__':
    unittest.main()
