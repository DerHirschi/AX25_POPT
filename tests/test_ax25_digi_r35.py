"""
R35 (B-0347) digi error round, findings of the test net (TESTBBS>AX25-10) and the E2E run (TESTWACHE>AX25-1):
B1  a station call WITH SSID as digi call was never found (digi_cfg is saved under the full station call)
B2  the onward link on an AXIP port took the AXIP address of via_calls[0] (our own digi call) -> 'No AXIP Address'
B3  both sides of the L3 digi got channel 11, the connection manager moved one and logged an ERROR
(a) L3 mode: frames of a link not set up through us (no SABM: running since a switch L2 -> L3) are repeated like
    the L2 digi does, before they were dropped and the link hung until N2
(b) a digi call with a digi_cfg entry but no station config: its links get a minimal config (port parameters)
B2, B3 and (b) with REAL AX25Conn on both sides and the real ConnectionManager for the channels; B1 and (a) are
the port's choice of the path (tests/digi_sim.py, real AX25Port receive path). Calls are free inventions (MD<n>xxx).
"""
import cli  # noqa: F401  (import order: avoids circular imports)
import logging
import unittest
from types import SimpleNamespace
from unittest import mock

from ax25.ax25_l2.ax25dec_enc import AX25Frame
from ax25.ax25_l3 import ax25Connection
from ax25.ax25_l3.ax25Digi import AX25DigiConnection
from cfg.default_config import getNew_digi_cfg, getNew_port_cfg, getNew_station_cfg
from core import connection_manager as cm_mod
from digi_sim import DIGI, DigiSim

STATION = 'MD2DIG'
CALLER, TARGET, NEXT = 'MD1AAA', 'MD3CCC', 'MD4NXT'
ADDR = {TARGET: ('192.0.2.3', 10093), NEXT: ('192.0.2.4', 10093)}


def sabm(vias):
    frame = AX25Frame(dict(from_call_str=CALLER, to_call_str=TARGET, via_calls=list(vias)))
    frame.ctl_byte.SABMcByte()
    frame.encode_ax25frame()
    return frame


def _data(n, seed):
    return bytes((seed * 31 + i) % 26 + 65 for i in range(n))


class _RealConnBase(unittest.TestCase):
    """ both links real AX25Conn; the onward one built like AX25Port._new_connection """
    stations = (STATION,)
    digis = {STATION: True}

    def setUp(self):
        logging.disable(logging.CRITICAL)
        self.addCleanup(logging.disable, logging.NOTSET)
        cfg = ax25Connection.POPT_CFG
        stations, digis = set(self.stations), dict(self.digis)
        for name, fn in (('get_port_CFG_fm_id', lambda pid: dict(getNew_port_cfg(), parm_PacLen=111, parm_MaxFrame=4)),
                         ('get_stat_CFG_fm_call',
                          lambda call: dict(getNew_station_cfg(), stat_parm_Call=call) if call in stations else {}),
                         ('get_digi_is_enabled', lambda call: bool(digis.get(call))),
                         ('get_guiCFG_locator', lambda: '')):
            p = mock.patch.object(cfg, name, fn)
            p.start()
            self.addCleanup(p.stop)
        getattr(ax25Connection, '_MINIMAL_CFG_LOGGED', set()).clear()
        self.outgoing = []
        self.manager = mock.MagicMock()
        self.manager.new_outgoing_connection.side_effect = self._new_outgoing
        self.handler = mock.MagicMock()
        self.handler.userDB.get_entry.return_value = mock.MagicMock(Language=0)
        self.handler.get_all_connections.return_value = {}
        self.handler.connection_manager = self.manager
        self.handler.get_MH.get_AXIP_fm_DB_MH.side_effect = lambda call: ADDR.get(call, ('', 0))
        self.ports = {pid: SimpleNamespace(port_id=pid, popt_handler=self.handler, connections={},
                                           delete_digi_conn=mock.Mock(), send_digi_frame=mock.Mock(),
                                           digi_count=mock.Mock()) for pid in (0, 1)}
        self.handler.port_manager.get_port_by_id.side_effect = self.ports.get

    def _new_outgoing(self, dest_call, own_call, via_calls=None, port_id=-1, axip_add=('', 0), exclusive=False,
                      is_service=False, stat_cfg_fallback='', **_kw):
        self.outgoing.append(dict(dest=dest_call, axip=tuple(axip_add), fallback=stat_cfg_fallback))
        frame = AX25Frame(dict(from_call_str=own_call, to_call_str=dest_call, via_calls=list(via_calls or []),
                               axip_add=tuple(axip_add)))
        frame.ctl_byte.SABMcByte()
        frame.encode_ax25frame()
        try:
            conn = ax25Connection.AX25Conn(frame, rx=False, port=self.ports[0], stat_cfg_fallback=stat_cfg_fallback)
        except ConnectionError:
            return False, f'no station config for {own_call}'
        return conn, 'ok'

    def _connect(self, digi_call, vias=None, **extra):
        frame = sabm(vias or [digi_call])
        conf = dict(ax25_conf=frame.get_frame_conf(), digi_call=digi_call, rx_port=self.ports[0], digi_ssid=0,
                    tx_port_rule='rx')
        conf.update(extra)
        digi = AX25DigiConnection(conf)
        digi.digi_rx_handle(frame)
        return digi


class TestB2NextHopAxip(_RealConnBase):
    def test_target_address_when_we_are_the_last_digi(self):
        digi = self._connect(STATION, digi_station=STATION)
        self.assertEqual(digi.get_state(), 2)
        self.assertEqual(self.outgoing[0]['axip'], ADDR[TARGET])
        self.assertEqual(digi._tx_conn.axip_add, ADDR[TARGET])

    def test_next_via_address_when_more_digis_follow(self):
        digi = self._connect(STATION, vias=[STATION, NEXT], digi_station=STATION)
        self.assertEqual(digi.get_state(), 2)
        self.assertEqual(self.outgoing[0]['axip'], ADDR[NEXT])

    def test_unknown_next_hop_leaves_it_to_the_manager(self):
        self.handler.get_MH.get_AXIP_fm_DB_MH.side_effect = lambda call: ('', 0)
        self._connect(STATION, digi_station=STATION)
        self.assertEqual(self.outgoing[0]['axip'], ('', 0))


class TestB3Channels(_RealConnBase):
    def test_both_sides_get_their_own_service_channel_without_error(self):
        manager = cm_mod.ConnectionManager.__new__(cm_mod.ConnectionManager)
        manager._popt_handler = SimpleNamespace(port_manager=SimpleNamespace(ax25_ports=self.ports))
        manager._gui = lambda: None
        manager.l4_sessions = {}
        # the real channel assignment, also for the SABM the caller's link handles in AX25Conn.__init__
        self.handler.connection_manager.insert_new_connection_PH.side_effect = manager.insert_new_connection_PH
        user = mock.MagicMock(ch_index=1)              # a normal QSO on channel 1
        self.ports[1].connections['user'] = user
        with mock.patch.object(cm_mod.logger, 'error') as error:
            digi = self._connect(STATION, digi_station=STATION)
            rx, tx = digi.get_rx_conn(), digi._tx_conn
            # as new_outgoing_connection: the onward link goes into its port and gets a service channel ...
            self.ports[0].connections[tx.uid] = tx
            manager.insert_new_connection_PH(tx, is_service=True)
            # ... then the caller's link (add_rx_conn_cron)
            self.ports[0].connections[rx.uid] = rx
            manager.insert_new_connection_PH(rx, is_service=True)
            channels = manager.get_all_connections()
        error.assert_not_called()
        self.assertGreaterEqual(min(rx.ch_index, tx.ch_index), cm_mod.SERVICE_CH_START)   # TESTBBS>AX25-11
        self.assertNotEqual(rx.ch_index, tx.ch_index)
        self.assertEqual(user.ch_index, 1)
        self.assertEqual(sorted(channels), sorted([1, rx.ch_index, tx.ch_index]))


class TestBMinimalConfig(_RealConnBase):
    stations = ()                       # the digi call has a digi_cfg entry, no station config

    def test_links_get_the_port_parameters(self):
        self.handler.userDB.get_entry.return_value = mock.MagicMock(Language=0, pac_len=0, max_pac=0)  # no overrides
        with mock.patch.object(ax25Connection.logger, 'info') as info:
            digi = self._connect(STATION, digi_station=STATION)
            self._connect(STATION, digi_station=STATION)
        self.assertEqual(digi.get_state(), 2)
        rx, tx = digi.get_rx_conn(), digi._tx_conn
        self.assertTrue(rx.stat_cfg_borrowed and tx.stat_cfg_borrowed)
        self.assertEqual((rx.parm_PacLen, rx.parm_MaxFrame), (111, 4))
        self.assertEqual(sum('no station config' in str(c) for c in info.call_args_list), 1)   # INFO once

    def test_call_with_ssid_finds_the_digi_without_ssid(self):
        digi = self._connect(f'{STATION}-5', digi_station=STATION)
        self.assertEqual(digi.get_state(), 2)

    def test_no_digi_entry_still_refused(self):
        with self.assertRaises(ConnectionError):
            self._connect('MD5ORF', digi_station='MD5ORF')


class TestB1StationCallWithSsid(unittest.TestCase):
    """ digi_cfg under 'MD2DIG-7' (station settings save the full call), the caller's path via MD2DIG-7 """

    def test_found_and_linked(self):
        with DigiSim(digi_ssid=7, digi_cfg=dict(managed_digi=True)) as sim:
            sim.cfg = {f'{DIGI}-7': sim.cfg[DIGI]}
            self.assertTrue(sim.run_until(lambda: sim.a_up() and sim.c_up(), max_s=60))
            self.assertEqual(sim.digi_entries(), 1)
            # the SSID of a station call is no port number: the rule 'ssid' sends on the receiving port
            self.assertTrue(all(m.startswith(('MD1AAA', 'MD3CCC')) for m in sim.mon('D1')))

    def test_l2_found(self):
        with DigiSim(digi_ssid=7, digi_cfg=dict(managed_digi=False)) as sim:
            sim.cfg = {f'{DIGI}-7': sim.cfg[DIGI]}
            self.assertTrue(sim.run_until(lambda: sim.a_up() and sim.c_up(), max_s=60))

    def test_station_call_order(self):
        from ax25.ax25_ports.ax25Port import AX25Port
        call = SimpleNamespace(call='MD2DIG', call_str='MD2DIG-7')
        conf = {'MD2DIG': {}, 'MD2DIG-7': {}}
        self.assertEqual(AX25Port._digi_station_of(conf, {}, call), 'MD2DIG-7')
        self.assertEqual(AX25Port._digi_station_of({'MD2DIG': {}}, {}, call), 'MD2DIG')
        self.assertEqual(AX25Port._digi_station_of({'MD9XXX': {}}, {'MD2DIG-7': 'MD9XXX'}, call), 'MD9XXX')
        self.assertEqual(AX25Port._digi_station_of({}, {}, call), '')


class TestA_SwitchL2ToL3(unittest.TestCase):
    def test_running_l2_link_goes_on(self):
        with DigiSim(digi_cfg=dict(managed_digi=False)) as sim:
            self.assertTrue(sim.run_until(lambda: sim.a_up() and sim.c_up(), max_s=60))
            sim.cfg[DIGI]['managed_digi'] = True
            sim.a.tx_raw += _data(300, 2)
            self.assertTrue(sim.run_until(lambda: len(sim.c.rx_data) >= 300, max_s=300))
            self.assertEqual(bytes(sim.c.rx_data[:300]), _data(300, 2))
            self.assertEqual((sim.digi_entries(), sim.d_conns()), (0, []))     # still repeated, no L3 entry

    def test_new_link_after_the_switch_is_l3(self):
        with DigiSim(digi_cfg=dict(managed_digi=False)) as sim:
            sim.cfg[DIGI]['managed_digi'] = True
            self.assertTrue(sim.run_until(lambda: sim.a_up() and sim.c_up(), max_s=60))
            self.assertEqual(sim.digi_entries(), 1)

    def test_default_cfg_is_managed(self):
        self.assertTrue(getNew_digi_cfg()['managed_digi'])


if __name__ == '__main__':
    unittest.main()
