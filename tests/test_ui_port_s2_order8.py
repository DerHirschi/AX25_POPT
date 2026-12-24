"""
Fern-GUI S2, order 8 (KOORDINATION>CORE-78, GUI-2>CORE-5): the facade parts of DEV-Core -
portgroup.* (i/j/k), station.* (n) and schema.state (o). Fake core as in test_ui_port_s2_facade.
"""
import threading
import unittest
from types import SimpleNamespace
from unittest import mock

from core.ui_port import COMMANDS, QUERIES, CommandRefused, LocalClient
from core.ui_port.plain import thaw
from test_ui_port_s2_facade import Conn, Rec, fake_core


class Base(unittest.TestCase):
    def setUp(self):
        self.core = fake_core({3: Conn(3)})
        self.addCleanup(self.core.ui_jobs.stop, 2.0)
        self.core.ui_tasker_thread = threading.current_thread()     # queries run inline (tasker thread)
        self.client = LocalClient(self.core, role='operator')
        self.admin = LocalClient(self.core)
        self.rec = Rec()
        self.client.subscribe(self.rec, kinds={'job_done'})
        self.admin.subscribe(self.rec, kinds={'job_done'})

    def run_job(self, client, name, /, **args):
        client.call(name, **args)
        self.core.ui_jobs.run_fast()
        return [f for k, f in self.rec.got if k == 'job_done'][-1]


class FakeGroup:
    def __init__(self, primary, cfg_primary):
        self.primary, self.cfg_primary = primary, cfg_primary
        self.reset = 0

    def snapshot(self):
        return {'primary': self.primary, 'cfg_primary': self.cfg_primary, 'name': 'Gruppe', 'tx_mode': 'primary',
                'on_air': None, 'stations': 1, 'warn': [],
                'members': [{'port': 1, 'rx_only': False, 'rx': 4}, {'port': 2, 'rx_only': True, 'rx': 2}]}

    def station_rows(self):
        return [{'call': 'MD2ABC', 'ports': {1: 3, 2: 1}, 'first': {1: 2}, 'last_s': {1: 1.5}, 'only_here': {},
                 'first_port': 1, 'last_port': 2, 'tx_port': 1, 'tx_reason': 'primary', 'dist_km': None,
                 'age_s': 1.5}]

    def reset_counters(self):
        self.reset += 1


class TestPortGroup(Base):
    """ i/j/k: portgroup.apply, portgroup.state, portgroup.reset_counters """

    def setUp(self):
        super().setUp()
        self.group = FakeGroup(primary=2, cfg_primary=1)            # port 2 stands in for the configured 1
        self.active = {1: {}}
        self.core.port_manager = mock.Mock(ax25_ports={})
        self.core.port_manager.get_port_groups.return_value = {2: self.group}
        self.core.port_manager.set_portGroup_fm_cfg.side_effect = lambda: dict(self.active)
        self.cfg = {'1': {'primary': 1, 'members': [1, 2]}, '3': {'primary': 3, 'members': [3, 4]}}
        p = mock.patch('cfg.popt_config.POPT_CFG.get_portGroup_CFG', side_effect=lambda: dict(self.cfg))
        p.start()
        self.addCleanup(p.stop)

    def test_names_roles_local(self):
        self.assertEqual(COMMANDS['portgroup.apply'].role, 'admin')
        self.assertEqual(QUERIES['portgroup.state'].role, 'operator')
        self.assertEqual(COMMANDS['portgroup.reset_counters'].role, 'operator')
        for reg, name in ((COMMANDS, 'portgroup.apply'), (QUERIES, 'portgroup.state'),
                          (COMMANDS, 'portgroup.reset_counters')):
            self.assertTrue(reg[name].local_only, name)

    def test_apply_names_the_groups_not_active(self):
        got = self.run_job(self.admin, 'portgroup.apply')
        self.assertFalse(got['ok'])
        self.assertIn('not active: 3', got['error'])
        self.cfg.pop('3')
        self.assertTrue(self.run_job(self.admin, 'portgroup.apply')['ok'])
        self.assertEqual(self.core.port_manager.set_portGroup_fm_cfg.call_count, 2)
        with self.assertRaises(CommandRefused):                             # operator: refused (admin)
            self.client.call('portgroup.apply')
        self.assertEqual(self.core.port_manager.set_portGroup_fm_cfg.call_count, 2)

    def test_state_by_configured_primary(self):
        got = thaw(self.client.query('portgroup.state', port_id=1))
        self.assertEqual(got['snapshot']['cfg_primary'], 1)
        self.assertEqual(got['stations'][0]['ports'], {1: 3, 2: 1})
        self.assertIsNone(self.client.query('portgroup.state', port_id=2))     # the stand-in is no key

    def test_reset_counters(self):
        self.assertTrue(self.run_job(self.client, 'portgroup.reset_counters', port_id=1)['ok'])
        self.assertEqual(self.group.reset, 1)
        self.assertIn('no active port group', self.run_job(self.client, 'portgroup.reset_counters',
                                                           port_id=5)['error'])


if __name__ == '__main__':
    unittest.main()
