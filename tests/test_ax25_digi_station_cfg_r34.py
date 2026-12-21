"""
R34 (B-0345): managed digi under its own call. Neither link of the digi ends at a PoPT station: the caller's
side is addressed to the target, the onward side comes from the caller. Before, only a routing digi and an
alias (R25A) passed a station config to borrow; a managed digi under the station call (or the call with an
SSID) passed none, AX25Conn.__init__ raised ConnectionError ('No Station Config for <target>') and no connect
went through. Both links here are REAL AX25Conn objects, the onward one built like AX25Port._new_connection.
The plain (L2) digi builds no links and needs no station config: tests/test_ax25_digi_sim.py TestSimpleDigi.
Calls are free inventions (MD<n>xxx).
"""
import cli  # noqa: F401  (import order: avoids circular imports)
import logging
import unittest
from types import SimpleNamespace
from unittest import mock

from ax25.ax25_l2.ax25dec_enc import AX25Frame
from ax25.ax25_l3 import ax25Connection
from ax25.ax25_l3.ax25Digi import AX25DigiConnection
from cfg.default_config import getNew_port_cfg, getNew_station_cfg

STATION, ALIAS = 'MD2DIG', 'MD2RLY'
CALLER, TARGET = 'MD1AAA', 'MD3CCC'


def sabm_via(digi_call: str):
    frame = AX25Frame(dict(from_call_str=CALLER, to_call_str=TARGET, via_calls=[digi_call]))
    frame.ctl_byte.SABMcByte()
    frame.encode_ax25frame()
    return frame


class TestDigiStationConfig(unittest.TestCase):
    def setUp(self):
        logging.disable(logging.CRITICAL)
        self.addCleanup(logging.disable, logging.NOTSET)
        stat = dict(getNew_station_cfg(), stat_parm_Call=STATION)
        cfg = ax25Connection.POPT_CFG
        for name, fn in (('get_port_CFG_fm_id', lambda pid: getNew_port_cfg()),
                         ('get_stat_CFG_fm_call', lambda call: dict(stat) if call == STATION else {}),
                         ('get_guiCFG_locator', lambda: '')):
            p = mock.patch.object(cfg, name, fn)
            p.start()
            self.addCleanup(p.stop)
        self.outgoing = []
        self.manager = mock.MagicMock()
        self.manager.new_outgoing_connection.side_effect = self._new_outgoing
        # the rest of PoPT (MH, user DB, GUI) as a MagicMock: the CLI and statistics of AX25Conn reach into it
        self.handler = mock.MagicMock()
        self.handler.userDB.get_entry.return_value = mock.MagicMock(Language=0)
        self.handler.get_all_connections.return_value = {}
        self.handler.connection_manager = self.manager
        self.ports = {pid: SimpleNamespace(port_id=pid, popt_handler=self.handler, connections={},
                                           delete_digi_conn=mock.Mock(), send_digi_frame=mock.Mock(),
                                           digi_count=mock.Mock()) for pid in (0, 1)}
        self.handler.port_manager.get_port_by_id.side_effect = self.ports.get

    def _new_outgoing(self, dest_call, own_call, via_calls=None, port_id=-1, axip_add=('', 0), exclusive=False,
                      is_service=False, stat_cfg_fallback='', **_kw):
        """ like core/connection_manager -> AX25Port.build_new_connection -> _new_connection """
        self.outgoing.append(stat_cfg_fallback)
        port = self.ports.get(port_id if port_id != -1 else 0)
        frame = AX25Frame(dict(from_call_str=own_call, to_call_str=dest_call, via_calls=list(via_calls or [])))
        frame.ctl_byte.SABMcByte()
        frame.encode_ax25frame()
        try:
            conn = ax25Connection.AX25Conn(frame, rx=False, port=port, stat_cfg_fallback=stat_cfg_fallback)
        except ConnectionError:
            return False, f'no station config for {own_call}'
        return conn, 'ok'

    def _connect(self, digi_call, **extra):
        frame = sabm_via(digi_call)
        conf = dict(ax25_conf=frame.get_frame_conf(), digi_call=digi_call, rx_port=self.ports[0],
                    digi_ssid=int(digi_call.split('-')[1]) if '-' in digi_call else 0,
                    tx_port_rule='rx')
        conf.update(extra)
        digi = AX25DigiConnection(conf)
        digi.digi_rx_handle(frame)
        return digi

    def _assert_linked(self, digi, digi_call, tx_port=0):
        self.assertEqual(digi.get_state(), 2)
        rx, tx = digi.get_rx_conn(), digi._tx_conn
        self.assertIsInstance(rx, ax25Connection.AX25Conn)
        self.assertIsInstance(tx, ax25Connection.AX25Conn)
        self.assertEqual((rx.my_call_str, tx.my_call_str), (digi_call, digi_call))
        self.assertEqual((rx.to_call_str, tx.to_call_str), (CALLER, TARGET))
        self.assertTrue(rx.stat_cfg_borrowed and tx.stat_cfg_borrowed)     # no station CLI on digi links
        self.assertIs(tx.own_port, self.ports[tx_port])
        self.ports[0].send_digi_frame.assert_not_called()                  # no DM to the caller

    def test_managed_digi_under_the_station_call(self):
        """ the user's case: 'No Station Config for <target>', ConnectionError, no connect """
        digi = self._connect(STATION)
        self._assert_linked(digi, STATION)
        self.assertEqual(self.outgoing, [STATION])

    def test_node_connects_a_foreign_station_via_us(self):
        """ the user's way (anonymised): on a TNN node 'C MD4XXX <digi>' - SABM node -> MD4XXX via our station
        call with managed digi; neither the node nor MD4XXX have a station config here """
        frame = AX25Frame(dict(from_call_str='MD6NOD', to_call_str='MD4XXX', via_calls=[STATION]))
        frame.ctl_byte.SABMcByte()
        frame.encode_ax25frame()
        digi = AX25DigiConnection(dict(ax25_conf=frame.get_frame_conf(), digi_call=STATION, digi_ssid=0,
                                       rx_port=self.ports[0], tx_port_rule='rx'))
        digi.digi_rx_handle(frame)
        self.assertEqual(digi.get_state(), 2)
        self.assertEqual((digi.get_rx_conn().to_call_str, digi._tx_conn.to_call_str), ('MD6NOD', 'MD4XXX'))
        self.assertEqual(self.outgoing, [STATION])

    def test_managed_digi_call_with_ssid_as_tx_port(self):
        digi = self._connect(f'{STATION}-1', tx_port_rule='ssid')
        self._assert_linked(digi, f'{STATION}-1', tx_port=1)
        self.assertEqual(self.outgoing, [f'{STATION}-1'])         # set_station_cfg tries it without SSID

    def test_managed_digi_rule_mh(self):
        digi = self._connect(STATION, tx_port_rule='mh')
        self._assert_linked(digi, STATION)

    def test_alias_borrows_its_station(self):
        """ R25A, unchanged """
        digi = self._connect(ALIAS, digi_station=STATION)
        self._assert_linked(digi, ALIAS)
        self.assertEqual(self.outgoing, [STATION])

    def test_routing_digi_borrows_the_node_call(self):
        """ routing digi (FlexNet path passing), unchanged: node call for both links """
        route = dict(dest_call=TARGET, via_calls=[], port_id=1, axip=('', 0))
        digi = self._connect(STATION, route=route)
        self._assert_linked(digi, STATION, tx_port=1)
        self.assertEqual(self.outgoing, [STATION])

    def test_no_station_for_the_digi_call_still_fails(self):
        """ a digi call without any station config (orphan digi entry): refused as before, the port logs it """
        with self.assertRaises(ConnectionError):
            self._connect('MD5ORF')
        self.assertEqual(self.outgoing, [])


if __name__ == '__main__':
    unittest.main()
