"""
Testwache PRIO 112 addition, measuring only after reception (linkprobe_lmin.md 3.5, 10.1), blind. Harness as in
part 3 (RoutingEngine(popt_handler=None).lplus, tick/event, links._requests, heard_peer). Calls MD<n>xxx only.
"""
import importlib.util
import unittest

HAVE = importlib.util.find_spec('core.link_probe_proto') is not None


def frame(call='MD2XYZ', via=(), ctl='UI'):
    """ frame_conf of 10.1: from_call (base), ctl_type, via_calls_str_c_bit [(digi, H bit)] """
    return dict(from_call=call.split('-')[0], from_call_str=call, ctl_type=ctl, via_calls_str_c_bit=list(via))


@unittest.skipUnless(HAVE, 'PRIO 112 not built yet')
class _Gate(unittest.TestCase):
    typ = 'L+'
    gate = 'ui'
    digis = ()
    port = 1
    timeout_min = 10

    def setUp(self):
        from core.routing.constants import DEFAULT_PARAMS, CODE_TYPES, MESSTIME
        from core.routing.engine import RoutingEngine
        from core.routing.routing_db import Peer
        eng = RoutingEngine(popt_handler=None)
        eng.enabled, eng.node_call, eng.alias = True, 'MD1ABC', 'POPTNO'
        eng.params = dict(DEFAULT_PARAMS)
        self.messtime = MESSTIME
        self.t, self.clock = 1000, 5000.0
        eng.tic10 = lambda: self.t
        eng.lplus.now = lambda: self.clock
        eng.port_typ = lambda port_id: 'AXIP'
        self.peer = Peer(dict(call='MD2XYZ-15', alias='XYZ', port_id=self.port, typ=CODE_TYPES[self.typ],
                              rx_gate=self.gate, rx_timeout_min=self.timeout_min, digis=list(self.digis)))
        eng.db.set_peers([self.peer])
        eng.links.setup_static_routes()
        self.e = eng
        self.e.lplus.tick()                 # 3.5: the index (base call, port) -> links is built by the tick
        self.measures()

    def step(self, s=1):
        """ s seconds of the core: one tick a second """
        n = 0
        for _ in range(int(s)):
            self.clock += 1
            self.t += 100
            self.e.lplus.tick()
            n += self.measures()
        return n

    def measures(self):
        got = [o for a, o in self.e.links._requests if a == 'measure' and o is self.peer]
        rest = [(a, o) for a, o in self.e.links._requests if not (a == 'measure' and o is self.peer)]
        self.e.links._requests.clear()                          # a deque
        self.e.links._requests.extend(rest)
        if got:                                                 # the measurement: UA at once, done
            self.e.lplus.event(self.peer, 'CONN', 'connecting')
            self.t += 5
            self.e.lplus.event(self.peer, 'CONN', 'up')
            self.e.lplus.event(self.peer, 'CONN', 'down')
        return len(got)

    def hear(self, f=None, ports=None):
        self.e.heard_peer(ports or (self.port,), f or frame())


class RxGateUi(_Gate):
    def test_no_reception_no_measurement(self):
        self.assertEqual(self.step(3 * self.messtime), 0)
        self.assertTrue(getattr(self.peer, 'rx_waiting', True))

    def test_frame_starts_at_next_tick(self):
        self.step(5)
        self.hear()
        self.assertEqual(self.step(1), 1)

    def test_at_most_one_per_messtime(self):
        n = 0
        for _ in range(3 * self.messtime):
            self.hear()
            n += self.step(1)
        self.assertLessEqual(n, 3)
        self.assertGreaterEqual(n, 2)

    def test_needs_a_frame_after_the_last_start(self):
        self.hear()
        self.assertEqual(self.step(1), 1)
        self.assertEqual(self.step(2 * self.messtime), 0)          # nothing new heard: waits
        self.hear()
        self.assertEqual(self.step(1), 1)

    def test_base_call_any_ssid_counts(self):
        for call in ('MD2XYZ', 'MD2XYZ-1', 'MD2XYZ-15'):
            with self.subTest(call=call):
                self.hear(frame(call))
                self.assertEqual(self.step(self.messtime + 1), 1)

    def test_other_call_port_or_digi_does_not_count(self):
        for f, ports in ((frame('MD2XYA'), None), (frame('MD2XY'), None), (frame(), (2,)),
                         (frame(via=[('MD3DIG', True)]), None)):
            with self.subTest(f=f, ports=ports):
                self.hear(f, ports)
                self.assertEqual(self.step(self.messtime + 1), 0)

    def test_heard_directly_with_unused_digi_counts(self):
        self.hear(frame(via=[('MD3DIG', False)]))
        self.assertEqual(self.step(1), 1)

    def test_ui_gate_ignores_other_frames(self):
        for ctl in ('I', 'RR', 'SABM', 'DISC'):
            with self.subTest(ctl=ctl):
                self.hear(frame(ctl=ctl))
                self.assertEqual(self.step(self.messtime + 1), 0)
        self.hear(frame(ctl='UI'))
        self.assertEqual(self.step(1), 1)

    def test_timeout_quality_0_nothing_heard_and_back(self):
        self.hear()
        self.step(1)
        self.assertGreater(self.peer.quality, 0)
        self.step(self.timeout_min * 60 - 10)
        self.assertGreater(self.peer.quality, 0)                   # the last value stays before the time-out
        self.step(30)
        self.assertEqual(self.peer.quality, 0)
        self.assertEqual(self.peer.last_error, 'nothing heard')
        self.hear()
        self.assertEqual(self.step(1), 1)
        self.assertGreater(self.peer.quality, 0)
        self.assertNotEqual(self.peer.last_error, 'nothing heard')


class RxGateAny(_Gate):
    gate = 'any'

    def test_any_counts_every_frame(self):
        for ctl in ('I', 'RR', 'UI'):
            with self.subTest(ctl=ctl):
                self.hear(frame(ctl=ctl))
                self.assertEqual(self.step(self.messtime + 1), 1)


class RxGateOff(_Gate):
    gate = ''

    def test_off_measures_without_reception(self):
        self.assertGreaterEqual(self.step(3 * self.messtime + 1), 2)       # one in setUp, then each MESSTIME (+ slack)


class RxGateDigis(_Gate):
    digis = ('MD3DIG', 'MD4DIG')

    def test_exactly_reverse_and_repeated(self):
        bad = ([('MD3DIG', True), ('MD4DIG', True)], [('MD4DIG', True)], [('MD4DIG', True), ('MD3DIG', False)],
               [], [('MD4DIG', True), ('MD3DIG', True), ('MD5DIG', True)], [('MD4DIG', True), ('MD9DIG', True)])
        for via in bad:
            with self.subTest(via=via):
                self.hear(frame(via=via))
                self.assertEqual(self.step(self.messtime + 1), 0)
        self.hear(frame(via=[('MD4DIG', True), ('MD3DIG', True)]))
        self.assertEqual(self.step(1), 1)


class RxGateLminus(_Gate):
    typ = 'L-'

    def test_l_minus_waits_too(self):
        self.assertEqual(self.step(2 * self.messtime), 0)
        self.hear()
        self.assertEqual(self.step(1), 1)


@unittest.skipUnless(HAVE, 'PRIO 112 not built yet')
class Config(unittest.TestCase):
    def test_normalised_and_strict(self):
        from core.routing.config import normalize_link
        self.assertEqual(normalize_link(dict(call='MD2XYZ', typ='N', port_id=1, rx_gate='ui')).get('rx_gate', ''), '')
        link = normalize_link(dict(call='MD2XYZ', typ='L+', port_id=1, rx_gate='ui', rx_timeout_min=30))
        self.assertEqual((link['rx_gate'], link['rx_timeout_min']), ('ui', 30))
        self.assertEqual(normalize_link(dict(call='MD2XYZ', typ='L-', port_id=1)).get('rx_gate', ''), '')
        self.assertEqual(normalize_link(dict(call='MD2XYZ', typ='L+', port_id=1)).get('rx_timeout_min', 60), 60)


if __name__ == '__main__':
    unittest.main()
