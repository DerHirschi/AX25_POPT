"""
H1 (CLEANUP>AX25-4, KOORDINATION 21.12.): AXIP must not stay off after a socket error.
Before: a send error ran init() inline; a failing bind there (e.g. at the nightly ISP reconnect) closed the port
for good - AXIP had no device restart. _rx swallowed every OSError: a broken socket left the port deaf.
Now AXIP restarts its socket like KISS TCP (device_reopen.py, backoff), errors about the path to a peer (ICMP,
network gone) never reopen (SECURITY>AX25-4 MUSS-1).

Real AXIP port with its loop in a thread on 127.0.0.1, the socket wrapped so that errors can be injected; backoff
shortened to 0.05 s (as tests/test_device_reconnect_g1.py).
"""
import errno
import logging
import socket
import threading
import types
import unittest
from unittest import mock

import cli  # noqa: F401  (import order: avoids circular imports)
from ax25.ax25_ports import ax25Port as port_mod
from ax25.ax25_ports import ax25Port_AXIP
from ax25.ax25_ports.ax25Port_AXIP import AXIP
from ax25.ax25_ports.ax25Port_Classes import DEVICE_RUNNING, DEVICE_CLOSED, DEVICE_RECONNECTING
from device_fakes import make_port, port_cfg, tx_frame, ui_frame_bytes, wait_for

FRAME = ui_frame_bytes('MD1ABC', 'MD2XYZ', b'h1 test')


def setUpModule():
    logging.disable(logging.CRITICAL)


def tearDownModule():
    logging.disable(logging.NOTSET)


class _Faults:
    """ what the wrapped sockets do wrong: bind fails `bind_fails` more times, sendto / recvfrom raise """
    def __init__(self):
        self.bind_fails = 0
        self.binds = 0
        self.send_errno = None
        self.recv_errno = None
        self.sockets = []


class _Sock:
    def __init__(self, faults, *args, **kwargs):
        self._real = socket.socket(*args, **kwargs)
        self._faults = faults
        faults.sockets.append(self)

    def bind(self, addr):
        self._faults.binds += 1
        if self._faults.bind_fails > 0:
            self._faults.bind_fails -= 1
            raise OSError(errno.EADDRNOTAVAIL, 'Cannot assign requested address (test)')
        return self._real.bind(addr)

    def sendto(self, data, addr):
        if self._faults.send_errno is not None:
            raise OSError(self._faults.send_errno, errno.errorcode.get(self._faults.send_errno, '?'))
        return self._real.sendto(data, addr)

    def recvfrom(self, size):
        if self._faults.recv_errno is not None:
            raise OSError(self._faults.recv_errno, errno.errorcode.get(self._faults.recv_errno, '?'))
        return self._real.recvfrom(size)

    def __getattr__(self, name):
        return getattr(self._real, name)


class _Base(unittest.TestCase):
    def setUp(self):
        for patcher in (mock.patch.object(port_mod, 'RECONNECT_BACKOFF_S', (0.05,)),):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.faults = _Faults()
        fake_socket_mod = types.SimpleNamespace(**{k: getattr(socket, k) for k in dir(socket) if not k.startswith('__')})
        fake_socket_mod.socket = lambda *a, **kw: _Sock(self.faults, *a, **kw)
        patcher = mock.patch.object(ax25Port_AXIP, 'socket', fake_socket_mod)
        patcher.start()
        self.addCleanup(patcher.stop)
        # a peer on 127.0.0.1 that receives what the port sends
        self.peer = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.peer.bind(('127.0.0.1', 0))
        self.peer.settimeout(2)
        self.addCleanup(self.peer.close)

    def port(self, **cfg):
        port = make_port(AXIP, port_cfg(7, 'AXIP', ('127.0.0.1', 0), parm_axip_watch=False, **cfg))
        port._update_monitor = lambda **_k: None
        port._dualPort_monitor_input = lambda **_k: None
        port._mh = mock.Mock()
        return port

    def start(self, port):
        thread = threading.Thread(target=port.port_tasker, daemon=True)
        thread.start()

        def stop():
            port.close()
            thread.join(3)
        self.addCleanup(stop)
        return thread

    def frame_to_peer(self):
        frame = tx_frame(FRAME)
        frame.axip_add = self.peer.getsockname()
        return frame

    def peer_gets_frame(self) -> bool:
        try:
            data, _addr = self.peer.recvfrom(1024)
        except socket.timeout:
            return False
        return data[:-2] == FRAME


class TestBindFailsThenWorks(_Base):
    def test_broken_socket_in_tx_bind_fails_three_times_port_runs(self):
        """ the coordinator's case: after a send error the new bind fails 3x, then works - the port runs """
        port = self.port()
        thread = self.start(port)
        self.assertTrue(wait_for(lambda: port.device_state == DEVICE_RUNNING, 3))
        old = port.device
        self.faults.bind_fails = 3
        self.faults.send_errno = errno.EBADF            # the socket itself is broken
        port.tx(self.frame_to_peer())
        self.faults.send_errno = None
        self.assertTrue(wait_for(lambda: port.device_state == DEVICE_RUNNING and port.device is not None
                                 and port.device is not old and port.device_retries == 4, 5),
                        (port.device_state, port.device_retries, port.device_error))
        self.assertTrue(thread.is_alive())
        self.assertTrue(port._loop_is_running)
        self.assertEqual(self.faults.bind_fails, 0)
        port.tx(self.frame_to_peer())                   # the new socket carries frames
        self.assertTrue(self.peer_gets_frame())

    def test_broken_socket_in_rx_reopens(self):
        """ before: _rx logged and swallowed the error, the port stayed deaf on the broken socket """
        port = self.port()
        self.start(port)
        self.assertTrue(wait_for(lambda: port.device_state == DEVICE_RUNNING, 3))
        old = port.device
        self.faults.recv_errno = errno.EBADF
        self.assertTrue(wait_for(lambda: port.device is not old and port.device is not None, 3))
        self.faults.recv_errno = None
        self.assertTrue(wait_for(lambda: port.device_state == DEVICE_RUNNING, 3))
        # it hears again: a datagram to the new socket arrives in the port
        got = []
        port._process_rx_buf = lambda buf: got.append(bytes(buf.raw_data))
        from ax25 import crc_x25
        crc = bytes.fromhex(hex(crc_x25(FRAME))[2:].zfill(4))[::-1]
        self.peer.sendto(FRAME + crc, port.device.getsockname())
        self.assertTrue(wait_for(lambda: got, 3))


class TestPathErrorsNeverReopen(_Base):
    def test_icmp_and_network_errors_drop_only(self):
        port = self.port()
        self.start(port)
        self.assertTrue(wait_for(lambda: port.device_state == DEVICE_RUNNING, 3))
        old = port.device
        for err in (errno.ENETUNREACH, errno.EHOSTUNREACH, errno.ECONNREFUSED, errno.ENETDOWN):
            self.faults.send_errno = err
            port.tx(self.frame_to_peer())
            self.faults.recv_errno = err
            port._rx()
            self.faults.recv_errno = None
        self.faults.send_errno = None
        self.assertIs(port.device, old)
        self.assertEqual(port.device_retries, 0)
        self.assertEqual(port.axip_tx_refused, 4)
        port.tx(self.frame_to_peer())
        self.assertTrue(self.peer_gets_frame())


class TestStart(_Base):
    def test_bind_fails_at_start_no_socket_left(self):
        """ the first open failing: no socket left open, the port follows the common rule of the base class
            (_start_failed of device_reopen.py: off as before, or a restart at start once DEV-TNC U2c B1 is in) """
        self.faults.bind_fails = 1
        port = self.port()
        self.addCleanup(port.close)
        self.assertIsNone(port.device)
        self.assertFalse(port.device_is_running)
        self.assertIn(port.device_state, (DEVICE_CLOSED, DEVICE_RECONNECTING))
        self.assertTrue(all(sock.fileno() == -1 for sock in self.faults.sockets))

    def test_own_address_resolved_on_every_open(self):
        """ configured host '' (this host): resolved again on a reopen, not the first result kept """
        with mock.patch.object(ax25Port_AXIP.socket, 'gethostbyname', side_effect=['127.0.0.1', '127.0.0.2']), \
                mock.patch.object(ax25Port_AXIP.socket, 'gethostname', return_value='md-host'):
            port = make_port(AXIP, port_cfg(7, 'AXIP', ('', 0), parm_axip_watch=False))
            self.addCleanup(port.close_device)
            self.assertEqual(port._port_param[0], '127.0.0.1')
            port._close_handle(final=False)
            port.init()
            self.assertEqual(port._port_param[0], '127.0.0.2')


if __name__ == '__main__':
    unittest.main()
