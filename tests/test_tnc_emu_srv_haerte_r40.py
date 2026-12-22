"""
SECURITY Härte R40, TNC-EMU-TCP-SRV (ax25Port_TNC_EMU.py): KISS from a client goes on air.
* MUSS-2: the client counts only after the security check; an exception in the check refuses it (before, the
  connection was set first and the next _rx took the client as accepted, without any check);
* MUSS-1: a bind outside 127.0.0.1/::1 needs an active whitelist 'tnc_emu' - at open and at every accept (the
  system switched off counts as no whitelist: is_active(), not 'active', which is always True); recv_buff bounded.
Real security engine (test_security_tcp.TcpEnv), a loopback server socket; addresses RFC 5737.
"""
import socket
import unittest
from unittest import mock

import cli  # noqa: F401  (import order)
from cfg import log_helpers
from ax25.ax25Error import AX25DeviceFAIL
from ax25.ax25_ports import ax25Port_TNC_EMU as emu
from ax25.ax25_ports.ax25Port_TNC_EMU import TNC_EMU_TCP_SRV
from core.security import get_security
from test_security_tcp import TestTncEmuServer

PAYLOAD = b'\x96\x88\x84\x40\x40\x40\x60\x96\x88\x84\x40\x40\x40\xe1\x03\xf0hello'
WL_OTHER = {'tnc_emu': {'enabled': True, 'nets': [{'net': '192.0.2.0/24', 'note': ''}]}}
WL_LOCAL = {'tnc_emu': {'enabled': True, 'nets': [{'net': '127.0.0.0/8', 'note': ''}]}}


class _Base(TestTncEmuServer):
    """ the port stand-in of test_security_tcp (only _rx/_tx_device), without its tests """

    def setUp(self):
        super().setUp()
        log_helpers._THROTTLE.reset()                       # throttled warnings of an earlier test
        self.addCleanup(lambda: [cl.close() for cl in self.clients])

    def whitelist(self, wl, enabled=True):
        self.eng.apply_cfg(dict(self.eng.cfg, enabled=enabled, whitelist=wl))
        self.eng.protect.replace([])

    def as_wide_bind(self):
        """ the port believes it listens on all addresses (the socket stays on loopback) """
        self.port._port_param = ('0.0.0.0', self.srv.getsockname()[1])


for _name in [n for n in vars(TestTncEmuServer) if n.startswith('test_')]:
    setattr(_Base, _name, None)


class TestAcceptFailClosed(_Base):
    def test_check_error_refuses_and_stays_refused(self):
        """ MUSS-2: accept() of the security raises - the client is closed, not kept for the next round """
        cl = self.connect()
        with mock.patch.object(get_security(), 'accept', side_effect=RuntimeError('boom')):
            with self.assertLogs('PoPT', 'ERROR'):
                self.assertIsNone(self.port._rx())
        self.assertIsNone(self.port._tnc_emu_connection)
        self.assertTrue(self.closed_by_peer(cl))
        cl.close()
        cl2 = self.connect(self.port.tnc_protocol.encode_tnc(PAYLOAD, 0))
        self.port._rx()                                      # a new client: checked again, taken
        self.assertIsNotNone(self.port._tnc_emu_connection)
        self.assertIn(PAYLOAD, self.rx_all())
        cl2.close()

    def test_refused_client_never_set(self):
        """ security says no: the port never holds the connection (also not for a moment) """
        seen = []
        real = get_security().accept

        def accept(*a, **kw):
            seen.append(self.port._tnc_emu_connection)
            return False
        with mock.patch.object(get_security(), 'accept', side_effect=accept), \
                self.assertLogs('', 'WARNING') as logs:
            cl = self.connect()
            self.port._rx()
        self.assertEqual(seen, [None])
        out = '\n'.join(logs.output)
        self.assertIn('refused', out)
        self.assertNotIn('127.0.0.1', out)          # fmt_addr masks the host like banned / foreign
        self.assertIn('host-', out)
        self.assertIsNone(self.port._tnc_emu_connection)
        self.assertTrue(self.closed_by_peer(cl))
        self.assertTrue(callable(real))


class TestWideBind(_Base):
    def test_loopback_bind_needs_no_whitelist(self):
        cl = self.connect()
        self.port._rx()
        self.assertIsNotNone(self.port._tnc_emu_connection)
        cl.close()

    def test_wide_bind_refuses_without_whitelist(self):
        self.as_wide_bind()
        cl = self.connect()
        with self.assertLogs('PoPT', 'WARNING') as logs:
            self.port._rx()
        self.assertIsNone(self.port._tnc_emu_connection)
        self.assertTrue(self.closed_by_peer(cl))
        self.assertIn('whitelist off', '\n'.join(logs.output))
        self.assertNotIn('127.0.0.1', '\n'.join(logs.output))          # no address in the log

    def test_wide_bind_takes_a_client_on_the_whitelist(self):
        self.as_wide_bind()
        self.whitelist(WL_LOCAL)
        cl = self.connect(self.port.tnc_protocol.encode_tnc(PAYLOAD, 0))
        self.port._rx()
        self.assertIsNotNone(self.port._tnc_emu_connection)
        self.assertIn(PAYLOAD, self.rx_all())
        cl.close()

    def test_wide_bind_refuses_a_client_off_the_whitelist(self):
        self.as_wide_bind()
        self.whitelist(WL_OTHER)
        cl = self.connect()
        self.port._rx()
        self.assertIsNone(self.port._tnc_emu_connection)
        self.assertTrue(self.closed_by_peer(cl))

    def test_whitelist_of_a_switched_off_system_counts_as_none(self):
        """ the system is off (enabled False): 'active' would still say True; is_active() says no """
        self.as_wide_bind()
        self.whitelist(WL_LOCAL, enabled=False)
        self.assertTrue(get_security().active)
        self.assertFalse(emu.whitelist_active(get_security()))
        cl = self.connect()
        self.port._rx()
        self.assertIsNone(self.port._tnc_emu_connection)
        self.assertTrue(self.closed_by_peer(cl))


class TestOpen(unittest.TestCase):
    def _port(self, bind):
        port = TNC_EMU_TCP_SRV.__new__(TNC_EMU_TCP_SRV)
        port.port_id = 3
        port._port_param = (bind, 10104)
        port._loop_is_running = True
        port.device = None
        port.device_is_running = False
        port.tnc_protocol = mock.Mock()
        return port

    def test_wide_bind_does_not_open_without_whitelist(self):
        for bind in ('0.0.0.0', '', '192.0.2.10', 'localhost'):
            port = self._port(bind)
            with mock.patch.object(emu.socket, 'socket') as sock, self.assertLogs('PoPT', 'ERROR') as logs:
                with self.assertRaises(AX25DeviceFAIL):
                    port.init()
            sock.assert_not_called()
            self.assertFalse(port._loop_is_running, bind)
            self.assertIn('whitelist', '\n'.join(logs.output))

    def test_loopback_opens(self):
        for bind in ('127.0.0.1', '::1'):
            port = self._port(bind)
            with mock.patch.object(emu.socket, 'socket') as sock, \
                    mock.patch.object(emu, 'get_security') as sec:
                port.init()
            sock.assert_called_once()
            sec.return_value.register_service.assert_called_once()


class TestRecvBound(_Base):
    def test_endless_garbage_is_dropped_then_frames_flow(self):
        cl = self.connect()
        self.port._rx()
        cl.sendall(b'\xc0\x00' + b'\x41' * (emu.RECV_MAX + 100))
        with self.assertLogs('PoPT', 'WARNING') as logs:
            self.rx_all(3)
        self.assertIn('without a KISS frame', '\n'.join(logs.output))
        cl.sendall(self.port.tnc_protocol.encode_tnc(PAYLOAD, 0))
        self.assertIn(PAYLOAD, self.rx_all())
        cl.close()


class TestNoKissStartToTheClient(_Base):
    def test_set_param_sends_nothing_and_does_not_raise(self):
        """ B-0458: this port is the TNC; with set_param on, the old code sent the KISS start to the listening
            socket (OSError out of _rx). Nothing goes to the client, the link works. """
        self.port.tnc_protocol.set_param = True
        cl = self.connect()
        self.assertIsNone(self.port._rx())                   # accept
        self.assertIsNotNone(self.port._tnc_emu_connection)
        self.port.set_kiss_parm()
        cl.settimeout(0.3)
        with self.assertRaises(socket.timeout):
            cl.recv(100)                                    # no KISS start, no parameters
        cl.sendall(self.port.tnc_protocol.encode_tnc(PAYLOAD, 0))
        self.assertIn(PAYLOAD, self.rx_all())


del TestTncEmuServer, _Base


if __name__ == '__main__':
    unittest.main()
