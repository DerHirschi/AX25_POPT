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
    SAMPLE_ARGS = {'port_id': 1}

    def make_core(self):
        return echo_core(0, 1, links=[(0, 1, ('MD2ABC',))])


class FakePort:
    port_id = 2
    device_is_running = False
    device_state = 'reconnecting'

    def __init__(self):
        self.transport = SimpleNamespace(device_name=lambda: '/dev/pts/7', problem='')
        self.tnc_info = SimpleNamespace(text=lambda: 'KISS TNC-X 1.2')
        self.tnc_protocol = SimpleNamespace(port_missing=(2, 1))

    @staticmethod
    def device_status():
        return {'state': 'reconnecting', 'retries': 3}

    @staticmethod
    def mesh_status():
        return {'state': 'up', 'my_id': '!a1b2', 'rx_ax25': 1, 'rx_text': 2, 'tx': 3}


class PortLiveTest(unittest.TestCase):
    def _core(self):
        core = fake_core()
        prim = SimpleNamespace(port_id=1)
        core.port_manager.ax25_ports[2] = FakePort()
        core.port_manager.get_multi_ch_master_ports = lambda: {4: object(), 1: object()}
        core.port_manager.get_dualPort_primary_PH = lambda pid: prim if pid in (1, 2) else None
        core.get_mcast_server = lambda: SimpleNamespace(get_mcast_port_id=lambda: 1)
        return core

    def test_running_port(self):
        row = QUERIES['settings.port_live'].fnc(self._core(), port_id=2)
        self.assertEqual(row, {
            'port_id': 2, 'exists': True, 'running': False, 'device_state': 'reconnecting', 'retries': 3,
            'device': True, 'device_name': '/dev/pts/7', 'device_problem': '', 'probe': 'KISS TNC-X 1.2',
            'agw_missing': [2, 1], 'mesh': {'state': 'up', 'my_id': '!a1b2', 'rx_ax25': 1, 'rx_text': 2, 'tx': 3},
            'telnet': None, 'masters': [1, 4], 'dual_primary': 1, 'mcast_port': 1})

    def test_telnet_port(self):
        """ sessions and the newest access log entries of this port; the page filters them like the live log """
        from gui.settings.cfg_source import LivePort
        core = self._core()
        entries = [{'k': 'login', 'p': 3, 'c': 'MD2ABC', 'ip': '192.0.2.50'},
                   {'k': 'fail', 'p': 3, 'c': 'MD3DEF', 'ip': '198.51.100.7'}]
        log = SimpleNamespace(recent=lambda n, match, kinds, port_id: [e for e in entries if e['p'] == port_id][-n:])
        core.port_manager.ax25_ports[3] = SimpleNamespace(
            port_id=3, device_is_running=True, server=SimpleNamespace(access_log=log),
            get_telnet_sessions=lambda: [dict(call='MD2ABC', ip='192.0.2.50', since=1.0, state=2, rx=1, tx=2,
                                              extra='x')])
        row = QUERIES['settings.port_live'].fnc(core, port_id=3)
        self.assertEqual(row['telnet']['sessions'],
                         [dict(call='MD2ABC', ip='192.0.2.50', since=1.0, state=2, rx=1, tx=2)])
        port = LivePort(row)
        self.assertEqual(port.get_telnet_sessions()[0]['call'], 'MD2ABC')
        self.assertEqual([e['c'] for e in port.server.access_log.recent(10, '', {'fail'}, 3)], ['MD3DEF'])
        self.assertEqual(port.server.access_log.recent(10, 'MD2ABC', None, 3), [entries[0]])
        # the page's filter is the access log's own (no core import in the page)
        from ax25.ax25_ports.telnet.access_log import entry_matches as core_matches
        from gui.settings.cfg_source import entry_matches
        samples = entries + [{'k': 'login', 'p': 3, 'c': 'MD2ABC-7', 'ip': '203.0.113.9'}, {'k': 'x'}]
        for e in samples:
            for args in (('', None, None), ('md2abc', None, 3), ('203.0', {'login'}, 3), ('MD9', None, None),
                         ('', {'fail'}, 4)):
                self.assertEqual(entry_matches(e, *args), core_matches(e, *args), (e, args))
        # counter-check: no Telnet port - no sessions, no log
        self.assertFalse(hasattr(LivePort(QUERIES['settings.port_live'].fnc(core, port_id=2)), 'get_telnet_sessions'))

    def test_port_that_does_not_run(self):
        """ counter-check: no port object - nothing of it, the other ports' parts still there; the primary itself
        is no secondary """
        core = self._core()
        row = QUERIES['settings.port_live'].fnc(core, port_id=9)
        self.assertFalse(row['exists'])
        self.assertEqual((row['masters'], row['dual_primary'], row['mcast_port']), ([1, 4], None, 1))
        self.assertIsNone(QUERIES['settings.port_live'].fnc(core, port_id=1)['dual_primary'])

    def test_broken_port_still_answers(self):
        core = self._core()
        port = core.port_manager.ax25_ports[2]
        port.device_status = lambda: 1 / 0
        port.transport = SimpleNamespace(device_name=lambda: 1 / 0)
        row = QUERIES['settings.port_live'].fnc(core, port_id=2)
        self.assertEqual((row['retries'], row['device_name']), (0, ''))

    def test_port_id_range(self):
        with self.assertRaises(ValueError):
            QUERIES['settings.port_live'].fnc(self._core(), port_id=-1)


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
        for name in ('settings.rx_echo', 'settings.rx_echo_apply', 'settings.port_live'):
            reg = QUERIES.get(name) or COMMANDS.get(name)
            self.assertEqual(reg.role, 'admin', name)
            self.assertTrue(reg.local_only, name)
        with self.assertRaises(CommandRefused):
            LocalClient(core, role='operator').call('settings.rx_echo_apply')
        self.assertTrue(LocalClient(core).call('settings.rx_echo_apply'))        # admin: taken


if __name__ == '__main__':
    unittest.main()
