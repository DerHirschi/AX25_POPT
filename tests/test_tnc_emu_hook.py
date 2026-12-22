"""DEV-TNC T4: app binding hook in AX25Conn / AX25Port for the TNC2 emulator (B-0188, B-0191, B-0198)."""
import unittest
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: F401  import order (circular imports in PoPT)
from ax25.ax25_l3.ax25Connection import AX25Conn
from ax25.ax25_ports.ax25Port import AX25Port
from ax25.ax25_ports.tnc_emu import core_adapter
from ax25.ax25_util.pipe_endpoint import ConnPipeEndpoint
from cfg.constant import CLI_TYP_TNC


class Binder:
    def __init__(self):
        self.rx = []

    def on_rx(self, conn, data):
        self.rx.append(data)

    def on_event(self, conn, kind, info=None):
        pass


def bare_conn():
    """ AX25Conn without __init__: only what the hook paths read. """
    conn = AX25Conn.__new__(AX25Conn)
    conn.uid = 'MD2XYZ:MD1ABC'
    conn.rx_byte_count = conn.rx_pack_count = 0
    conn.l3_link = None
    conn._incoming_conn = True
    conn._rx_pid = 0xF0
    conn.is_link = False
    # conn.pipe is a read-only property since R40 (MUSS-3): None while no pipe endpoint is bound as app_bind
    conn.ft_obj = None
    conn.ft_queue = []
    conn.cli_type = ''
    conn.cli = SimpleNamespace(service_cli=False, cli_exec=mock.Mock(), cli_cron=mock.Mock())
    conn.cli_remote = True
    conn.parm_N2 = 20
    conn.parm_MaxFrame = 3
    conn.parm_MaxFrameAuto = True
    conn.IRTT = 100
    conn._parm_T2 = 1.0
    conn._parm_T3 = 180
    return conn


class TestConnHook(unittest.TestCase):
    def test_class_default(self):
        self.assertIsNone(bare_conn().app_bind)

    def test_rx_goes_only_to_app(self):
        conn = bare_conn()
        binder = Binder()
        self.assertTrue(conn.set_app_bind(binder))
        with mock.patch.object(AX25Conn, '_ft_check_incoming_ft') as ft, \
                mock.patch.object(AX25Conn, '_bbsFwd_rx', return_value=False):
            conn._process_recv_data(bytearray(b'#BIN#123\r'))
        self.assertEqual(binder.rx, [b'#BIN#123\r'])
        ft.assert_not_called()
        conn.cli.cli_exec.assert_not_called()

    def test_bound_link_not_taken_by_autorouting(self):
        """ review R19f TNC-S1: PID 0xCF on a bound link goes to the app, not to the routing engine """
        conn = bare_conn()
        binder = Binder()
        conn.set_app_bind(binder)
        conn._rx_pid = 0xCF
        with mock.patch.object(AX25Conn, '_claim_auto_link') as claim, \
                mock.patch.object(AX25Conn, '_l3_rx') as l3_rx:
            conn._process_recv_data(bytearray(b'\xffMD2XYZ'))
        claim.assert_not_called()
        l3_rx.assert_not_called()
        self.assertIsNone(conn.l3_link)
        self.assertEqual(binder.rx, [b'\xffMD2XYZ'])

    def test_no_cli_and_no_ft_while_bound(self):
        conn = bare_conn()
        conn.set_app_bind(Binder())
        self.assertFalse(conn.exec_cli(b'x'))
        self.assertFalse(conn._cron_cli())
        conn.ft_queue = ['job']
        self.assertFalse(conn._ft_queue_handling())
        self.assertIsNone(conn.ft_obj)

    def test_only_one_binding(self):
        for attr, value in (('ft_obj', object()), ('l3_link', object())):
            conn = bare_conn()
            setattr(conn, attr, value)
            self.assertFalse(conn.set_app_bind(Binder()), attr)
            self.assertIsNone(conn.app_bind)

    def test_no_binding_over_a_pipe(self):
        # since R40 (MUSS-3) a pipe is the pipe endpoint bound as app_bind; conn.pipe only reads it
        conn = bare_conn()
        endpoint = ConnPipeEndpoint.__new__(ConnPipeEndpoint)
        conn.app_bind = endpoint
        self.assertIs(conn.pipe, endpoint)
        self.assertFalse(conn.set_app_bind(Binder()))
        self.assertIs(conn.app_bind, endpoint)

    def test_rx_errors_stay_in_hook(self):
        conn = bare_conn()
        broken = Binder()
        broken.on_rx = mock.Mock(side_effect=RuntimeError('boom'))
        conn.set_app_bind(broken)
        conn._app_bind_rx(b'x')        # logged, not raised

    def test_service_channel(self):
        conn = bare_conn()
        self.assertFalse(conn._is_service_connection)
        conn.cli_type = CLI_TYP_TNC
        self.assertTrue(conn._is_service_connection)

    def test_app_params(self):
        conn = bare_conn()
        conn.app_params(n2=5, maxframe=9, irtt_ms=10, t2_s=1.5, t3_s=0)
        self.assertEqual((conn.parm_N2, conn.parm_MaxFrame, conn.parm_MaxFrameAuto, conn.IRTT,
                          conn._parm_T2, conn._parm_T3), (5, 7, False, 50.0, 1.5, 1.0))


class FakeFrame:
    def __init__(self):
        self.to_call = SimpleNamespace(call_str='MD1ABC', call='MD1ABC')
        self.from_call = SimpleNamespace(call_str='MD2XYZ', call='MD2XYZ')
        self.via_calls = [SimpleNamespace(call_str='MD3DIG')]
        self.addr_uid = 'MD2XYZ:MD1ABC:MD3DIG'

    def get_frame_conf(self):
        return {}


class TestPortHook(unittest.TestCase):
    def port(self):
        port = AX25Port.__new__(AX25Port)
        port.port_id = 1
        port.connections = {}
        port._block_incoming_conn = 0
        port._popt_handler = SimpleNamespace(get_gui=lambda: None)
        port.send_DM_frame = mock.Mock()
        port._routing_alias_target = lambda frame: ''
        return port

    def patches(self, cli_type):
        cfg = mock.patch('ax25.ax25_ports.ax25Port.POPT_CFG')
        mocked = cfg.start()
        self.addCleanup(cfg.stop)
        mocked.get_stationCalls_fm_port.return_value = ['MD1ABC']
        mocked.get_block_list_by_id.return_value = {}
        mocked.get_stat_CFG_fm_call.return_value = {'stat_parm_cli': cli_type}
        conn = mock.patch('ax25.ax25_ports.ax25Port.AX25Conn')
        self.conn_cls = conn.start()
        self.addCleanup(conn.stop)

    def test_tnc_station_refused_with_dm(self):
        self.patches(CLI_TYP_TNC)
        port = self.port()
        with mock.patch.object(core_adapter, 'claim_incoming', return_value=None) as claim:
            self.assertTrue(port._rx_new_conn_handler(FakeFrame()))
        claim.assert_called_once_with(1, 'MD1ABC', 'MD2XYZ', ['MD3DIG'])
        port.send_DM_frame.assert_called_once()
        self.conn_cls.assert_not_called()

    def test_tnc_station_claimed_and_attached(self):
        self.patches(CLI_TYP_TNC)
        port = self.port()
        binder = mock.Mock()
        with mock.patch.object(core_adapter, 'claim_incoming', return_value=binder):
            self.assertTrue(port._rx_new_conn_handler(FakeFrame()))
        binder.attach.assert_called_once_with(port.connections['MD2XYZ:MD1ABC:MD3DIG'])
        port.send_DM_frame.assert_not_called()

    def test_attach_refused_gives_channel_back(self):
        """ review R19f TNC-S2 """
        self.patches(CLI_TYP_TNC)
        port = self.port()
        binder = mock.Mock()
        binder.attach.return_value = False
        with mock.patch.object(core_adapter, 'claim_incoming', return_value=binder):
            self.assertTrue(port._rx_new_conn_handler(FakeFrame()))
        binder.attach_failed.assert_called_once_with()
        port.connections['MD2XYZ:MD1ABC:MD3DIG'].conn_disco.assert_called_once_with()

    def test_constructor_error_gives_channel_back(self):
        self.patches(CLI_TYP_TNC)
        self.conn_cls.side_effect = ConnectionError('x')
        port = self.port()
        binder = mock.Mock()
        with mock.patch.object(core_adapter, 'claim_incoming', return_value=binder):
            self.assertFalse(port._rx_new_conn_handler(FakeFrame()))
        binder.attach_failed.assert_called_once_with()
        binder.attach.assert_not_called()

    def test_other_station_untouched(self):
        self.patches('NODE')
        port = self.port()
        with mock.patch.object(core_adapter, 'claim_incoming') as claim:
            self.assertTrue(port._rx_new_conn_handler(FakeFrame()))
        claim.assert_not_called()
        self.conn_cls.assert_called_once()


if __name__ == '__main__':
    unittest.main()
