import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""R37 user report: system schema showed DIGI 'aktiv 2/min, P0 L2' in green with lines P0 -> DIGI and DIGI -> HOST
although no digi was switched on. The port's digi buffer also sends frames that are no digipeat (DM answers through
send_digi_frame, e.g. a SABM via a node call without station config, R37 R3), and those were counted. Now: no
enabled digi station and no managed digi link -> box off (grey dashed), no counter, no port lines; the line
DIGI - HOST is gone for good (a digi connects ports only)."""
import unittest
from types import SimpleNamespace

from gui.schema import model as m
from gui.schema import sources as src
from gui.schema.demo import demo_inputs


class Port:
    def __init__(self, pid, l3=0):
        self.port_id, self.port_typ, self.portname, self.device_is_running = pid, 'KISSTCP', f'P{pid}', True
        self.tx, self.l3 = 0, l3

    def digi_snapshot(self):
        routes = [(self.port_id, self.port_id, 'TEST02', 'TEST03')] if self.l3 else []
        return {'active': self.l3, 'routes': routes, 'frames': {'rx': 0, 'tx': self.tx, 'ui': 0}}


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def build(digi_cfg, ports, clock, sends=2):
    ports = {port.port_id: port for port in ports}
    s = src.SchemaSources(SimpleNamespace(), cfg=SimpleNamespace(get_digi_CFG=lambda: digi_cfg), mono=clock,
                          start=lambda *a, **k: None)
    s._digi(ports)
    for port in ports.values():
        port.tx += sends                # frames out of the digi buffer (DM answers: no digipeat)
    clock.t += 5
    digi = s._digi(ports)
    return m.build_view({'host': {'running': True}, 'ports': s._ports(ports, None, digi), 'digi': digi})


OFF_CFGS = ({}, {'MD1TES': {'digi_enabled': False, 'managed_digi': False}},
            {'TEST01': {'digi_enabled': False, 'managed_digi': True}})


class TestDigiOff(unittest.TestCase):
    def test_no_digi_on_box_off_without_lines(self):
        for cfg in OFF_CFGS:
            view = build(cfg, [Port(0), Port(1)], Clock())
            node = view.nodes['digi']
            self.assertEqual((node.state, node.lines), (m.OFF, ['sy_off']), cfg)
            self.assertIsNone(view.edge('port:0', 'digi'), cfg)
            self.assertIsNone(view.edge('port:1', 'digi'), cfg)
            self.assertIsNone(view.edge('digi', 'host'), cfg)

    def test_counter_proof_digi_on(self):
        """Gegenprobe: the same frames with an enabled L2 digi light box and line as before."""
        view = build({'MD1TES': {'digi_enabled': True, 'managed_digi': False}}, [Port(0), Port(1)], Clock())
        self.assertEqual(view.nodes['digi'].state, m.ACTIVE)
        self.assertIn('4/min', view.nodes['digi'].lines[0])
        self.assertEqual(view.edge('port:0', 'digi').state, m.ACTIVE)
        self.assertIsNone(view.edge('digi', 'host'))                   # never a line to the host

    def test_running_managed_link_keeps_box_on(self):
        """switched off while a managed digi link still runs: the link is shown until it ends"""
        view = build({}, [Port(0, l3=1)], Clock(), sends=0)
        self.assertEqual(view.nodes['digi'].state, m.ACTIVE)
        self.assertIsNotNone(view.edge('port:0', 'digi'))

    def test_no_config_to_ask(self):
        """without a config object (tests, old callers) the box stays as counted"""
        s = src.SchemaSources(SimpleNamespace(), start=lambda *a, **k: None)
        self.assertIsNone(s._digi_cfg_mode())
        self.assertFalse(m.digi_off({'active': 0, 'l2_min': 2}))
        self.assertTrue(m.digi_off({'active': 0, 'l2_min': 2, 'cfg_mode': ''}))
        self.assertFalse(m.digi_off(None))

    def test_demo_and_no_host_line(self):
        view = m.build_view(demo_inputs(1000.0, 1))
        self.assertNotEqual(view.nodes['digi'].state, m.OFF)
        self.assertIsNone(view.edge('digi', 'host'))
        self.assertIsNotNone(view.edge('port:0', 'digi'))


class TestLabelShift(unittest.TestCase):
    def test_ll_label_one_character_right(self):
        """R37 user: the label 'LL' (line HOST - LOCAL, under CONVERSE) one character off the line"""
        view = m.build_view(demo_inputs(1000.0, 1))
        self.assertEqual(view.edge('host', 'local').label_dx, 1)
        self.assertEqual(view.edge('router', 'host').label_dx, 0)


if __name__ == '__main__':
    unittest.main()
