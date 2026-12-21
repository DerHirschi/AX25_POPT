"""
PRIO 39 G0: test setup for the device ports, and characterization of today's behaviour.

TestHarness*:   the real port classes against the fakes of tests/device_fakes.py (no hardware): connect,
                parameters, send, receive. These stay green through G1-G5.
TestToday*:     what the ports do TODAY in the findings of DEV-TNC/berichte/BERICHT_GERAETEPORTS.md
                (M2-M5, S1). Each test names the step that changes it; that step turns the assertion
                round (the test then documents the fix).
"""
import logging
import os
import socket
import sys
import unittest
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: F401  (import order: avoids circular imports)
from ax25.ax25_l2.ax25Kiss import Kiss
from ax25.ax25_ports import ax25Port_AX25Kernel as kernel_mod
from ax25.ax25_ports import ax25Port_KISS as kiss_mod
from ax25.ax25_ports.ax25Port_AGWPE_TCP import AGWPE_TCP
from ax25.ax25_ports.ax25Port_AX25Kernel import AX25KernelDEV
from ax25.ax25_ports.ax25Port_KISS import KissTCP, KISSSerial

from device_fakes import (FakeKissTnc, FakeAgwpe, PtySerial, FakeRawSocket, make_port, port_cfg, drain_rx,
                          tx_frame, ui_frame_bytes, wait_for)

HAS_PTY = hasattr(os, 'openpty') and sys.platform != 'win32'
FRAME = ui_frame_bytes('MD1ABC', 'MD2XYZ', b'g0 test')


def setUpModule():
    logging.disable(logging.CRITICAL)


def tearDownModule():
    logging.disable(logging.NOTSET)


def kernel_socket_module(**fake_kwargs):
    """ the 'socket' name inside ax25Port_AX25Kernel: AF_PACKET socket -> FakeRawSocket """
    return SimpleNamespace(socket=lambda *a, **k: FakeRawSocket(*a, **fake_kwargs), AF_PACKET=17, SOCK_RAW=3,
                           htons=socket.htons, timeout=socket.timeout)


# ================================================================== harness
class TestHarnessKissTcp(unittest.TestCase):
    def setUp(self):
        self.tnc = FakeKissTnc(0)
        self.addCleanup(self.tnc.close)
        self.port = make_port(KissTCP, port_cfg(7, 'KISSTCP', self.tnc.address))
        self.addCleanup(self.port.close_device)

    def test_connects_and_sends_parameters(self):
        self.assertTrue(self.port.device_is_running)
        self.assertTrue(self.tnc.wait_client())
        self.assertTrue(wait_for(lambda: len(self.tnc.params) >= 5))
        self.assertEqual([cmd for cmd, _v in self.tnc.params[:5]], [1, 2, 3, 4, 5])  # TXD, P, slot, tail, duplex
        self.assertEqual(self.tnc.params[0][1], bytes([30]))

    def test_send_and_receive(self):
        self.port._tx_device(tx_frame(FRAME))
        self.assertTrue(wait_for(lambda: self.tnc.frames))
        self.assertEqual(self.tnc.frames[0], (0, FRAME))
        self.assertTrue(self.tnc.wait_client())
        self.tnc.hear(FRAME)
        self.assertEqual(drain_rx(self.port), [FRAME])


class TestHarnessAgwpe(unittest.TestCase):
    def setUp(self):
        self.agw = FakeAgwpe(0)
        self.addCleanup(self.agw.close)
        self.port = make_port(AGWPE_TCP, port_cfg(7, 'AGWPE-TCP', self.agw.address))
        self.addCleanup(self.port.close_device)

    def test_start_sequence(self):
        self.assertTrue(self.port.device_is_running)
        self.assertTrue(wait_for(lambda: len(self.agw.requests) >= 3))
        self.assertEqual(self.agw.requests[:3], ['R', 'G', 'k'])

    def test_send_and_receive(self):
        self.port._tx_device(tx_frame(FRAME))
        self.assertTrue(wait_for(lambda: self.agw.k_frames))
        self.assertEqual(self.agw.k_frames[0], (0, FRAME))
        self.agw.hear(FRAME)
        self.assertEqual(drain_rx(self.port), [FRAME])


@unittest.skipUnless(HAS_PTY, 'PTY needed (Linux/macOS)')
class TestHarnessSerialPty(unittest.TestCase):
    def setUp(self):
        self.pty = PtySerial()
        self.addCleanup(self.pty.close)
        with mock.patch.object(kiss_mod.time, 'sleep'):      # init waits 1 s for the TNC banner
            self.port = make_port(KISSSerial, port_cfg(7, 'KISSSER', (self.pty.path, 9600)))
        self.addCleanup(self.port.close_device)

    def test_send_and_receive(self):
        self.assertTrue(self.port.device_is_running)
        self.pty.read_all(0.1)                               # start command + parameters
        self.port._tx_device(tx_frame(FRAME))
        self.assertEqual(self.pty.kiss_frames(), [(0, FRAME)])
        self.pty.hear(FRAME)
        self.assertEqual(drain_rx(self.port), [FRAME])


class TestHarnessKernel(unittest.TestCase):
    def setUp(self):
        FakeRawSocket.instances.clear()

    def make(self, **fake_kwargs):
        with mock.patch.object(kernel_mod, 'socket', kernel_socket_module(**fake_kwargs)):
            port = make_port(AX25KernelDEV, port_cfg(7, 'AX25KERNEL', ('ax0', 0)))
        self.addCleanup(port.close_device)
        return port

    def test_bind_and_receive(self):
        port = self.make(script=[b'\x00' + FRAME])
        sock = FakeRawSocket.instances[-1]
        self.assertEqual(sock.bound, ('ax0', 0))
        self.assertTrue(port.device_is_running)
        with mock.patch.object(kernel_mod, 'socket', kernel_socket_module()):
            self.assertEqual(drain_rx(port, timeout=0.5), [FRAME])

    def test_send(self):
        port = self.make()
        sock = FakeRawSocket.instances[-1]
        sock.sent.clear()
        port._tx_device(tx_frame(FRAME))
        self.assertEqual(sock.sent, [b'\x00' + FRAME])


# ================================================================== today (characterization)
class TestTodayPeerClose(unittest.TestCase):
    """ M2: the TNC/soundmodem closes the TCP link. TODAY: recv() gives b'', _rx() returns None, no error,
        the port stays 'running' and receives nothing. G1 changes this (state reconnecting, restart). """

    def check_silent(self, port, fake):
        self.assertTrue(fake.wait_client())
        fake.close_client()
        self.assertTrue(wait_for(lambda: fake.conn is None))
        for _ in range(2000):
            self.assertIsNone(port._rx())
        self.assertTrue(port.device_is_running)

    def test_kiss_tcp(self):
        tnc = FakeKissTnc(0)
        self.addCleanup(tnc.close)
        port = make_port(KissTCP, port_cfg(7, 'KISSTCP', tnc.address))
        self.addCleanup(port.close_device)
        self.check_silent(port, tnc)
        # TODAY: only sending brings the link back (init() again; the old socket is not closed)
        old = port.device
        port._tx_device(tx_frame(FRAME))
        port._tx_device(tx_frame(FRAME))
        self.assertTrue(tnc.wait_client(count=2))
        self.assertIsNot(port.device, old)
        self.assertNotEqual(old.fileno(), -1)                # leak: the old socket is still open
        old.close()

    def test_agwpe(self):
        agw = FakeAgwpe(0)
        self.addCleanup(agw.close)
        port = make_port(AGWPE_TCP, port_cfg(7, 'AGWPE-TCP', agw.address))
        self.addCleanup(port.close_device)
        self.check_silent(port, agw)


class TestTodaySerial(unittest.TestCase):
    """ M3/M4: serial errors. """

    def make(self, device):
        port = object.__new__(KISSSerial)
        port.port_id = 7
        port._logTag = ''
        port._port_param = ('/dev/null-g0', 9600)
        port._port_cfg = {}
        port.tnc_protocol = Kiss({'parm_kiss_is_on': True})
        port._init_kiss_rx()
        port.device = device
        port.device_is_running = True
        port._loop_is_running = True
        return port

    def test_serial_exception_is_taken_as_no_data(self):
        """ M3 TODAY: SerialException on read (pulled USB adapter) -> None, port stays running. G1 changes it """
        dev = mock.Mock(in_waiting=0)
        dev.read.side_effect = kiss_mod.serial.SerialException(
            'device reports readiness to read but returned no data')
        port = self.make(dev)
        for _ in range(3):
            self.assertIsNone(port._rx())
        self.assertTrue(port.device_is_running)
        self.assertTrue(port._loop_is_running)

    def test_reinit_opens_nothing(self):
        """ M4 TODAY: _reinit() ends the loop flag first, so init() does not open the device again. G1 changes it """
        port = self.make(mock.Mock())
        with mock.patch.object(kiss_mod.serial, 'Serial') as serial_cls:
            port._reinit()
        serial_cls.assert_not_called()
        self.assertFalse(port._loop_is_running)

    @unittest.skipUnless(HAS_PTY, 'PTY needed (Linux/macOS)')
    def test_pty_hangup(self):
        """ M3 TODAY with a real PTY: the other side goes away -> no exception out of _rx() """
        pty = PtySerial()
        self.addCleanup(pty.close)
        with mock.patch.object(kiss_mod.time, 'sleep'):
            port = make_port(KISSSerial, port_cfg(7, 'KISSSER', (pty.path, 9600)))
        self.addCleanup(port.close_device)
        self.assertTrue(port.device_is_running)
        pty.unplug()
        for _ in range(3):
            port._rx()
        self.assertTrue(port.device_is_running)


class TestTodayKissParameters(unittest.TestCase):
    def test_value_256_raises_value_error(self):
        """ M5 TODAY: a parameter >= 256 raises ValueError in the constructor (not AX25DeviceFAIL). G3 changes it """
        with self.assertRaises(ValueError):
            Kiss({'parm_kiss_TXD': 256})
        tnc = FakeKissTnc(0)
        self.addCleanup(tnc.close)
        with self.assertRaises(ValueError):
            make_port(KissTCP, port_cfg(7, 'KISSTCP', tnc.address, parm_kiss_TXD=300))

    def test_fend_value_is_not_escaped(self):
        """ S1 TODAY: persistence 192 (0xC0) goes out unescaped, the TNC sees an empty frame. G3 changes it """
        params = Kiss({'parm_kiss_Pers': 192}).set_all_parameter()
        self.assertIn(bytes.fromhex('c002c0c0'), params)
        params = Kiss({'parm_kiss_Pers': 219}).set_all_parameter()
        self.assertIn(bytes.fromhex('c002dbc0'), params)


class TestTodayKernel(unittest.TestCase):
    def setUp(self):
        FakeRawSocket.instances.clear()

    def test_no_cap_net_raw(self):
        """ TODAY: no CAP_NET_RAW -> AX25DeviceFAIL logged in the constructor, port not running. G5 adds a hint """
        def denied(*_a, **_k):
            raise PermissionError(1, 'Operation not permitted')
        sock_mod = kernel_socket_module()
        sock_mod.socket = denied
        with mock.patch.object(kernel_mod, 'socket', sock_mod):
            port = make_port(AX25KernelDEV, port_cfg(7, 'AX25KERNEL', ('ax0', 0)))
        self.assertFalse(port.device_is_running)
        self.assertIsNone(port.device)

    def test_interface_missing(self):
        sock_mod = kernel_socket_module(bind_error=OSError(19, 'No such device'))
        with mock.patch.object(kernel_mod, 'socket', sock_mod):
            port = make_port(AX25KernelDEV, port_cfg(7, 'AX25KERNEL', ('ax9', 0)))
        self.assertFalse(port.device_is_running)
        self.assertTrue(FakeRawSocket.instances[-1].closed)

    def test_own_frames_come_back_as_rx(self):
        """ TODAY: recv() cannot tell own (outgoing) frames from received ones; both come back as RX.
            G5 (F4) puts outgoing ones into the monitor only """
        with mock.patch.object(kernel_mod, 'socket', kernel_socket_module(script=[b'\x00' + FRAME])):
            port = make_port(AX25KernelDEV, port_cfg(7, 'AX25KERNEL', ('ax0', 0)))
        self.addCleanup(port.close_device)
        port._tx_device(tx_frame(FRAME))
        self.assertEqual(drain_rx(port, timeout=0.5), [FRAME])

    def test_device_error_on_recv(self):
        with mock.patch.object(kernel_mod, 'socket', kernel_socket_module(script=[OSError(100, 'Network is down')])):
            port = make_port(AX25KernelDEV, port_cfg(7, 'AX25KERNEL', ('ax0', 0)))
        self.addCleanup(port.close_device)
        with mock.patch.object(kernel_mod, 'socket', kernel_socket_module()):
            from ax25.ax25Error import AX25DeviceERROR
            with self.assertRaises(AX25DeviceERROR):
                port._rx()


if __name__ == '__main__':
    unittest.main()
