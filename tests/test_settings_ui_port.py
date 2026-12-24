import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""
S2 facade, area settings (cfg/settings_ui_port.py, R56): what the settings pages read from running parts and have
them take over. Fake core, no Tk. Inventions only (MD<n>xxx).
"""
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import cfg.settings_ui_port as S
from cfg.popt_config import Main_CFG
from cfg_tmpdir import TmpDataDirMixin
from core.port_manager import RxEchoVars
from core.ui_port import COMMANDS, QUERIES, CommandRefused, LocalClient
from test_ui_port_s2_facade import fake_core
from ui_port_area_check import AreaContract


def echo_core(*port_ids, links=()):
    from cfg.rx_echo_cfg import apply_links
    core = fake_core()
    rx_echo = {}
    for port_id in port_ids:
        rx_echo[port_id] = RxEchoVars(port_id)
    apply_links(rx_echo, list(links))
    core.port_manager.rx_echo = rx_echo
    return core


class TestSettingsUiPortContract(AreaContract, unittest.TestCase):
    MODULE = 'cfg.settings_ui_port'
    AREA = 'settings'
    SAMPLE_ARGS = {}

    def make_core(self):
        return echo_core(0, 1, links=[(0, 1, ('MD2ABC',))])


class RxEchoTest(TmpDataDirMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.cfg = Main_CFG()
        self._patch = patch.object(S, '_cfg', return_value=self.cfg)
        self._patch.start()

    def tearDown(self):
        self._patch.stop()
        super().tearDown()

    def test_state_as_it_runs(self):
        core = echo_core(0, 1, 2, links=[(0, 1, ('MD2ABC',)), (2, 1, ())])
        state = QUERIES['settings.rx_echo'].fnc(core)
        self.assertEqual(state, {'ports': [0, 1, 2], 'links': [[0, 1, ['MD2ABC']], [2, 1, []]]})

    def test_state_without_port_manager(self):
        core = SimpleNamespace()
        self.assertEqual(QUERIES['settings.rx_echo'].fnc(core), {'ports': [], 'links': []})

    def test_apply_takes_the_saved_rules(self):
        """ the saved rules go to the running ports; a rule of a port that does not run stays only saved """
        core = echo_core(0, 1, links=[(1, 0, ())])
        self.cfg.set_rx_echo_links([(0, 1, ('MD2ABC',)), (0, 5, ())])
        COMMANDS['settings.rx_echo_apply'].fnc(core)
        self.assertEqual(core.port_manager.rx_echo[1].rx_ports, {0: ['MD2ABC']})
        self.assertEqual(core.port_manager.rx_echo[0].rx_ports, {})        # 1 -> 0 is no saved rule any more
        self.assertEqual(QUERIES['settings.rx_echo'].fnc(core)['links'], [[0, 1, ['MD2ABC']]])

    def test_apply_without_port_manager_fails(self):
        from core.ui_port.jobs import JobFailed
        with self.assertRaises(JobFailed):
            COMMANDS['settings.rx_echo_apply'].fnc(SimpleNamespace())

    def test_local_admin_only(self):
        """ counter-check: an operator and a network client are refused """
        core = echo_core(0, 1)
        for name in ('settings.rx_echo', 'settings.rx_echo_apply'):
            reg = QUERIES.get(name) or COMMANDS.get(name)
            self.assertEqual(reg.role, 'admin', name)
            self.assertTrue(reg.local_only, name)
        with self.assertRaises(CommandRefused):
            LocalClient(core, role='operator').call('settings.rx_echo_apply')
        self.assertTrue(LocalClient(core).call('settings.rx_echo_apply'))        # admin: taken


if __name__ == '__main__':
    unittest.main()
