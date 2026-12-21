import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""R35 user report: system schema, box DIGI and its line lit only with L3 digi traffic (managed digi, one AX25Conn
per hop). L2 digi traffic (frame only repeated, H bit) left both dark: the L2 digi creates no connection. Now the
frames the port sends from its digi buffer (digi_snapshot()['frames']['tx'], DEV-AX25) light the box and the line
to that port; 'active' shows the repeated frames of the last minute; the mode per port (L2 / L3 / L2+L3)."""
import unittest
from types import SimpleNamespace

from gui.schema import model as m
from gui.schema import sources as src


class Port:
    def __init__(self, pid, l3=0):
        self.port_id, self.port_typ, self.portname, self.device_is_running = pid, 'KISSTCP', f'P{pid}', True
        self.tx, self.l3 = 0, l3

    def digi_snapshot(self):
        routes = [(self.port_id, self.port_id, 'TEST02', 'TEST03')] if self.l3 else []
        return {'active': self.l3, 'routes': routes, 'frames': {'rx': self.tx, 'tx': self.tx, 'ui': 0}}


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


DIGI_CFG = {'MD1TES': {'digi_enabled': True, 'managed_digi': False},
            'TEST01': {'digi_enabled': True, 'managed_digi': True},
            'TEST02': {'digi_enabled': False, 'managed_digi': False}}


def sources(clock):
    cfg = SimpleNamespace(get_digi_CFG=lambda: DIGI_CFG)
    return src.SchemaSources(SimpleNamespace(), cfg=cfg, mono=clock, start=lambda *a, **k: None)


def view(s, ports):
    digi = s._digi(ports)
    inp = {'host': {'running': True}, 'ports': s._ports(ports, None, digi), 'digi': digi}
    return m.build_view(inp)


class TestL2Digi(unittest.TestCase):

    def setUp(self):
        self.clock = Clock()
        self.s = sources(self.clock)
        self.ports = {0: Port(0), 1: Port(1)}

    def tick(self, dt=2.0):
        self.clock.t += dt
        return view(self.s, self.ports)

    def test_idle_shows_config_mode_and_stays_dark(self):
        v = self.tick()
        node = v.nodes['digi']
        self.assertEqual(node.state, m.OK)
        self.assertEqual(node.lines, ['sy_lg_active 0', 'L2+L3'])
        self.assertIsNone(v.edge('port:0', 'digi'))

    def test_l2_repeat_lights_box_and_line(self):
        self.tick()
        self.ports[1].tx += 5                   # five frames repeated on port 1
        v = self.tick()
        self.assertEqual(v.nodes['digi'].state, m.ACTIVE)
        self.assertEqual(v.nodes['digi'].lines[:2], ['sy_lg_active 5/min', 'P1 L2'])
        self.assertEqual(v.edge('port:1', 'digi').state, m.ACTIVE)
        self.assertIsNone(v.edge('port:0', 'digi'))

    def test_hold_then_dark_then_gone(self):
        self.tick()
        self.ports[1].tx += 3
        self.tick()
        v = self.tick(src.DIGI_HOLD_S - 2.0)            # still within the hold
        self.assertEqual(v.nodes['digi'].state, m.ACTIVE)
        v = self.tick(4.0)                              # hold over: dark, still counted for the minute
        self.assertEqual(v.nodes['digi'].state, m.OK)
        self.assertEqual(v.edge('port:1', 'digi').state, m.OK)
        self.assertEqual(v.nodes['digi'].lines[0], 'sy_lg_active 3/min')
        v = self.tick(src.DIGI_WINDOW_S)                # a minute later: no traffic, the line is gone
        self.assertEqual(v.nodes['digi'].lines, ['sy_lg_active 0', 'L2+L3'])
        self.assertIsNone(v.edge('port:1', 'digi'))

    def test_mixed_port_and_l3_unchanged(self):
        self.tick()
        self.ports[0].l3 = 1
        self.ports[0].tx += 2
        v = self.tick()
        node = v.nodes['digi']
        self.assertEqual(node.lines[:3], ['sy_lg_active 1 · 2/min', 'P0 L2+L3', 'P0→P0'])
        self.assertEqual(node.notes, ['P0: L2+L3 · L2 2/min · L3 1'])
        self.assertEqual(v.edge('port:0', 'digi').state, m.ACTIVE)

    def test_l3_only_as_before(self):
        self.ports[1].l3 = 2
        v = self.tick()
        self.assertEqual(v.nodes['digi'].lines[:2], ['sy_lg_active 2', 'P1 L3'])
        self.assertEqual(v.nodes['digi'].state, m.ACTIVE)

    def test_counter_reset_after_port_restart(self):
        self.ports[1].tx = 50
        self.tick()
        self.ports[1].tx = 1                    # port restarted
        v = self.tick()
        self.assertEqual(v.nodes['digi'].lines[0], 'sy_lg_active 0')
        self.ports[1].tx = 4
        v = self.tick()
        self.assertEqual(v.nodes['digi'].lines[0], 'sy_lg_active 3/min')

    def test_line_dark_for_idle_port_while_other_is_active(self):
        self.tick()
        self.ports[0].tx += 1
        self.ports[1].tx += 1
        self.tick()
        self.clock.t += src.DIGI_HOLD_S + 1
        self.ports[1].tx += 1                   # only port 1 repeats again
        v = view(self.s, self.ports)
        self.assertEqual(v.nodes['digi'].state, m.ACTIVE)
        self.assertEqual(v.edge('port:1', 'digi').state, m.ACTIVE)
        self.assertEqual(v.edge('port:0', 'digi').state, m.OK)


class TestConfigMode(unittest.TestCase):

    def test_modes(self):
        for cfg, mode in (({}, ''), ({'A': {'digi_enabled': True}}, 'L3'),
                          ({'A': {'digi_enabled': True, 'managed_digi': False}}, 'L2'), (None, '')):
            s = src.SchemaSources(SimpleNamespace(), cfg=SimpleNamespace(get_digi_CFG=lambda c=cfg: c),
                                  start=lambda *a, **k: None)
            self.assertEqual(s._digi_cfg_mode(), mode)


if __name__ == '__main__':
    unittest.main()
