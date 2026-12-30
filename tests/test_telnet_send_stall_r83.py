"""
R83 Mac M4: (1) a telnet client that never reads ends its session even when the output buffer limit
(MAX_OUT_BUF) is never reached - the server pauses reading a busy session's input, so no new output comes, and
with the large send buffers of macOS the session hung (test_telnet_edge_cases.TestFlood red on the Mac). Now:
not one byte out for SEND_STALL_S -> ended ('stalled'), on every OS. (2) Keepalive on macOS sets its idle time
with TCP_KEEPALIVE (there is no TCP_KEEPIDLE there). Calls MD<n>xxx, loopback only.
"""
import socket
import sys
import time
import unittest
import unittest.mock

from ax25.ax25_ports.telnet import telnet_server
from tests.test_telnet_dauerbetrieb import _Stack, USERS, wait_until
from tests.test_telnet_port import Client


class FullKernel:
    """ the session's socket, but the kernel takes no more output (a client that never reads, its buffers full).
        macOS keeps SO_RCVBUF at 256 KiB when it is set after connect, and the slow test Mac makes little output:
        the real buffers would not fill within the test """
    def __init__(self, sock):
        self._sock = sock

    def send(self, data):
        raise BlockingIOError

    def __getattr__(self, name):
        return getattr(self._sock, name)


class TestStall(_Stack):
    def test_never_reading_client_without_overflow_is_ended(self):
        c = Client(self.addr)
        c.sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4096)
        c.read_until(b'Call: ')
        c.send(USERS[2].encode() + b'\r\n')
        self.assertIsNotNone(c.read_until(b')>', timeout=10))
        (session,) = [s for s in self.port.server.sessions() if s.call == USERS[2]]
        session.sock = FullKernel(session.sock)
        # the buffer limit far above what the test produces: only the stall limit can end it
        with unittest.mock.patch.object(telnet_server, 'MAX_OUT_BUF', 64 * 1024 * 1024), \
                unittest.mock.patch.object(telnet_server, 'SEND_STALL_S', 2.0), \
                self.assertLogs('PoPT', 'INFO') as logs:
            end = time.time() + 20
            while time.time() < end and self.port.session_count():
                try:
                    c.sock.settimeout(0.5)
                    c.sock.send(b'?\r\n' * 20)                            # lots of output, never read
                except OSError:
                    pass                                                   # the server reads no more input
                time.sleep(0.05)
            self.assertTrue(wait_until(lambda: self.port.session_count() == 0, 15), 'session not ended')
        self.assertIn('reads nothing', ' '.join(logs.output))
        c.close()
        self.assert_all_gone()


class TestKeepaliveMac(unittest.TestCase):
    @unittest.skipUnless(sys.platform == 'darwin' and hasattr(socket, 'TCP_KEEPALIVE'), 'macOS only')
    def test_idle_time_set_on_darwin(self):
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.addCleanup(sock.close)
        telnet_server.set_keepalive(sock)
        self.assertNotEqual(sock.getsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE), 0)     # BSD: a bit, not 1
        opt = getattr(socket, 'TCP_KEEPIDLE', None) or socket.TCP_KEEPALIVE
        self.assertEqual(sock.getsockopt(socket.IPPROTO_TCP, opt), telnet_server.KEEPALIVE_IDLE)

    def test_darwin_option_only_on_darwin(self):
        with unittest.mock.patch.object(sys, 'platform', 'linux'):
            self.assertIsNone(telnet_server.keepidle_darwin())
        with unittest.mock.patch.object(sys, 'platform', 'darwin'), \
                unittest.mock.patch.object(socket, 'TCP_KEEPALIVE', 0x10, create=True):
            self.assertEqual(telnet_server.keepidle_darwin(), 0x10)


if __name__ == '__main__':
    unittest.main()
