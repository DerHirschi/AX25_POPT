"""PRIO 112 addition (doc/protokolle/linkprobe_lmin.md 3.5): an L+ / L- link measures only after a frame of
the peer was heard (rx_gate '' / ui / any, rx_timeout_min)."""
import unittest
from types import SimpleNamespace

from core.routing.config import getNew_link_cfg, normalize_link, RX_TIMEOUT_DEFAULT
from core.routing.constants import LOCAL_M, LOCAL_P, MESSTIME, DEFAULT_PARAMS
from core.routing.engine import RoutingEngine
from core.routing.routing_db import Peer


def ui(call='MD2XYZ', via=(), ctl='UI'):
    return dict(from_call=call.split('-')[0], from_call_str=call, ctl_type=ctl, via_calls_str_c_bit=list(via))


class _Base(unittest.TestCase):
    typ = LOCAL_M
    gate = 'ui'
    digis = ()

    def setUp(self):
        eng = RoutingEngine(popt_handler=None)
        eng.enabled = True
        eng.node_call = 'MD1ABC'
        eng.params = dict(DEFAULT_PARAMS)
        self.t, self.clock = 1000, 5000.0
        eng.tic10 = lambda: self.t
        eng.lplus.now = lambda: self.clock
        eng.port_typ = lambda port_id: 'KISSSER'
        self.peer = Peer(dict(call='MD2XYZ-15', alias='XYZ', port_id=1, typ=self.typ, rx_gate=self.gate,
                              rx_timeout_min=10, digis=list(self.digis)))
        eng.db.set_peers([self.peer])
        eng.links.setup_static_routes()
        self.e = eng

    def measures(self):
        return [obj for act, obj in self.e.links._requests if act == 'measure']

    def tick(self, seconds=1, heard=None):
        for _ in range(int(seconds)):
            self.clock += 1
            self.t += 100
            if heard is not None:
                self.e.heard_peer((1,), heard)
            self.e.lplus.tick()
            if self.peer.rttstart:                      # answer every test connect at once (UA)
                self.e.lplus.event(self.peer, 'CONN', 'connecting')
                self.e.lplus.event(self.peer, 'CONN', 'up')


class TestGate(_Base):
    def test_no_frame_no_measurement(self):
        self.tick(3 * MESSTIME)
        self.assertEqual(self.measures(), [])
        self.assertTrue(self.peer.snapshot()['rx_waiting'])

    def test_frame_opens_the_next_measurement(self):
        self.tick(5)
        self.e.heard_peer((1,), ui())
        self.tick(1)
        self.assertEqual(len(self.measures()), 1)
        self.assertGreater(self.peer.quality, 0)
        self.assertFalse(self.peer.snapshot()['rx_waiting'])         # measured, the next is not due yet
        self.assertEqual(self.peer.snapshot()['heard_t'], self.peer.heard_t)

    def test_at_most_one_per_messtime(self):
        self.tick(3 * MESSTIME, heard=ui())
        self.assertIn(len(self.measures()), (3, 4))              # one at once, then one per MESSTIME

    def test_heard_before_due_waits_for_due(self):
        self.tick(1)
        self.e.heard_peer((1,), ui())
        self.tick(1)
        self.assertEqual(len(self.measures()), 1)
        self.tick(10)
        self.e.heard_peer((1,), ui())                  # heard early: waits for MESSTIME
        self.tick(MESSTIME - 20)
        self.assertEqual(len(self.measures()), 1)
        self.tick(20)
        self.assertEqual(len(self.measures()), 2)

    def test_base_call_with_any_ssid_counts(self):
        self.tick(1)
        for call in ('MD2XYZ', 'MD2XYZ-3', 'MD2XYZ-15'):
            with self.subTest(call=call):
                self.peer.heard_t = 0.0
                self.e.heard_peer((1,), ui(call))
                self.assertEqual(self.peer.heard_t, self.clock)

    def test_other_port_or_call_does_not_count(self):
        self.tick(1)
        self.e.heard_peer((2,), ui())
        self.e.heard_peer((1,), ui('MD2XYA'))
        self.e.heard_peer((1,), ui(via=[('MD3DIG', True)]))            # over a digi, the link has none
        self.assertEqual(self.peer.heard_t, 0.0)
        self.e.heard_peer((1,), ui(via=[('MD3DIG', False)]))           # heard directly, digi not yet used
        self.assertEqual(self.peer.heard_t, self.clock)

    def test_ui_only_or_any_frame(self):
        self.tick(1)
        self.e.heard_peer((1,), ui(ctl='I'))
        self.assertEqual(self.peer.heard_t, 0.0)
        self.peer.rx_gate = 'any'
        self.e.heard_peer((1,), ui(ctl='I'))
        self.assertEqual(self.peer.heard_t, self.clock)

    def test_nothing_heard_quality_zero_then_back(self):
        self.tick(1)
        self.e.heard_peer((1,), ui())
        self.tick(1)
        self.assertGreater(self.peer.quality, 0)
        self.tick(10 * 60 - 2)
        self.assertGreater(self.peer.quality, 0)                       # counter-check: not before the time-out
        self.tick(MESSTIME + 2)
        self.assertEqual(self.peer.quality, 0)
        self.assertEqual(self.peer.last_error, 'nothing heard')
        self.assertEqual(self.peer.link_state, 'down')
        self.e.heard_peer((1,), ui())
        self.tick(1)
        self.assertGreater(self.peer.quality, 0)
        self.assertEqual(self.peer.last_error, '')

    def test_switched_off_measures_as_before(self):
        self.peer.rx_gate = ''
        self.tick(1)
        self.assertEqual(len(self.measures()), 1)
        self.assertEqual(self.e.rx_gate_index, {})

    def test_disabled_link_not_in_the_index(self):
        self.peer.enabled = False
        self.tick(1)
        self.assertEqual(self.e.rx_gate_index, {})


    def test_frame_before_the_first_tick_is_not_lost_later(self):
        """ the index comes with the first tick (one second after the start); a frame after it counts """
        self.e.heard_peer((1,), ui())
        self.assertEqual(self.peer.heard_t, 0.0)
        self.tick(1)
        self.e.heard_peer((1,), ui())
        self.assertEqual(self.peer.heard_t, self.clock)


class TestGateDigis(_Base):
    digis = ('MD3DIG', 'MD4DIG')

    def test_exactly_the_link_digis_repeated(self):
        self.tick(1)
        for via in ([('MD4DIG', True)], [('MD3DIG', True), ('MD4DIG', True)],
                    [('MD4DIG', True), ('MD3DIG', False)], []):
            with self.subTest(via=via):
                self.e.heard_peer((1,), ui(via=via))
                self.assertEqual(self.peer.heard_t, 0.0)
        self.e.heard_peer((1,), ui(via=[('MD4DIG', True), ('MD3DIG-0', True)]))
        self.assertEqual(self.peer.heard_t, self.clock)


class TestGateLMinus(_Base):
    typ = LOCAL_P

    def test_l_minus_waits_too(self):
        self.tick(5)
        self.assertEqual(self.measures(), [])
        self.e.heard_peer((1,), ui())
        self.e.lplus.tick()
        self.assertEqual(len(self.measures()), 1)


class TestConfig(unittest.TestCase):
    def test_defaults(self):
        cfg = getNew_link_cfg()
        self.assertEqual((cfg['rx_gate'], cfg['rx_timeout_min']), ('', RX_TIMEOUT_DEFAULT))
        self.assertEqual(RX_TIMEOUT_DEFAULT, 60)

    def test_only_local_measured_types(self):
        for typ, gate in (('L+', 'ui'), ('L-', 'any'), ('L', ''), ('N', ''), ('N+', ''), ('I', ''), ('F', '')):
            with self.subTest(typ=typ):
                self.assertEqual(normalize_link(dict(call='MD2XYZ', typ=typ, rx_gate='ui' if gate != 'any'
                                                     else 'any'))['rx_gate'], gate)
        self.assertEqual(normalize_link(dict(call='MD2XYZ', typ='L+', rx_gate='x'))['rx_gate'], '')

    def test_timeout_range(self):
        for value, want in ((5, 10), (10, 10), (1440, 1440), (2000, 1440), ('x', 60), (None, 60)):
            with self.subTest(value=value):
                self.assertEqual(normalize_link(dict(call='MD2XYZ', typ='L+', rx_timeout_min=value))
                                 ['rx_timeout_min'], want)

    def test_reload_keeps_heard_and_restarts_wait_on_change(self):
        eng = RoutingEngine(popt_handler=None)
        link = dict(getNew_link_cfg(), call='MD2XYZ', typ='L+', port_id=1, rx_gate='ui')
        eng.db.set_peers(eng.links.build_peers(dict(links=[link])))
        peer = eng.db.peers[0]
        self.assertEqual((peer.rx_gate, peer.rx_timeout_min), ('ui', 60))
        peer.heard_t, peer.rx_since, peer.rx_lost = 100.0, 50.0, True
        eng.db.set_peers(eng.links.build_peers(dict(links=[link])))
        self.assertIs(eng.db.peers[0], peer)
        self.assertEqual((peer.heard_t, peer.rx_since, peer.rx_lost), (100.0, 50.0, True))   # unchanged
        eng.db.set_peers(eng.links.build_peers(dict(links=[dict(link, rx_gate='any', rx_timeout_min=30)])))
        self.assertEqual((peer.rx_gate, peer.rx_timeout_min, peer.rx_since, peer.rx_lost), ('any', 30, 0.0, False))
        self.assertEqual(peer.heard_t, 100.0)

    def test_link_put_strict(self):
        from core.routing import routing_ui_port as R
        for bad in (dict(rx_gate='UI'), dict(rx_gate=1), dict(rx_timeout_min=9), dict(rx_timeout_min=1441),
                    dict(rx_timeout_min=True), dict(rx_timeout_min='60')):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    R._link_put(None, dict(call='MD2XYZ', typ='L+', port_id=1, **bad), None)
        self.assertIn('rx_gate', R.LINK_KEYS)
        self.assertIn('rx_timeout_min', R.LINK_KEYS)


class TestPortHook(unittest.TestCase):
    def _port(self, engine, primary=-1):
        from ax25.ax25_ports.ax25Port import AX25Port
        handler = SimpleNamespace(get_routing_engine=lambda: engine)
        port = SimpleNamespace(port_id=1, portname='P1', _popt_handler=handler)
        return lambda conf: AX25Port._rx_gate_heard(port, conf, primary)

    def test_hook_passes_ports(self):
        seen = []
        engine = SimpleNamespace(rx_gate_index={('MD2XYZ', 1): ()}, heard_peer=lambda ids, conf: seen.append(ids))
        self._port(engine)(ui())
        self._port(engine, primary=3)(ui())
        self.assertEqual(seen, [(1,), (1, 3)])

    def test_no_index_no_call(self):
        engine = SimpleNamespace(rx_gate_index={}, heard_peer=lambda ids, conf: self.fail('called'))
        self._port(engine)(ui())
        self._port(None)(ui())

    def test_error_never_breaks_the_receive_path(self):
        def boom(ids, conf):
            raise RuntimeError('x')
        engine = SimpleNamespace(rx_gate_index={('MD2XYZ', 1): ()}, heard_peer=boom)
        with self.assertLogs('PoPT', level='ERROR'):
            self._port(engine)(ui())


if __name__ == '__main__':
    unittest.main()
