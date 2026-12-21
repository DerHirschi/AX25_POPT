"""
U2c (DIREWOLF>TNC-5), device ports in long operation:
* B1: the device is not there when PoPT starts (e.g. Direwolf after a VM boot). With parm_dev_reconnect the
  port starts in the backoff (DEVICE_RECONNECTING), PortManager keeps it, the port thread opens the device when
  it comes. Nothing is sent and nothing piles up meanwhile; closing the port or PoPT ends the backoff at once.
  Without parm_dev_reconnect the port does not run (as before).
* B2: 'no KISS frame' is logged throttled, the bytes only at DEBUG.
* B4: the INIT lines of the drivers are DEBUG while restarting.
Real port classes against the device fakes (tests/device_fakes.py); backoff shortened to 0.05 s except in the
long test (POPT_LONG_TESTS=1: the server comes 30 s after the start, real backoff with cap 5 s).
"""
import logging
import os
import threading
import time
import unittest
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: F401  (import order: avoids circular imports)
from ax25.ax25_l2 import ax25Kiss as kiss_mod
from ax25.ax25_l2.ax25Kiss import Kiss
from ax25.ax25_ports import ax25Port as port_mod
from ax25.ax25_ports import ax25Port_AX25Kernel as kernel_mod
from ax25.ax25_ports.ax25Port_AGWPE_TCP import AGWPE_TCP
from ax25.ax25_ports.ax25Port_AX25Kernel import AX25KernelDEV
from ax25.ax25_ports.ax25Port_Classes import DEVICE_RUNNING, DEVICE_RECONNECTING, DEVICE_CLOSED
from ax25.ax25_ports.ax25Port_KISS import KissTCP, KISSSerial
from core import port_manager as pm_mod
from core.port_manager import PortManager
from device_fakes import FakeKissTnc, FakeAgwpe, make_port, port_cfg, tx_frame, ui_frame_bytes, wait_for
from gui.settings.port_settings import model as pset_model

FRAME = ui_frame_bytes('MD1ABC', 'MD2XYZ', b'u2c test')
LONG = os.environ.get('POPT_LONG_TESTS') == '1'


def setUpModule():
    logging.disable(logging.CRITICAL)


def tearDownModule():
    logging.disable(logging.NOTSET)


def free_address(fake_cls, n_from):
    """ an address where nothing listens now, and a factory for the server that comes later on it """
    probe = fake_cls(n_from)
    address = probe.address
    probe.close()
    return address


class _Case(unittest.TestCase):
    backoff = (0.05,)

    def setUp(self):
        if self.backoff is not None:
            patcher = mock.patch.object(port_mod, 'RECONNECT_BACKOFF_S', self.backoff)
            patcher.start()
            self.addCleanup(patcher.stop)

    def start(self, port):
        thread = threading.Thread(target=port.port_tasker, daemon=True)
        thread.start()
        self.addCleanup(self._stop, port, thread)
        return thread

    @staticmethod
    def _stop(port, thread):
        port.close()
        thread.join(3)

    def later_server(self, fake_cls, n_from, address):
        server = fake_cls(n_from)
        self.addCleanup(server.close)
        if server.address != address:
            self.skipTest('test port taken meanwhile')
        return server


class TestStartBackoff(_Case):
    def test_kiss_tcp_server_comes_later(self):
        """ B1: Direwolf/the fake server is not there at the start; the port runs as soon as it comes """
        address = free_address(FakeKissTnc, 40)
        port = make_port(KissTCP, port_cfg(7, 'KISSTCP', address))
        self.assertEqual(port.device_state, DEVICE_RECONNECTING)
        self.assertTrue(port._loop_is_running)
        self.assertIsNone(port.device)
        self.assertIn('start:', port.device_error)
        self.start(port)
        self.assertTrue(wait_for(lambda: port.device_retries >= 3, 3))     # tries on and on
        self.assertEqual(port.device_state, DEVICE_RECONNECTING)
        tnc = self.later_server(FakeKissTnc, 40, address)
        self.assertTrue(wait_for(lambda: port.device_state == DEVICE_RUNNING, 3))
        self.assertTrue(tnc.wait_client())

    def test_counterprobe_no_reconnect(self):
        """ parm_dev_reconnect off: as before, the port does not run and never connects """
        address = free_address(FakeKissTnc, 60)
        port = make_port(KissTCP, port_cfg(7, 'KISSTCP', address, parm_dev_reconnect=False))
        self.assertFalse(port._loop_is_running)
        self.assertEqual(port.device_state, DEVICE_CLOSED)
        thread = self.start(port)
        thread.join(1)
        self.assertFalse(thread.is_alive())
        tnc = self.later_server(FakeKissTnc, 60, address)
        time.sleep(0.3)
        self.assertEqual(tnc.accepted, 0)

    def test_close_ends_backoff_at_once(self):
        """ switching the port off / PoPT ends: the backoff ends at once, the thread ends (no leak) """
        address = free_address(FakeKissTnc, 80)
        with mock.patch.object(port_mod, 'RECONNECT_BACKOFF_S', (30,)):
            port = make_port(KissTCP, port_cfg(7, 'KISSTCP', address))
            thread = threading.Thread(target=port.port_tasker, daemon=True)
            thread.start()
            self.assertTrue(wait_for(lambda: getattr(port, 'device_next_try', 0) > 0, 2))
            t0 = time.monotonic()
            port.close()
            thread.join(3)
        self.assertFalse(thread.is_alive())
        self.assertLess(time.monotonic() - t0, 2)
        self.assertTrue(port.ende)

    def test_close_before_the_thread_starts(self):
        address = free_address(FakeKissTnc, 100)
        port = make_port(KissTCP, port_cfg(7, 'KISSTCP', address))
        port.close()                             # e.g. reinit right after the start
        thread = threading.Thread(target=port.port_tasker, daemon=True)
        thread.start()
        thread.join(2)
        self.assertFalse(thread.is_alive())

    def test_nothing_sent_nothing_piles_up(self):
        address = free_address(FakeKissTnc, 120)
        port = make_port(KissTCP, port_cfg(7, 'KISSTCP', address))
        sent = []
        port._tx_device = lambda frame, tnc_channel=0: sent.append(frame)
        port.tx_out(tx_frame(FRAME))
        self.assertEqual(sent, [])
        for _ in range(500):                     # e.g. beacons for days
            port._unProto_buf.buffer_write(tx_frame(FRAME))
            port._digi_buf.buffer_write(tx_frame(FRAME))
        echo = SimpleNamespace(tx_buff=[tx_frame(FRAME)] * 50)
        port._popt_handler.port_manager.rx_echo[7] = echo
        port._backoff_tick()
        self.assertTrue(port._unProto_buf.is_empty and port._digi_buf.is_empty)
        self.assertEqual(echo.tx_buff, [])

    def test_all_device_drivers(self):
        """ KISS serial, AGWPE, AX25 kernel start in the backoff too """
        agw = free_address(FakeAgwpe, 140)
        port = make_port(AGWPE_TCP, port_cfg(8, 'AGWPE-TCP', agw))
        self.assertEqual(port.device_state, DEVICE_RECONNECTING)
        port = make_port(KISSSerial, port_cfg(9, 'KISSSER', ('/dev/nonexistent-popt-u2c', 9600)))
        self.assertEqual(port.device_state, DEVICE_RECONNECTING)
        sock_mod = SimpleNamespace(socket=mock.Mock(side_effect=PermissionError(1, 'Operation not permitted')),
                                   AF_PACKET=17, SOCK_RAW=3, htons=lambda v: v, timeout=OSError)
        with mock.patch.object(kernel_mod, 'socket', sock_mod):
            port = make_port(AX25KernelDEV, port_cfg(10, 'AX25KERNEL', ('ax9', 0)))
        self.assertEqual(port.device_state, DEVICE_RECONNECTING)


@unittest.skipUnless(LONG, 'long test: POPT_LONG_TESTS=1 (about 35 s)')
class TestServer30sLater(_Case):
    backoff = None                              # the real backoff 1-2-5-10-30 s, cap 5 s

    def test_direwolf_30s_after_start(self):
        address = free_address(FakeKissTnc, 160)
        port = make_port(KissTCP, port_cfg(7, 'KISSTCP', address, parm_dev_backoff_max=5))
        self.start(port)
        time.sleep(30)
        self.assertEqual(port.device_state, DEVICE_RECONNECTING)
        tnc = self.later_server(FakeKissTnc, 160, address)
        self.assertTrue(wait_for(lambda: port.device_state == DEVICE_RUNNING, 7))
        self.assertTrue(tnc.wait_client())


class FakeDevice:
    """ AX25DeviceTAB entry: a port whose first open failed """
    def __init__(self, port_id, handler, state=DEVICE_RECONNECTING):
        self.port_id = port_id
        self.device_is_running = False
        self.device_state = state
        self.device_error = 'start: refused'
        self.closed = False

    def is_multi_ch_slave(self):
        return False

    def port_tasker(self):
        pass

    def close(self):
        self.closed = True


class TestPortManagerKeeps(unittest.TestCase):
    def manager(self, state):
        pm = PortManager.__new__(PortManager)
        msgs = []
        pm._popt_handler = SimpleNamespace(api=SimpleNamespace(sysmsg_to_gui=msgs.append),
                                           pipe_manager=mock.Mock())
        pm._thread_manager = SimpleNamespace(add_thread=lambda th: True)
        pm.ax25_ports, pm.rx_echo, pm._lent, pm._closing = {}, {}, {}, False
        pm._regroup = lambda: None
        made = []
        cls = lambda port_id, handler: made.append(FakeDevice(port_id, handler, state)) or made[-1]
        for target, name, kw in ((pm_mod, 'AX25DeviceTAB', {'new': {'KISSTCP': cls}}),
                                 (pm_mod.POPT_CFG, 'get_port_CFG_fm_id',
                                  {'return_value': {'parm_PortTyp': 'KISSTCP'}}),
                                 (pm_mod, 'apply_links', {'new': lambda *a: None})):
            patcher = mock.patch.object(target, name, **kw)
            patcher.start()
            self.addCleanup(patcher.stop)
        return pm, msgs, made

    def test_reconnecting_port_is_kept(self):
        pm, msgs, made = self.manager(DEVICE_RECONNECTING)
        self.assertTrue(pm.init_port(3))
        self.assertIs(pm.ax25_ports[3], made[0])
        self.assertFalse(made[0].closed)
        self.assertTrue(any('3' in m for m in msgs))

    def test_counterprobe_failed_port_dropped(self):
        pm, _msgs, made = self.manager('')
        self.assertFalse(pm.init_port(3))
        self.assertNotIn(3, pm.ax25_ports)
        self.assertTrue(made[0].closed)


class TestGuiState(unittest.TestCase):
    def test_header_shows_connecting(self):
        port = SimpleNamespace(device_is_running=False, device_state=DEVICE_RECONNECTING,
                               device_status=lambda: {'retries': 4})
        self.assertEqual(pset_model.port_state(port), ('wait', 't2e_dev_state_reconnecting'))
        self.assertEqual(pset_model.port_state_args(port), (5,))
        port = SimpleNamespace(device_is_running=False, device_state=DEVICE_CLOSED)
        self.assertEqual(pset_model.port_state(port), ('down', 'pset_state_not_running'))
        self.assertEqual(pset_model.port_state_args(port), ())

    def test_texts(self):
        from fnc.str_fnc import get_strTab
        for key in ('t2e_dev_start_wait', 't2e_dev_state_reconnecting'):
            texts = [get_strTab(key, lang) for lang in range(11)]
            self.assertTrue(all(texts), key)
            self.assertGreater(len(set(texts)), 8, key)
            self.assertTrue(all(t.count('{}') == 1 for t in texts), key)


class TestLogs(unittest.TestCase):
    def test_no_kiss_frame_throttled(self):
        """ B2: one WARNING (throttled), the bytes only at DEBUG """
        kiss = Kiss({'parm_kiss_is_on': True})
        with mock.patch.object(kiss_mod, 'logger') as log:
            for _ in range(20):
                self.assertTrue(kiss.unknown_kiss_frame(b'\r\ncmd:'))
        warnings = [c for c in log.log.call_args_list if c.args[0] == logging.WARNING]
        self.assertEqual(len(warnings), 1)
        self.assertNotIn('cmd:', warnings[0].args[1])
        log.warning.assert_not_called()
        self.assertEqual(log.debug.call_count, 20)

    def test_init_line_debug_while_restarting(self):
        """ B4 """
        port = SimpleNamespace(_reopening=False)
        with mock.patch('ax25.ax25_ports.device_reopen.logger') as log:
            from ax25.ax25_ports.device_reopen import DeviceReopenMixin
            DeviceReopenMixin._init_log(port, 'KISS TCP INIT')
            port._reopening = True
            DeviceReopenMixin._init_log(port, 'KISS TCP INIT')
        self.assertEqual((log.info.call_count, log.debug.call_count), (1, 1))


if __name__ == '__main__':
    unittest.main()
