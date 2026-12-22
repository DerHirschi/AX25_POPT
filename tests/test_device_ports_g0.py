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
from ax25.ax25_ports.port_limits import KISS_DEFAULTS

from device_fakes import (FakeKissTnc, FakeAgwpe, PtySerial, FakeRawSocket, make_port, port_cfg, drain_rx,
                          tx_frame, ui_frame_bytes, wait_for)

HAS_PTY = hasattr(os, 'openpty') and sys.platform != 'win32'
FRAME = ui_frame_bytes('MD1ABC', 'MD2XYZ', b'g0 test')
FEND_B = b'\xc0'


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
class TestPeerCloseG1(unittest.TestCase):
    """ M2 fixed (G1): the TNC/soundmodem closes the TCP link -> _rx() raises AX25DeviceERROR (before: None
        for ever, port silent); the port thread restarts the device (test_device_reconnect_g1) """

    def check_eof(self, port, fake):
        from ax25.ax25Error import AX25DeviceERROR
        self.assertTrue(fake.wait_client())
        fake.close_client()
        self.assertTrue(wait_for(lambda: fake.conn is None))
        with self.assertRaises(AX25DeviceERROR) as ctx:
            for _ in range(2000):
                port._rx()
        self.assertIn('closed by the', str(ctx.exception))

    def test_kiss_tcp(self):
        tnc = FakeKissTnc(0)
        self.addCleanup(tnc.close)
        port = make_port(KissTCP, port_cfg(7, 'KISSTCP', tnc.address))
        self.addCleanup(port.close_device)
        self.check_eof(port, tnc)
        # sending into the closed link: device error, no inline init() any more (it leaked the old socket)
        from ax25.ax25Error import AX25DeviceERROR
        with self.assertRaises(AX25DeviceERROR):
            for _ in range(50):
                port._tx_device(tx_frame(FRAME))
        self.assertEqual(tnc.accepted, 1)
        old = port.device
        port._device_reopen()
        self.assertTrue(tnc.wait_client(count=2))
        self.assertEqual(old.fileno(), -1)                  # the old socket is closed

    def test_agwpe(self):
        agw = FakeAgwpe(0)
        self.addCleanup(agw.close)
        port = make_port(AGWPE_TCP, port_cfg(7, 'AGWPE-TCP', agw.address))
        self.addCleanup(port.close_device)
        self.check_eof(port, agw)


class TestSerialG1(unittest.TestCase):
    """ M3/M4 fixed (G1): serial errors are device errors, the device can be opened again """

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

    def test_serial_exception_is_device_error(self):
        """ M3: SerialException on read (pulled USB adapter) -> AX25DeviceERROR (before: None, port silent) """
        from ax25.ax25Error import AX25DeviceERROR
        dev = mock.Mock(in_waiting=0)
        dev.read.side_effect = kiss_mod.serial.SerialException(
            'device reports readiness to read but returned no data')
        port = self.make(dev)
        with self.assertRaises(AX25DeviceERROR):
            port._rx()
        self.assertTrue(port._loop_is_running)              # the port thread decides (restart / close)

    def test_reopen_opens_the_device(self):
        """ M4: before, _reinit() ended the loop flag first and init() opened nothing """
        port = self.make(mock.Mock())
        with mock.patch.object(kiss_mod.serial, 'Serial') as serial_cls, mock.patch.object(kiss_mod.time, 'sleep'):
            serial_cls.return_value.readall.return_value = b''
            port._device_reopen()
        serial_cls.assert_called_once()
        self.assertTrue(port._loop_is_running)
        self.assertTrue(port.device_is_running)

    @unittest.skipUnless(HAS_PTY, 'PTY needed (Linux/macOS)')
    def test_pty_hangup(self):
        """ M3 with a real PTY: the other side goes away -> AX25DeviceERROR out of _rx() """
        from ax25.ax25Error import AX25DeviceERROR
        pty = PtySerial()
        self.addCleanup(pty.close)
        with mock.patch.object(kiss_mod.time, 'sleep'):
            port = make_port(KISSSerial, port_cfg(7, 'KISSSER', (pty.path, 9600)))
        self.addCleanup(port.close_device)
        self.assertTrue(port.device_is_running)
        pty.unplug()
        with self.assertRaises(AX25DeviceERROR):
            for _ in range(10):
                port._rx()


class TestKissParametersG3(unittest.TestCase):
    """ G3: KISS parameter frames (M5 clamp instead of ValueError, S1 FEND/FESC escaped) """

    def setUp(self):
        logging.disable(logging.NOTSET)               # module disables logging, the WARNINGs are checked here
        self.addCleanup(logging.disable, logging.CRITICAL)

    def test_defaults_unchanged(self):
        """ valid values give the same bytes as before G3; missing keys = factory values (R41-5 KISS_DEFAULTS) """
        params = Kiss({}).set_all_parameter()
        self.assertEqual(params, bytes.fromhex('c0011ec0' 'c00250c0' 'c00328c0' 'c0040fc0' 'c00500c0'))
        params = Kiss({'parm_kiss_channel': 1, 'parm_kiss_F_Duplex': 1}).set_all_parameter()
        self.assertIn(bytes.fromhex('c01501c0'), params)

    def test_value_256_is_clamped(self):
        """ M5: a parameter >= 256 is clamped to 255 with a WARNING, the port starts """
        with self.assertLogs('PoPT', 'WARNING') as logs:
            params = Kiss({'parm_kiss_TXD': 256, 'parm_kiss_Slot': -3, 'parm_kiss_F_Duplex': 7}).set_all_parameter()
        self.assertIn(bytes.fromhex('c001ffc0'), params)
        self.assertIn(bytes.fromhex('c00300c0'), params)
        self.assertIn(bytes.fromhex('c00501c0'), params)
        self.assertEqual(len([r for r in logs.output if 'out of range' in r]), 3)
        tnc = FakeKissTnc(0)
        self.addCleanup(tnc.close)
        with self.assertLogs('PoPT', 'WARNING'):
            port = make_port(KissTCP, port_cfg(7, 'KISSTCP', tnc.address, parm_kiss_TXD=300))
        self.addCleanup(port.close_device)
        self.assertEqual(port.tnc_protocol._txd_frame, bytes.fromhex('c001ffc0'))

    def test_foreign_channel_logged_throttled_without_raw_frame(self):
        """ K1 (log check R27): frames of another KISS channel - one line, no raw bytes """
        from cfg import log_helpers
        k = Kiss({'parm_PortNr': 7})
        raw = b'\xc0\x30' + b'MD1ABC-secret' + b'\xc0'
        with mock.patch.object(log_helpers, '_THROTTLE', log_helpers.Throttle(60.0)):
            with self.assertLogs('PoPT', 'WARNING') as logs:
                for _ in range(20):
                    self.assertTrue(k.unknown_kiss_frame(raw))
        lines = [r for r in logs.output if 'TNC channel 3' in r]
        self.assertEqual(len(lines), 1)
        self.assertNotIn('secret', lines[0])
        self.assertIn('(16 bytes)', lines[0])

    def test_undecodable_and_unknown_frames_throttled(self):
        """ K1: bad SMACK / command byte >= 0x80 and other unknown frames - one line per reason, no raw bytes """
        from cfg import log_helpers
        k = Kiss({'parm_PortNr': 7})
        smack_bad = b'\xc0\x90' + b'MD1ABC-secret' + b'\x00\x00\xc0'
        unknown = b'\xc0\x0f' + b'MD1ABC-secret' + b'\xc0'
        with mock.patch.object(log_helpers, '_THROTTLE', log_helpers.Throttle(60.0)):
            with self.assertLogs('PoPT', 'DEBUG') as logs:
                for _ in range(20):
                    self.assertTrue(k.unknown_kiss_frame(smack_bad))
                    self.assertTrue(k.unknown_kiss_frame(unknown))
        warnings = [r for r in logs.output if r.startswith('WARNING')]
        self.assertEqual(len(warnings), 2)
        self.assertFalse(any('secret' in r for r in warnings))
        self.assertTrue(any('0x90' in r for r in warnings))

    def test_not_a_number_uses_default(self):
        with self.assertLogs('PoPT', 'WARNING'):
            params = Kiss({'parm_kiss_Pers': 'abc'}).set_all_parameter()
        self.assertIn(bytes([0xC0, 0x02, KISS_DEFAULTS['parm_kiss_Pers'], 0xC0]), params)

    def test_fend_and_fesc_are_escaped(self):
        """ S1: persistence 192 (0xC0) and 219 (0xDB) go out as FESC TFEND / FESC TFESC """
        params = Kiss({'parm_kiss_Pers': 192}).set_all_parameter()
        self.assertIn(bytes.fromhex('c002dbdcc0'), params)
        self.assertNotIn(bytes.fromhex('c002c0c0'), params)
        params = Kiss({'parm_kiss_Pers': 219}).set_all_parameter()
        self.assertIn(bytes.fromhex('c002dbddc0'), params)

    def test_kernel_gets_raw_bytes(self):
        """ the AX25 kernel (mkiss) escapes itself: no FEND, no escape in its list """
        params = Kiss({'parm_kiss_Pers': 192, 'parm_kiss_Slot': 219}).set_all_parameter_ax25kernel()
        self.assertEqual(params[1:3], [bytes.fromhex('02c0'), bytes.fromhex('03db')])
        self.assertEqual(Kiss({}).set_all_parameter_ax25kernel()[0], bytes([0x01, KISS_DEFAULTS['parm_kiss_TXD']]))


class TestKissSmackModeG3(unittest.TestCase):
    """ G3: parm_kiss_smack - auto (TNC starts SMACK, as before), on (host starts), off (never with CRC) """
    def setUp(self):
        from ax25.ax25_l2.ax25Kiss import crc16_smack
        self.smack_rx = FEND_B + b'\x80' + FRAME + crc16_smack(b'\x80' + FRAME).to_bytes(2, 'little') + FEND_B

    def test_auto_is_default_and_switches_on_valid_frame(self):
        k = Kiss({})
        self.assertEqual(k.encode_tnc(FRAME)[:2], FEND_B + b'\x00')
        self.assertEqual(k.decode_tnc_multi_ch(self.smack_rx), (FRAME, 0))
        self.assertEqual(k.encode_tnc(FRAME)[:2], FEND_B + b'\x80')

    def test_on_sends_with_crc_from_start(self):
        self.assertEqual(Kiss({'parm_kiss_smack': 'on'}).encode_tnc(FRAME)[:2], FEND_B + b'\x80')

    def test_off_takes_smack_frames_but_sends_plain(self):
        k = Kiss({'parm_kiss_smack': 'off'})
        self.assertEqual(k.decode_tnc_multi_ch(self.smack_rx), (FRAME, 0))
        self.assertEqual(k.encode_tnc(FRAME)[:2], FEND_B + b'\x00')

    def test_unknown_value_is_auto(self):
        logging.disable(logging.NOTSET)
        self.addCleanup(logging.disable, logging.CRITICAL)
        with self.assertLogs('PoPT', 'WARNING'):
            k = Kiss({'parm_kiss_smack': 'maybe'})
        self.assertEqual(k._smack_mode, 'auto')
        self.assertEqual(Kiss({'parm_kiss_smack': ' ON '})._smack_mode, 'on')


class TestTodayKernel(unittest.TestCase):
    def setUp(self):
        FakeRawSocket.instances.clear()

    def test_no_cap_net_raw(self):
        """ no CAP_NET_RAW -> AX25DeviceFAIL logged in the constructor, port not running; G5: with a hint """
        def denied(*_a, **_k):
            raise PermissionError(1, 'Operation not permitted')
        sock_mod = kernel_socket_module()
        sock_mod.socket = denied
        with mock.patch.object(kernel_mod, 'socket', sock_mod):
            port = make_port(AX25KernelDEV, port_cfg(7, 'AX25KERNEL', ('ax0', 0)))
        self.assertFalse(port.device_is_running)
        self.assertIsNone(port.device)
        self.assertIn('CAP_NET_RAW', port._init_error)
        self.assertIn('setcap cap_net_raw=ep', port._init_error)

    def test_interface_missing(self):
        sock_mod = kernel_socket_module(bind_error=OSError(19, 'No such device'))
        with mock.patch.object(kernel_mod, 'socket', sock_mod):
            port = make_port(AX25KernelDEV, port_cfg(7, 'AX25KERNEL', ('ax9', 0)))
        self.assertFalse(port.device_is_running)
        self.assertTrue(FakeRawSocket.instances[-1].closed)

    def test_foreign_outgoing_frames(self):
        """ G5 (F4/K7): what another program sends on ax0 (PACKET_OUTGOING) is no reception: monitor only
            (default), ignored, or as before as a reception (parm_kernel_outgoing 'rx') """
        out = kernel_mod.PACKET_OUTGOING
        for mode, expect in (('monitor', [True, False]), ('ignore', [False]), ('rx', [False, False])):
            cfg = port_cfg(7, 'AX25KERNEL', ('ax0', 0))
            cfg['parm_kernel_outgoing'] = mode
            script = [(b'\x00' + FRAME, out), b'\x00' + FRAME]
            with mock.patch.object(kernel_mod, 'socket', kernel_socket_module(script=script)):
                port = make_port(AX25KernelDEV, cfg)
            self.addCleanup(port.close_device)
            got = []
            with mock.patch.object(kernel_mod, 'socket', kernel_socket_module()):
                for _ in range(2):
                    buf = port._rx()
                    if buf is not None:
                        got.append(bool(getattr(buf, 'monitor_only', False)))
            self.assertEqual(got, expect, mode)

    def test_monitor_only_frame_not_received(self):
        with mock.patch.object(kernel_mod, 'socket', kernel_socket_module()):
            port = make_port(AX25KernelDEV, port_cfg(7, 'AX25KERNEL', ('ax0', 0)))
        self.addCleanup(port.close_device)
        buf = SimpleNamespace(raw_data=FRAME, kiss_frame=b'\x00' + FRAME, monitor_only=True, tnc_channel=0,
                              axip_add=('', 0))
        with mock.patch.object(port, '_update_monitor') as monitor, \
                mock.patch.object(port, 'rx_handler') as rx:
            port._process_rx_buf(buf)
        self.assertEqual(monitor.call_args.kwargs['tx'], True)
        rx.assert_not_called()

    def test_unknown_outgoing_mode_is_monitor(self):
        self.assertEqual(kernel_mod.outgoing_mode({'parm_kernel_outgoing': 'xx'}), 'monitor')
        self.assertEqual(kernel_mod.outgoing_mode({}), 'monitor')

    def test_interface_call_warning(self):
        """ G5 (K12): the interface has the call of a PoPT station -> one WARNING """
        hw = bytes(ord(c) << 1 for c in 'MD1ABC') + bytes([(1 << 1) | 0x60])
        self.assertEqual(kernel_mod.ax25_hw_call(hw), 'MD1ABC-1')
        self.assertEqual(kernel_mod.ax25_hw_call(bytes(ord(c) << 1 for c in 'MD1ABC') + b'\x60'), 'MD1ABC')
        for calls, warned in ((['MD1ABC-1', 'MD2XYZ'], 'MD1ABC-1'), (['MD2XYZ'], '')):
            with mock.patch.object(kernel_mod, 'socket', kernel_socket_module()), \
                    mock.patch.object(AX25KernelDEV, '_interface_call', return_value='MD1ABC-1'), \
                    mock.patch.object(kernel_mod.POPT_CFG, 'get_stat_CFG_keys', return_value=calls):
                port = make_port(AX25KernelDEV, port_cfg(7, 'AX25KERNEL', ('ax0', 0)))
            self.addCleanup(port.close_device)
            self.assertEqual(getattr(port, '_if_call_warned', ''), warned)

    def test_receive_buffer(self):
        self.assertGreaterEqual(kernel_mod.KERNEL_RX_MAX, 2048 + 20)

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
