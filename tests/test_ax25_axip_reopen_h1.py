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
import time
import types
import unittest
from unittest import mock

import cli  # noqa: F401  (import order: avoids circular imports)
from ax25.ax25Error import AX25DeviceERROR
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
        with mock.patch.object(ax25Port_AXIP.socket, 'gethostbyname', side_effect=['127.0.0.1', 'localhost']), \
                mock.patch.object(ax25Port_AXIP.socket, 'gethostname', return_value='md-host'):
            port = make_port(AXIP, port_cfg(7, 'AXIP', ('', 0), parm_axip_watch=False))
            self.addCleanup(port.close_device)
            self.assertEqual(port._port_param[0], '127.0.0.1')
            port._close_handle(final=False)
            port.init()
            self.assertEqual(port._port_param[0], 'localhost')     # macOS has no 127.0.0.2


class TestErrnoKinds(unittest.TestCase):
    """ SECURITY>AX25-6: every errno a (forgeable) ICMP error turns into never reopens; per-peer sendto errors
    neither; unknown errors only after AXIP_ERR_REOPEN_S without a working socket call """
    FORGEABLE = ('ECONNREFUSED', 'EHOSTUNREACH', 'ENETUNREACH', 'EHOSTDOWN', 'ENONET', 'EPROTO', 'EMSGSIZE',
                 'EACCES', 'ENOPROTOOPT', 'EOPNOTSUPP')          # icmp_err_convert / icmpv6_err_convert
    PER_PEER = ('EINVAL', 'EAFNOSUPPORT', 'EDESTADDRREQ')

    def _port(self, err):
        port = AXIP.__new__(AXIP)
        port.port_id = 5
        port.device = mock.Mock()
        port.device.sendto.side_effect = OSError(err, errno.errorcode.get(err, '?'))
        port.device.recvfrom.side_effect = OSError(err, errno.errorcode.get(err, '?'))
        return port

    def _send(self, port):
        frame = types.SimpleNamespace(data_bytes=b'\x00' * 16, axip_add=('192.0.2.40', 10094))
        sec = mock.Mock()
        sec.allow_tx.return_value = True
        with mock.patch.object(ax25Port_AXIP, 'get_security', return_value=sec):
            port._tx_device(frame, multicast=False)

    def test_forgeable_and_per_peer_errnos_never_reopen(self):
        for name in self.FORGEABLE + self.PER_PEER:
            if not hasattr(errno, name):            # ENONET: Linux only (not on macOS)
                continue
            with self.subTest(name):
                port = self._port(getattr(errno, name))
                self._send(port)                   # no AX25DeviceERROR
                port._rx()
                self.assertEqual(port.axip_tx_refused, 1)
                self.assertEqual(getattr(port, 'axip_other_errors', 0), 0)

    def test_broken_socket_errnos_reopen(self):
        for name in ('EBADF', 'ENOTSOCK', 'ENODEV'):
            with self.subTest(name):
                port = self._port(getattr(errno, name))
                with self.assertRaises(AX25DeviceERROR):
                    self._send(port)
                with self.assertRaises(AX25DeviceERROR):
                    port._rx()

    def test_unknown_errno_dropped_then_safety_net(self):
        port = self._port(errno.EIO)
        with mock.patch.object(ax25Port_AXIP, 'AXIP_ERR_REOPEN_S', 0.2):
            self._send(port)
            port._rx()
            self.assertGreaterEqual(port.axip_other_errors, 2)
            time.sleep(0.25)
            with self.assertRaises(AX25DeviceERROR):
                self._send(port)

    def test_rx_working_does_not_hide_tx_failing(self):
        """ SECURITY>AX25-7 NIT-1 a: the idle receive (empty buffer) resets only the RX side; a send side that
        only fails still reaches its own safety net (before: never, every idle poll reset the one timer) """
        port = self._port(errno.EIO)
        port.device.recvfrom.side_effect = BlockingIOError()     # RX fine
        with mock.patch.object(ax25Port_AXIP, 'AXIP_ERR_REOPEN_S', 0.2):
            self._send(port)
            port._rx()
            time.sleep(0.25)
            port._rx()
            with self.assertRaises(AX25DeviceERROR):
                self._send(port)

    def test_a_working_send_resets_the_tx_side(self):
        port = self._port(errno.EIO)
        port.device.recvfrom.side_effect = BlockingIOError()
        with mock.patch.object(ax25Port_AXIP, 'AXIP_ERR_REOPEN_S', 0.2):
            for _ in range(4):
                self._send(port)                       # fails (EIO), dropped
                port.device.sendto.side_effect = None
                self._send(port)                       # works: TX side starts again
                port.device.sendto.side_effect = OSError(errno.EIO, 'EIO')
                time.sleep(0.1)


class TestBindCheck(unittest.TestCase):
    """ SECURITY>AX25-7 NIT-1 b: the bound address gone (fixed address, ISP reconnect, new DHCP lease) """

    def _port(self, host):
        port = AXIP.__new__(AXIP)
        port.port_id = 5
        port._port_param = (host, 10093)
        port.device = mock.Mock()
        port.device.recvfrom.side_effect = BlockingIOError()
        return port

    def _probe_raises(self, err):
        probe = mock.Mock()
        probe.bind.side_effect = OSError(err, errno.errorcode.get(err, '?'))
        fake = types.SimpleNamespace(**{k: getattr(socket, k) for k in dir(socket) if not k.startswith('__')})
        fake.socket = mock.Mock(return_value=probe)
        return mock.patch.object(ax25Port_AXIP, 'socket', fake), probe

    def test_address_gone_is_a_device_loss(self):
        port = self._port('192.0.2.50')
        patcher, probe = self._probe_raises(errno.EADDRNOTAVAIL)
        with patcher, self.assertRaises(AX25DeviceERROR):
            port._rx()
        probe.close.assert_called_once()

    def test_checked_only_every_interval(self):
        port = self._port('192.0.2.50')
        patcher, probe = self._probe_raises(errno.EADDRNOTAVAIL)
        port._axip_bind_check_t = time.monotonic() + 30
        with patcher:
            for _ in range(5):
                port._rx()                     # not due: no probe
        probe.bind.assert_not_called()

    def test_wildcard_and_other_errors_never(self):
        for host, err in (('', errno.EADDRNOTAVAIL), ('0.0.0.0', errno.EADDRNOTAVAIL), ('192.0.2.50', errno.EACCES)):
            with self.subTest(host=host, err=err):
                port = self._port(host)
                patcher, _probe = self._probe_raises(err)
                with patcher:
                    port._rx()                 # no AX25DeviceERROR

    def test_host_name_not_probed(self):
        """ SECURITY>AX25-12 NIT: a host name would make bind() ask DNS in the port thread: no probe """
        port = self._port('md-host.example')
        patcher, probe = self._probe_raises(errno.EADDRNOTAVAIL)
        with patcher:
            port._rx()
        probe.bind.assert_not_called()

    def test_real_local_address_passes(self):
        port = self._port('127.0.0.1')
        port._rx()                             # a real probe bind on 127.0.0.1:0
        self.assertGreater(port._axip_bind_check_t, time.monotonic())

    def test_after_open_no_probe_at_once(self):
        """ init() sets the next check: the bind has just worked """
        port = make_port(AXIP, port_cfg(7, 'AXIP', ('127.0.0.1', 0), parm_axip_watch=False))
        self.addCleanup(port.close_device)
        self.assertGreater(port._axip_bind_check_t, time.monotonic() + 20)


class TestHostNames(unittest.TestCase):
    """ H1: no DNS lookup per frame in the port thread (before: get_ip_by_hostname for every frame) """

    def _port(self):
        port = AXIP.__new__(AXIP)
        port.port_id = 5
        port.device = mock.Mock()
        return port

    def _send(self, port, host):
        frame = types.SimpleNamespace(data_bytes=b'\x00' * 16, axip_add=(host, 10094))
        sec = mock.Mock()
        sec.allow_tx.return_value = True
        with mock.patch.object(ax25Port_AXIP, 'get_security', return_value=sec):
            port._tx_device(frame, multicast=False)
        return frame

    def test_slow_lookup_does_not_block_and_is_cached(self):
        release = threading.Event()
        calls = []

        def slow(host):
            calls.append(host)
            release.wait(5)
            return '192.0.2.30'
        port = self._port()
        with mock.patch.object(ax25Port_AXIP, 'get_ip_by_hostname', side_effect=slow):
            start = time.monotonic()
            for _ in range(20):
                self._send(port, 'md-peer.example')
            self.assertLess(time.monotonic() - start, 1.0)      # the port thread never waits for DNS
            port.device.sendto.assert_not_called()               # not known yet: dropped
            release.set()
            self.assertTrue(wait_for(lambda: not port._axip_dns_pending, 3))
            for _ in range(20):
                self._send(port, 'md-peer.example')
        self.assertEqual(calls, ['md-peer.example'])              # one lookup for 40 frames
        self.assertEqual(port.device.sendto.call_count, 20)
        self.assertEqual(port.device.sendto.call_args[0][1], ('192.0.2.30', 10094))

    def test_ip_literal_without_lookup(self):
        port = self._port()
        with mock.patch.object(ax25Port_AXIP, 'get_ip_by_hostname', side_effect=AssertionError('no lookup')):
            self._send(port, '192.0.2.31')
        port.device.sendto.assert_called_once()

    def test_unknown_host_dropped_and_not_asked_again_at_once(self):
        calls = []
        port = self._port()
        with mock.patch.object(ax25Port_AXIP, 'get_ip_by_hostname', side_effect=lambda h: calls.append(h) or ''):
            self._send(port, 'md-gone.example')
            self.assertTrue(wait_for(lambda: not port._axip_dns_pending, 3))
            for _ in range(10):
                self._send(port, 'md-gone.example')
        self.assertEqual(calls, ['md-gone.example'])
        port.device.sendto.assert_not_called()


if __name__ == '__main__':
    unittest.main()
