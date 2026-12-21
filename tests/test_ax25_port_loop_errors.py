"""
PRIO 38 D1: an unexpected error in the receive path (e.g. the digi) must not end the port thread silently.
- port loop: RX and port task errors are logged and counted, the loop goes on; LOOP_ERROR_MAX errors in a
  row end the loop; port_tasker always closes the port and sets ende.
- digi M2: _state_3 deletes its entry on the port (before: popt_handler, AttributeError).
- digi M3: _check_txConn_state without TX side returns False (before: AttributeError on None).
- digi S9: a failing managed digi setup is logged, the frame is taken, no entry is left.
Ports and digis are built without the real core; calls are free inventions (MD<n>xxx).
"""
import cli  # noqa: F401  (import order: avoids circular imports)
import unittest
from types import SimpleNamespace
from unittest import mock

from ax25.ax25_ports import ax25Port as port_mod
from ax25.ax25_ports.ax25Port import AX25Port
from ax25.ax25_ports.ax25Port_Classes import RxBuf
from ax25.ax25_l3.ax25Digi import AX25DigiConnection


def make_loop_port(rx_fail=(), task_fail=(), rounds=10):
    port = AX25Port.__new__(AX25Port)
    port.port_id = 1
    port._loop_is_running = True
    port._TXD = 0.0
    n = {'round': 0, 'rx': 0}

    def rx():
        buf = RxBuf()
        buf.raw_data = b'frame'
        return buf

    def process(buf):
        n['rx'] += 1
        if n['round'] in rx_fail:
            raise ValueError('broken frame path')

    def task():
        if n['round'] in task_fail:
            raise KeyError('task')

    def sleep(_s):
        n['round'] += 1
        if n['round'] >= rounds:
            port._loop_is_running = False

    port._rx = rx
    port._process_rx_buf = process
    port._task_Port = task
    port._tx_handler = lambda: False
    return port, n, sleep


class TestPortLoopErrors(unittest.TestCase):
    def test_rx_and_task_errors_do_not_end_the_loop(self):
        port, n, sleep = make_loop_port(rx_fail=(1, 3), task_fail=(5,), rounds=10)
        with mock.patch.object(port_mod.time, 'sleep', sleep), mock.patch.object(port_mod, 'log_throttled'):
            port._port_loop()
        self.assertEqual(n['round'], 10)            # all rounds ran
        self.assertEqual(n['rx'], 10)
        self.assertEqual(port.loop_errors, 3)
        self.assertIn('task', port.loop_last_error)

    def test_errors_in_row_end_the_loop(self):
        port, n, sleep = make_loop_port(rx_fail=range(1000), rounds=1000)
        with mock.patch.object(port_mod.time, 'sleep', sleep), mock.patch.object(port_mod, 'log_throttled'), \
                mock.patch.object(port_mod, 'LOOP_ERROR_MAX', 5), mock.patch.object(port_mod, 'LOOP_ERROR_WINDOW_S', 0):
            port._port_loop()
        self.assertEqual(port.loop_errors, 5)
        self.assertEqual(n['rx'], 5)

    def test_errors_in_row_need_the_time_window(self):
        # R24a: 100 errors in a row took only 0.1-1 s - the row must also last LOOP_ERROR_WINDOW_S
        port, n, base_sleep = make_loop_port(rx_fail=range(1000), rounds=1000)
        clock = {'t': 1000.0}

        def sleep(s):
            clock['t'] += 0.125                 # exact in binary floating point
            base_sleep(s)
        with mock.patch.object(port_mod.time, 'sleep', sleep), mock.patch.object(port_mod, 'log_throttled'), \
                mock.patch.object(port_mod.time, 'monotonic', lambda: clock['t']), \
                mock.patch.object(port_mod, 'LOOP_ERROR_MAX', 5), mock.patch.object(port_mod, 'LOOP_ERROR_WINDOW_S', 2):
            port._port_loop()
        self.assertEqual(n['rx'], 17)               # 5 errors after 0.5 s, the loop goes on until 2 s

    def test_error_streak_resets(self):
        port, n, sleep = make_loop_port(rx_fail=(0, 1, 3, 4, 6, 7), rounds=9)
        with mock.patch.object(port_mod.time, 'sleep', sleep), mock.patch.object(port_mod, 'log_throttled'), \
                mock.patch.object(port_mod, 'LOOP_ERROR_MAX', 3), mock.patch.object(port_mod, 'LOOP_ERROR_WINDOW_S', 0):
            port._port_loop()
        self.assertEqual(n['round'], 9)

    def test_tasker_closes_the_port_on_any_loop_end(self):
        port = AX25Port.__new__(AX25Port)
        port.port_id = 1
        port.close = mock.Mock()
        port._port_loop = mock.Mock(side_effect=RuntimeError('loop'))
        port.port_tasker()
        port.close.assert_called_once()
        self.assertTrue(port.ende)
        self.assertIsNone(port.device)


def make_digi(rx_port=None, **extra):
    rx_port = rx_port or SimpleNamespace(popt_handler=object(), delete_digi_conn=mock.Mock())
    digi = AX25DigiConnection(dict(ax25_conf={'uid': 'MD1AAA:MD2BBB:MD1DIG'}, digi_call='MD1DIG',
                                   rx_port=rx_port, **extra))
    return digi, rx_port


class TestDigiErrorPaths(unittest.TestCase):
    def test_state_3_deletes_on_the_port(self):
        digi, rx_port = make_digi()
        digi._rx_conn_uid = 'other-uid'                 # _init_digi_conn replaces it by the connection uid
        digi._rx_conn = SimpleNamespace(l3_state_id=0, handle_rx=mock.Mock())
        digi._tx_conn = None
        digi._state_3(ax25_frame=object())
        rx_port.delete_digi_conn.assert_called_once_with('MD1AAA:MD2BBB:MD1DIG')

    def test_routing_digi_deletes_on_the_port(self):
        # DEV-NetRom (NETROM>AX25-6): routed digi instances (route=...) are removed the same way
        digi, rx_port = make_digi(route=dict(port_id=2, via_calls=['MD1DIG', 'MD4NBR'], axip=('', 0),
                                             dest_call='MD2BBB'))
        digi._rx_conn = SimpleNamespace(l3_state_id=0, handle_rx=mock.Mock())
        digi._tx_conn = SimpleNamespace(l3_state_id=0)
        digi._state_3(ax25_frame=object())
        digi._rx_conn.handle_rx.assert_called_once()
        rx_port.delete_digi_conn.assert_called_once_with('MD1AAA:MD2BBB:MD1DIG')

    def test_check_tx_state_without_tx_side(self):
        digi, _ = make_digi()
        digi._tx_conn = None
        self.assertFalse(digi._check_txConn_state())
        self.assertEqual(digi.get_state(), 0)


class _Call:
    def __init__(self, call_str):
        self.call_str = call_str
        self.call, _sep, ssid = call_str.partition('-')
        self.ssid = int(ssid or 0)


class TestManagedDigiSetupFails(unittest.TestCase):
    def test_setup_error_is_taken(self):
        port = AX25Port.__new__(AX25Port)
        port.port_id = 1
        port._logTag = 'Port 1: '
        port._digi_connections = {}
        port.connections = {}
        port._block_incoming_conn = 0
        uid = 'MD1AAA:MD2BBB:MD1DIG'
        frame = SimpleNamespace(
            via_calls=[_Call('MD1DIG')], ctl_byte=SimpleNamespace(flag='SABM'),
            from_call=SimpleNamespace(call='MD1AAA', call_str='MD1AAA'),
            get_frame_conf=lambda: {'uid': uid, 'via_calls_str_c_bit': [('MD1DIG', False)]},
            digi_check_and_encode=lambda call, h_bit_enc=False: True)

        class Broken:
            def __init__(self, cfg):
                pass

            def digi_rx_handle(self, ax25_frame):
                raise ConnectionError('no station config')

        cfg = {'MD1DIG': dict(digi_enabled=True, managed_digi=True)}
        with mock.patch.object(port_mod.POPT_CFG, 'get_digi_CFG', return_value=cfg), \
                mock.patch.object(port_mod.POPT_CFG, 'get_block_list_by_id', return_value={}), \
                mock.patch.object(port_mod, 'AX25DigiConnection', Broken):
            self.assertTrue(port._rx_managed_digi(frame))
        self.assertEqual(port._digi_connections, {})


if __name__ == '__main__':
    unittest.main()
