"""
R25A SOLL-1: managed digi via an alias with a REAL AX25Conn on the caller's side. The alias call has no station
config; before, set_station_cfg raised ConnectionError and the caller got neither a link nor a DM. Now the
links borrow the config of the digi's station (stat_cfg_fallback). Calls are free inventions (MD<n>xxx).
"""
import cli  # noqa: F401  (import order: avoids circular imports)
import unittest
from types import SimpleNamespace
from unittest import mock

from ax25.ax25_l2.ax25dec_enc import AX25Frame
from ax25.ax25_l3 import ax25Connection
from ax25.ax25_l3.ax25Digi import AX25DigiConnection
from cfg.default_config import getNew_port_cfg, getNew_station_cfg

STATION, ALIAS = 'MD2DIG', 'MD2RLY'


def sabm_via_alias():
    frame = AX25Frame(dict(from_call_str='MD1AAA', to_call_str='MD3CCC', via_calls=[ALIAS]))
    frame.ctl_byte.SABMcByte()
    frame.encode_ax25frame()
    return frame


class TestAliasRealConn(unittest.TestCase):
    def setUp(self):
        stat = dict(getNew_station_cfg(), stat_parm_Call=STATION)
        cfg = ax25Connection.POPT_CFG
        for name, fn in (('get_port_CFG_fm_id', lambda pid: getNew_port_cfg()),
                         ('get_stat_CFG_fm_call', lambda call: dict(stat) if call == STATION else {}),
                         ('get_guiCFG_locator', lambda: '')):
            p = mock.patch.object(cfg, name, fn)
            p.start()
            self.addCleanup(p.stop)
        self.tx = SimpleNamespace(uid='MD1AAA:MD3CCC', own_port=None, eax_request=False, is_link_remote=False,
                                  cli_remote=True, is_digi=False, my_call_str='',
                                  new_digi_connection=lambda rx: True, set_station_cfg=lambda: True)
        self.manager = mock.MagicMock()
        self.manager.new_outgoing_connection.return_value = (self.tx, 'ok')
        # the rest of PoPT (MH, user DB, GUI) as a MagicMock: the CLI and statistics of AX25Conn reach into it
        self.handler = mock.MagicMock()
        self.handler.userDB.get_entry.return_value = mock.MagicMock(Language=0)
        self.handler.get_all_connections.return_value = {}
        self.handler.connection_manager = self.manager
        self.port = SimpleNamespace(port_id=1, popt_handler=self.handler, connections={},
                                    delete_digi_conn=mock.Mock(), send_digi_frame=mock.Mock(),
                                    digi_count=mock.Mock())
        self.handler.port_manager.get_port_by_id.side_effect = lambda pid: self.port if pid == 1 else None
        self.tx.own_port = self.port

    def _digi(self, **extra):
        frame = sabm_via_alias()
        conf = dict(ax25_conf=frame.get_frame_conf(), digi_call=ALIAS, digi_ssid=0, rx_port=self.port,
                    tx_port_rule='rx')
        conf.update(extra)
        return AX25DigiConnection(conf), frame

    def test_alias_link_borrows_the_station_config(self):
        digi, frame = self._digi(digi_station=STATION)
        digi.digi_rx_handle(frame)
        self.assertEqual(digi.get_state(), 2)
        rx = digi.get_rx_conn()
        self.assertIsInstance(rx, ax25Connection.AX25Conn)
        self.assertEqual(rx.my_call_str, ALIAS)
        self.assertTrue(rx.stat_cfg_borrowed)                   # no station CLI on the digi link
        self.assertEqual(self.manager.new_outgoing_connection.call_args[1]['stat_cfg_fallback'], STATION)

    def test_refused_onward_link_dm_without_port_count(self):
        # R25A SOLL-4: no_port is a reason code of the digi (port missing), not a search in the error text
        self.manager.new_outgoing_connection.return_value = (False, 'Error: Port 1 not allowed')
        digi, frame = self._digi(digi_station=STATION)
        digi.digi_rx_handle(frame)
        self.port.send_digi_frame.assert_called_once()          # DM to the caller (S10)
        self.port.digi_count.assert_not_called()

    def test_missing_port_counted(self):
        digi, frame = self._digi(digi_station=STATION, tx_port_rule='ssid', digi_ssid=7)
        digi.digi_rx_handle(frame)
        self.port.digi_count.assert_called_once_with('no_port')
        self.port.send_digi_frame.assert_called_once()
        self.manager.new_outgoing_connection.assert_not_called()

    def test_without_station_the_setup_fails(self):
        # what happened before the fix: the alias call has no config
        digi, frame = self._digi()
        with self.assertRaises(ConnectionError):
            digi.digi_rx_handle(frame)


if __name__ == '__main__':
    unittest.main()
