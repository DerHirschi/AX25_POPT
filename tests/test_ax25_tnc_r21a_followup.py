"""DEV-TNC follow-up R21a (shared files, review diff T4_FOLLOWUP_R21A.diff):
- KOORDINATION>TNC-9: SABME from the remote on a connected link is a 'reset' for an app binding when EAX.25 takes
  it (eax_mode not 'off'); a SABME that 'off' ignores is none. Two-station simulation, real frames, modulo 128.
- review R21a NIT-3: a routing alias onto a TNC2-EMU station is refused with DM (no unbound link without CLI).
Calls are free inventions (MD<n>xxx)."""
import unittest
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: F401  import order
from ax25.ax25_ports.ax25Port import AX25Port
from ax25.ax25_ports.tnc_emu import core_adapter
from cfg.constant import CLI_TYP_TNC
from ax25.ax25_l3.eax_config import eax_peers_clear
from tests.test_ax25_conn_app_events import Recorder
from tests.test_ax25_eax_l2 import ReSim, _b_cfg, _connect
from tests.test_ax25_l2_two_station_sim import SimConn
from tests.test_tnc_emu_hook import FakeFrame


class TestSabmeReset(unittest.TestCase):
    def setUp(self):
        eax_peers_clear()
        self.addCleanup(eax_peers_clear)
        self.rec = Recorder()
        patcher = mock.patch.object(SimConn, 'app_bind', self.rec, create=True)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_sabme_on_mod128_link_is_reset(self):
        with ReSim() as sim:
            sim.a._port_cfg['parm_eax_mode'] = 'try'
            _connect(self, sim)
            self.assertEqual((sim.a.modulo, sim.b.modulo), (128, 128))
            sim.a.send_SABME()                  # A stays up, B gets a SABME while connected
            self.assertTrue(sim.run_until(lambda: any(k == 'reset' for _c, k, _i in self.rec.events),
                                          max_ticks=200))
        self.assertIn(('reset', {'dir': 'fm'}), self.rec.of('MD2BBB'))
        self.assertEqual([k for k, _i in self.rec.of('MD2BBB')].count('connected'), 1)

    def test_sabme_ignored_with_eax_off_is_no_reset(self):
        _b_cfg(self, parm_eax_mode='off')
        with ReSim() as sim:
            sim.a._port_cfg['parm_eax_mode'] = 'accept'     # A calls with SABM: modulo 8 link
            _connect(self, sim)
            sim.a.send_SABME()
            sim.run_until(lambda: False, max_ticks=100)
            self.assertEqual(sim.b.l3_state_id, 5)
        self.assertNotIn('reset', [k for k, _i in self.rec.of('MD2BBB')])


class TestAliasOntoTncStation(unittest.TestCase):
    def test_dm_no_link(self):
        port = AX25Port.__new__(AX25Port)
        port.port_id = 1
        port.connections = {}
        port._block_incoming_conn = 0
        port._popt_handler = SimpleNamespace(get_gui=lambda: None)
        port.send_DM_frame = mock.Mock()
        port._routing_alias_target = lambda frame: 'MD1TNC'
        with mock.patch('ax25.ax25_ports.ax25Port.POPT_CFG') as cfg, \
                mock.patch('ax25.ax25_ports.ax25Port.AX25Conn') as conn_cls, \
                mock.patch.object(core_adapter, 'claim_incoming') as claim:
            cfg.get_stationCalls_fm_port.return_value = ['MD1TNC']
            cfg.get_block_list_by_id.return_value = {}
            cfg.get_stat_CFG_fm_call.side_effect = lambda call: {'stat_parm_cli': CLI_TYP_TNC if call == 'MD1TNC' else 'NODE'}
            self.assertTrue(port._rx_new_conn_handler(FakeFrame()))
        port.send_DM_frame.assert_called_once()
        conn_cls.assert_not_called()
        claim.assert_not_called()


if __name__ == '__main__':
    unittest.main()
