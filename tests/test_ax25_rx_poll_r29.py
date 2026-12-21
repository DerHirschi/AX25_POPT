"""
R29 (TESTBBS R28 Gegenlauf, cause A): the driver read blocked the port loop. The loop runs _rx() -> processing
-> TX once the RX wait (parm_TXD) has run out. KISS TCP, AGWPE TCP and the kernel socket waited up to 0.2 s in
recv, KISS serial up to 0.4 s in read: a frame that became due meanwhile went out up to 0.2/0.4 s late (answers to
TNN's polls 203 ms after the RX wait). Now a read blocks at most RX_POLL_S (0.02 s). A read without data is no
device error (X3b restart unchanged); the connect and send timeouts of the sockets stay.
Real drivers against the device fakes of tests/device_fakes.py (no hardware, no radio).
"""
import logging
import os
import threading
import time
import unittest
from unittest import mock

import cli  # noqa: F401  (import order: avoids circular imports)
from ax25.ax25_ports import ax25Port as port_mod
from ax25.ax25_ports import ax25Port_AX25Kernel as kernel_mod
from ax25.ax25_ports import ax25Port_KISS as kiss_mod
from ax25.ax25_ports import ax25Port_6PACK as sixpack_mod
from ax25.ax25_ports.ax25Port import RX_POLL_S
from ax25.ax25_ports.ax25Port_AGWPE_TCP import AGWPE_TCP
from ax25.ax25_ports.ax25Port_AX25Kernel import AX25KernelDEV
from ax25.ax25_ports.ax25Port_Classes import DEVICE_RUNNING
from ax25.ax25_ports.ax25Port_KISS import KissTCP, KISSSerial
from device_fakes import (FakeKissTnc, FakeAgwpe, PtySerial, FakeRawSocket, make_port, port_cfg, drain_rx,
                          ui_frame_bytes, wait_for)
from test_device_ports_g0 import kernel_socket_module

FRAME = ui_frame_bytes('MD1ABC', 'MD2XYZ', b'r29')
HAS_PTY = hasattr(os, 'openpty')
MAX_IDLE_READ_S = 0.1       # old: 0.2 (TCP) / 0.4 (serial) per read without data; new: RX_POLL_S plus load


def setUpModule():
    logging.disable(logging.CRITICAL)


def tearDownModule():
    logging.disable(logging.NOTSET)


def slowest_idle_read(port, reads=5) -> float:
    worst = 0.0
    for _ in range(reads):
        t0 = time.monotonic()
        buf = port._rx()
        worst = max(worst, time.monotonic() - t0)
        assert buf is None or not getattr(buf, 'raw_data', None), 'no data expected'
    return worst


class TestConstant(unittest.TestCase):
    def test_rx_poll_is_short(self):
        self.assertLessEqual(RX_POLL_S, 0.05)
        self.assertEqual(sixpack_mod.SIXPACK_READ_TIMEOUT, RX_POLL_S)


class _TcpCase(unittest.TestCase):
    def kiss(self):
        tnc = FakeKissTnc(40)
        self.addCleanup(tnc.close)
        port = make_port(KissTCP, port_cfg(7, 'KISSTCP', tnc.address))
        self.addCleanup(port.close_device)
        self.assertTrue(tnc.wait_client())
        return tnc, port

    def agwpe(self):
        srv = FakeAgwpe(60)
        self.addCleanup(srv.close)
        port = make_port(AGWPE_TCP, port_cfg(8, 'AGWPE-TCP', srv.address))
        self.addCleanup(port.close_device)
        self.assertTrue(srv.wait_client())
        return srv, port


class TestIdleRead(_TcpCase):
    def test_kiss_tcp(self):
        tnc, port = self.kiss()
        self.assertLess(slowest_idle_read(port), MAX_IDLE_READ_S)
        tnc.hear(FRAME)
        self.assertEqual(drain_rx(port), [FRAME])           # data is still read

    def test_kiss_tcp_waits_rx_poll(self):
        tnc, port = self.kiss()
        with mock.patch.object(port_mod.select, 'select', wraps=port_mod.select.select) as sel:
            port._rx()
        self.assertEqual(sel.call_args[0][3], RX_POLL_S)
        self.assertGreaterEqual(port.device.gettimeout(), 0.1)  # send/connect timeout unchanged

    def test_agwpe_tcp(self):
        srv, port = self.agwpe()
        drain_rx(port, timeout=0.3, want=99)                  # answers to R/G/k
        self.assertLess(slowest_idle_read(port), MAX_IDLE_READ_S)

    @unittest.skipUnless(HAS_PTY, 'PTY needed (Linux/macOS)')
    def test_kiss_serial(self):
        pty = PtySerial()
        self.addCleanup(pty.close)
        with mock.patch.object(kiss_mod.time, 'sleep'):      # init waits 1 s for the TNC banner
            port = make_port(KISSSerial, port_cfg(7, 'KISSSER', (pty.path, 9600)))
        self.addCleanup(port.close_device)
        self.assertEqual(port.device.timeout, RX_POLL_S)
        pty.read_all(0.1)
        self.assertLess(slowest_idle_read(port), MAX_IDLE_READ_S)
        pty.hear(FRAME)
        self.assertEqual(drain_rx(port), [FRAME])

    def test_kernel_socket(self):
        FakeRawSocket.instances.clear()
        with mock.patch.object(kernel_mod, 'socket', kernel_socket_module()):
            port = make_port(AX25KernelDEV, port_cfg(7, 'AX25KERNEL', ('ax0', 0)))
        self.addCleanup(port.close_device)
        self.assertEqual(FakeRawSocket.instances[-1].timeout, RX_POLL_S)


class TestLoop(_TcpCase):
    """ the real port loop in a thread """

    def setUp(self):
        patcher = mock.patch.object(port_mod, 'RECONNECT_BACKOFF_S', (0.05,))
        patcher.start()
        self.addCleanup(patcher.stop)

    def start(self, port):
        thread = threading.Thread(target=port.port_tasker, daemon=True)
        thread.start()

        def stop():
            port.close()
            thread.join(3)
        self.addCleanup(stop)

    def test_tx_follows_the_rx_wait_at_once(self):
        """ the case of TESTBBS R28: a frame due during an idle read goes out right after the wait """
        tnc, port = self.kiss()
        calls = []
        tx_handler = port._tx_handler

        def tx_spy():
            calls.append(time.monotonic())
            return tx_handler()
        port._tx_handler = tx_spy
        self.start(port)
        late = []
        for _ in range(5):
            time.sleep(0.03)
            due = time.monotonic() + 0.05
            port._TXD = due
            calls.clear()
            self.assertTrue(wait_for(lambda: calls and calls[-1] >= due, 2))
            late.append(min(t for t in calls if t >= due) - due)
        self.assertLess(max(late), MAX_IDLE_READ_S, late)

    def _idle_then_restart(self, server, port):
        self.start(port)
        time.sleep(0.5)                                      # ~25 reads without data
        self.assertEqual(port.device_state, DEVICE_RUNNING)
        self.assertFalse(port._device_lost)
        self.assertEqual(getattr(port, 'loop_errors', 0), 0)
        old = port.device
        server.close_client()                                # a real loss is still seen ...
        self.assertTrue(server.wait_client(count=2))         # ... and the device restarts (X3b)
        self.assertTrue(wait_for(lambda: port.device_state == DEVICE_RUNNING and port.device is not old, 3))
        self.assertEqual(port.device_status()['retries'], 1)

    def test_idle_is_no_device_error_kiss_tcp(self):
        tnc, port = self.kiss()
        self._idle_then_restart(tnc, port)
        received = []
        port._process_rx_buf = lambda buf: received.append(bytes(buf.raw_data))
        tnc.hear(FRAME)
        self.assertTrue(wait_for(lambda: received))
        self.assertEqual(received, [FRAME])

    def test_idle_is_no_device_error_agwpe(self):
        srv, port = self.agwpe()
        self._idle_then_restart(srv, port)


if __name__ == '__main__':
    unittest.main()
