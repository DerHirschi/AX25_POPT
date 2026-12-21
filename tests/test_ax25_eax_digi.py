"""
PLAN_PROTOKOLL P3f: SABME (EAX.25) through PoPT digis. The routing digi (FlexNet path passing) and the
managed digi open their two links on SABME like on SABM; the onward link tries SABME too (eax_request),
falling back to SABM, so that EAX is not lost on a PoPT node. Each side keeps its own modulus.
"""
import unittest
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: F401  (import order: circular imports in PoPT)
from ax25.ax25_l3 import ax25Digi
from ax25.ax25_l3.eax_config import eax_peers_clear
from ax25.ax25_ports import ax25Port
from tests.test_ax25_l2_two_station_sim import Sim, SimConn


def _via(call, c_bit=False):
    return SimpleNamespace(call_str=call, c_bit=c_bit)


class TestRoutingDigiSabme(unittest.TestCase):
    """ like tests/test_l3_link_events.TestRoutingDigiFilter """

    def setUp(self):
        self.engine = SimpleNamespace(enabled=True, node_call='MD1NOD',
                                      digi_route=mock.Mock(return_value=dict(call='MD4DST', port_id=1,
                                                                             digis=['MD2NBR'], axip=('', 0))),
                                      l4_target=mock.Mock(return_value=''), l2_uplink_to_l4=mock.Mock())
        self.port = SimpleNamespace(
            _popt_handler=SimpleNamespace(get_routing_engine=lambda: self.engine),
            _digi_connections={}, connections={}, port_id=1, _block_incoming_conn=False, _logTag='test: ')
        self.port._routing_call_blocked = lambda *a, **kw: False
        self.port._routing_node_unconfigured = lambda *a: False      # node station missing: test_ax25_node_e2e_sim
        for name, value in (('get_digi_is_enabled', False), ('get_stationCalls_fm_port', [])):
            patcher = mock.patch.object(ax25Port.POPT_CFG, name, return_value=value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def _rx(self, flag):
        frame = SimpleNamespace(
            via_calls=[_via('MD1NOD')], addr_uid='X', ctl_byte=SimpleNamespace(flag=flag),
            to_call=SimpleNamespace(call_str='MD4DST'), from_call=SimpleNamespace(call_str='MD9USR', call='MD9USR'),
            get_frame_conf=lambda: {}, digi_check_and_encode=lambda call, h_bit_enc: True)
        made = mock.Mock()
        with mock.patch.object(ax25Port, 'AX25DigiConnection', made):
            ok = ax25Port.AX25Port._rx_routing_digi(self.port, frame)
        return ok, made

    def test_sabme_opens_a_routed_digi(self):
        ok, made = self._rx('SABME')
        self.assertTrue(ok)
        made.assert_called_once()
        made.return_value.digi_rx_handle.assert_called_once()
        self.engine.digi_route.assert_called_once_with('MD4DST')

    def test_other_frames_still_do_not(self):
        for flag in ('I', 'UA', 'DM'):
            with self.subTest(flag=flag):
                ok, made = self._rx(flag)
                self.assertFalse(ok)
                made.assert_not_called()


class TestDigiConnectionSabme(unittest.TestCase):
    """ AX25DigiConnection: state 1 starts the digi on SABME, the onward link gets eax_request """

    def _digi(self):
        digi = ax25Digi.AX25DigiConnection.__new__(ax25Digi.AX25DigiConnection)
        digi._tx_conn_uid = ''
        digi._state = 1
        digi.started = []
        digi._init_digi_conn = lambda frame: digi.started.append(frame.ctl_byte.flag)
        return digi

    def test_state_1(self):
        for flag, started in (('SABM', ['SABM']), ('SABME', ['SABME']), ('I', [])):
            with self.subTest(flag=flag):
                digi = self._digi()
                digi._state_1_rx(SimpleNamespace(ctl_byte=SimpleNamespace(flag=flag)))
                self.assertEqual(digi.started, started)


class TestEaxRequest(unittest.TestCase):
    """ onward link of a digi: eax_request makes 'accept' call like 'try' (fallback to SABM) """

    def setUp(self):
        eax_peers_clear()
        self.addCleanup(eax_peers_clear)          # a fallback records MD2BBB as 2.0 station

    def _conn(self, mode='accept', request=True):
        conn = SimConn('MD1AAA', 'MD2BBB', incoming=False)
        conn._port_cfg['parm_eax_mode'] = mode
        conn.eax_request = request
        return conn

    def test_request_tries_sabme(self):
        with Sim(with_b=False):
            conn = self._conn()
            conn.send_connect()
            self.assertTrue(conn._eax_sent)
            self.assertTrue(conn.eax_fall_back('DM'))
            conn.send_connect()
            self.assertFalse(conn._eax_sent)

    def test_without_request_sabm(self):
        with Sim(with_b=False):
            conn = self._conn(request=False)
            conn.send_connect()
            self.assertFalse(conn._eax_sent)

    def test_port_off_wins(self):
        with Sim(with_b=False):
            conn = self._conn(mode='off')
            conn.send_connect()
            self.assertFalse(conn._eax_sent)


if __name__ == '__main__':
    unittest.main()
