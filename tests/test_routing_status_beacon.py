"""PRIO 9 L1: STATUS beacon like TheNetNode BEACON_STATUS (core/routing/status_beacon.py).
R42 PRIO 9 (E1, E2, E4): command frame with poll bit, first beacon right away, METRIC beacon."""
import time
import unittest
from types import SimpleNamespace

from core.routing import status_beacon as SB
from core.routing.config import getNew_routing_cfg, normalize_beacon_cfg, normalize_routing_cfg
from core.routing.constants import INP, TNN, THENET, FLEXNET, LOCAL, LOCAL_M
from tests.test_routing_sim import RoutingSimBase


class TestText(unittest.TestCase):
    def test_runtime(self):
        self.assertEqual(SB.runtime_text(0), '       ')
        self.assertEqual(SB.runtime_text(7), '     7s')
        self.assertEqual(SB.runtime_text(5 * 60 + 3), ' 5m, 3s')
        self.assertEqual(SB.runtime_text(4 * 3600 + 12 * 60), ' 4h,12m')
        self.assertEqual(SB.runtime_text(2 * 86400 + 3 * 3600 + 59), ' 2d, 3h')
        for sec in (0, 7, 303, 15120, 183600, 99 * 86400):
            self.assertEqual(len(SB.runtime_text(sec)), 7)

    def test_head_and_neighbours(self):
        text = SB.status_text(3, 1, 42, 2, 4 * 3600 + 12 * 60, [('MD1AAA', 123), ('MD2BBB-7', 0)])
        lines = text.split('\r')
        self.assertEqual(lines[0], 'Links:  3, Convers:  1, Dest/Nodes:  42, Buffers:     2, Runtime:  4h,12m')
        self.assertEqual(lines[1], 'MD1AAA:12   MD2BBB-7:--')
        self.assertEqual(lines[-1], '')                 # ends with CR

    def test_lines_at_most_79(self):
        nbrs = [(f'MD{i}AAA-{i % 16}', 1000 + i) for i in range(30)]
        for line in SB.status_text(1, 0, 1, 0, 1, nbrs).split('\r'):
            self.assertLessEqual(len(line), SB.LINE_MAX)

    def test_split_frames(self):
        self.assertEqual(SB.split_frames('x' * 256), [b'x' * 256])
        parts = SB.split_frames('y' * 700)
        self.assertEqual([len(p) for p in parts], [229, 234, 234, 3])
        self.assertEqual(b''.join(parts), b'y' * 700)
        self.assertEqual(len(SB.split_frames('z' * 100000)), SB.MAX_PARTS)


class TestConfig(unittest.TestCase):
    def test_factory_off(self):
        cfg = getNew_routing_cfg()['beacon']
        self.assertEqual(cfg, dict(status_interval=300, status_ports=[], metric_ports=[]))

    def test_normalize(self):
        cfg = normalize_beacon_cfg(dict(status_interval=10, status_ports=[3, '1', 3, -2, 'x'], metric_ports=['2', 2]))
        self.assertEqual(cfg, dict(status_interval=300, status_ports=[1, 3], metric_ports=[2]))
        self.assertEqual(normalize_beacon_cfg(dict(status_interval=99999))['status_interval'], 3600)
        self.assertEqual(normalize_beacon_cfg(None), dict(status_interval=300, status_ports=[], metric_ports=[]))
        self.assertIn('beacon', normalize_routing_cfg({}))


class _Port:
    def __init__(self, conns=0, fail=False):
        self.connections = {i: object() for i in range(conns)}
        self.sent = []
        self.fail = fail

    def send_UI_frame(self, own_call, add_str, text, cmd_poll=(False, False), pid=0xF0):
        if self.fail:
            raise OSError('port gone')
        self.sent.append((own_call, add_str, text, pid))
        self.cmd_poll = cmd_poll
        return True


def _peer(call, typ, quality, internal=False):
    return SimpleNamespace(call=call, typ=typ, quality=quality, internal=internal, port_id=1, my_quality=quality,
                           his_quality=quality, stats=dict(rx_bytes=1000, tx_bytes=234))


class _Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def _engine(ports, virtual=()):
    conv = SimpleNamespace(user_count=lambda: 4)
    popt = SimpleNamespace(port_manager=SimpleNamespace(ax25_ports=ports), get_loConverse=lambda: conv)
    peers = [_peer('MD1INP', INP, 250), _peer('MD2TNN', TNN, 0), _peer('MD3THE', THENET, 1900),
             _peer('MD4FLX', FLEXNET, 80), _peer('MD5LOC', LOCAL, 10), _peer('MD6LOM', LOCAL_M, 10),
             _peer('MD7INT', INP, 10, internal=True)]
    eng = SimpleNamespace(popt=popt, node_call='MD9NOD', virtual_ports=frozenset(virtual),
                          db=SimpleNamespace(peers=peers, nodes={'A': 1, 'B': 2}),
                          l4=SimpleNamespace(active=lambda: [1]), _started=0.0,
                          get_port=lambda pid: ports.get(pid),
                          links=SimpleNamespace(l2_srtt10=lambda peer: 80))
    return eng


class TestService(unittest.TestCase):
    def test_collect(self):
        eng = _engine({1: _Port(conns=2), 2: _Port(conns=1)})
        data = SB.StatusBeacon(eng).collect()
        self.assertEqual((data['links'], data['convers'], data['nodes'], data['buffers']), (3, 4, 2, 1))
        self.assertEqual([c for c, _q in data['neighbours']], ['MD1INP', 'MD2TNN', 'MD3THE', 'MD4FLX'])

    def test_send_to_status_from_node_call(self):
        port = _Port()
        eng = _engine({1: port})
        beacon = SB.StatusBeacon(eng)
        beacon.configure(dict(status_interval=300, status_ports=[1]))
        self.assertEqual(beacon.send(), 1)
        own, dest, text, pid = port.sent[0]
        self.assertEqual((own, dest, pid), ('MD9NOD', 'STATUS', 0xF0))
        self.assertEqual(port.cmd_poll, (True, True))       # E1: command frame, poll bit set, as TNN
        self.assertTrue(text.startswith(b'Links:  0, Convers:  4, Dest/Nodes:   2, Buffers:     1'))
        self.assertIn(b'MD1INP:25 ', text)
        self.assertIn(b'MD2TNN:--', text)
        self.assertNotIn(b'MD5LOC', text)

    def test_virtual_and_missing_ports_skipped(self):
        radio, telnet = _Port(), _Port()
        eng = _engine({1: radio, 5: telnet}, virtual=(5,))
        beacon = SB.StatusBeacon(eng)
        beacon.configure(dict(status_ports=[1, 5, 9]))
        with self.assertLogs('PoPT', level='WARNING') as logs:
            self.assertEqual(beacon.send(), 1)
            beacon.send()                                   # warned once per port
        self.assertEqual(len(telnet.sent), 0)
        self.assertEqual(len(logs.output), 2)

    def test_port_error_does_not_stop_others(self):
        good = _Port()
        eng = _engine({1: _Port(fail=True), 2: good})
        beacon = SB.StatusBeacon(eng)
        beacon.configure(dict(status_ports=[1, 2]))
        with self.assertLogs('PoPT', level='ERROR'):
            self.assertEqual(beacon.send(), 1)
        self.assertEqual(len(good.sent), 1)

    def test_timer(self):
        port, clock = _Port(), _Clock()
        beacon = SB.StatusBeacon(_engine({1: port}), clock=clock)
        beacon.tick()                                       # no ports: nothing
        beacon.configure(dict(status_interval=300, status_ports=[1]))
        beacon.tick()
        self.assertEqual(len(port.sent), 1)                 # E2: first one right after switching on, as TNN
        clock.t += 299
        beacon.tick()
        self.assertEqual(len(port.sent), 1)
        clock.t += 1
        beacon.tick()
        beacon.tick()
        self.assertEqual(len(port.sent), 2)
        beacon.configure(dict(status_interval=300, status_ports=[1]))   # same config again: no extra beacon
        beacon.tick()
        self.assertEqual(len(port.sent), 2)
        beacon.configure(dict(status_ports=[]))
        clock.t += 1000
        beacon.tick()
        self.assertEqual(len(port.sent), 2)

    def test_no_node_call(self):
        port, clock = _Port(), _Clock()
        eng = _engine({1: port})
        eng.node_call = ''
        beacon = SB.StatusBeacon(eng, clock=clock)
        beacon.configure(dict(status_ports=[1]))
        clock.t += 10000
        beacon.tick()
        self.assertEqual(port.sent, [])


class TestBeaconValidate(unittest.TestCase):
    def test_range_and_virtual_port(self):
        from core.routing.config_check import validate
        draft = getNew_routing_cfg()
        draft['beacon'] = dict(status_interval='100', status_ports=[3, 9])
        problems = validate(draft, virtual_ports={9})
        keys = {(p.where, p.key) for p in problems}
        self.assertIn(('beacon status_interval', 'rt_val_param_range'), keys)
        self.assertIn(('beacon', 'rt_val_beacon_port_virtual'), keys)
        draft['beacon'] = dict(status_interval='600', status_ports=[3])
        self.assertFalse([p for p in validate(draft, virtual_ports={9}) if p.where.startswith('beacon')])


class TestMetric(unittest.TestCase):
    """E4: METRIC beacon after every L3RTT measurement, like TNN BEACON metric 2."""

    def test_text(self):
        when = time.mktime((2026, 12, 22, 14, 5, 3, 0, 0, -1))
        text = SB.metric_text('MD1AAA-2', 1, 123, 62, 61, 63, 80, 12345, when=when)
        self.assertEqual(text, b'22.12.26 14:05:03 MD1AAA-2(01)\r'
                               b'L3RTT=1230ms L3SRTT=620ms (610ms/630ms) L2SRTT=800ms SUM=12345\r')

    def test_text_never_negative(self):
        text = SB.metric_text('MD1AAA', 12, -5, None, 0, 0, 0, -1, when=0)
        self.assertIn(b'(12)\rL3RTT=0ms L3SRTT=0ms (0ms/0ms) L2SRTT=0ms SUM=0\r', text)

    def test_off_by_default(self):
        port = _Port()
        beacon = SB.StatusBeacon(_engine({1: port}))
        beacon.configure(dict(status_ports=[1]))
        self.assertEqual(beacon.metric(_peer('MD1INP', INP, 250), 300), 0)
        self.assertEqual(port.sent, [])

    def test_send_on_metric_ports(self):
        one, two, telnet = _Port(), _Port(), _Port()
        beacon = SB.StatusBeacon(_engine({1: one, 2: two, 5: telnet}, virtual=(5,)))
        beacon.configure(dict(metric_ports=[2, 5]))
        with self.assertLogs('PoPT', level='WARNING'):
            self.assertEqual(beacon.metric(_peer('MD1INP', INP, 250), 300), 1)
        self.assertEqual(one.sent, [])
        self.assertEqual(telnet.sent, [])
        own, dest, text, pid = two.sent[0]
        self.assertEqual((own, dest, pid, two.cmd_poll), ('MD9NOD', 'METRIC', 0xF0, (True, True)))
        self.assertIn(b' MD1INP(01)\rL3RTT=3000ms L3SRTT=2500ms (2500ms/2500ms) L2SRTT=800ms SUM=1234\r', text)
        self.assertEqual(beacon.metric_sent, 1)

    def test_no_status_beacon_from_metric_ports(self):
        port, clock = _Port(), _Clock()
        beacon = SB.StatusBeacon(_engine({1: port}), clock=clock)
        beacon.configure(dict(metric_ports=[1]))
        clock.t += 10000
        beacon.tick()
        self.assertEqual(port.sent, [])

    def test_broken_peer_never_raises(self):
        port = _Port()
        beacon = SB.StatusBeacon(_engine({1: port}))
        beacon.configure(dict(metric_ports=[1]))
        with self.assertLogs('PoPT', level='ERROR'):
            self.assertEqual(beacon.metric(SimpleNamespace(call='MD1AAA'), 300), 0)


class TestMetricFromL3rtt(RoutingSimBase):
    """E4: the L3RTT service hands every finished measurement to the METRIC beacon."""

    def setUp(self):
        super().setUp()
        self.calls = []
        self.a.status_beacon.metric = lambda peer, rtt10: self.calls.append((peer.call, rtt10))

    def test_echo_measurement(self):
        self.advance(30)                                    # links up, first measurements done
        self.assertTrue(self.calls)
        call, rtt10 = self.calls[-1]
        self.assertEqual(call, 'BBB')
        self.assertEqual(rtt10, self.a.db.find_peer('BBB', 0).last_rtt)


class TestMetricFromThenet(RoutingSimBase):
    typ_ab = THENET

    def setUp(self):
        super().setUp()
        self.calls = []
        self.a.status_beacon.metric = lambda peer, rtt10: self.calls.append((peer.call, rtt10))

    def test_four_times_l2_srtt(self):
        peer = self.a.db.find_peer('BBB', 0)
        self.a.l3._rtt_due(peer)
        self.assertEqual(self.calls, [('BBB', self.a.links.l2_srtt10(peer) * 4)])


if __name__ == '__main__':
    unittest.main()
