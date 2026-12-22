"""DEV-TNC: hardening review R40 of the TNC2 emulator (SECURITY>TNC-4 MUSS-4, SOLL-1, SOLL-2, SOLL-7)."""
import os
import socket
import time
import unittest
from unittest import mock

from ax25.ax25_ports.tnc_emu import transport as T
from ax25.ax25_ports.tnc_emu.channels import CH0_STATUS_MAX
from ax25.ax25_ports.tnc_emu.session import TncSession, CH_RX_MAX
from ax25.ax25_ports.tnc_emu.tf_text import EV_CONNECTED, EV_DISCONNECTED
from tests.test_tnc_emu_transport import FakeSecurity, poll_until
from tests.tnc_emu_fake import FakeAdapter, FIXED_TS

WHITELIST = {'enabled': True, 'nets': [{'net': '127.0.0.0/8'}]}


class TestChannelLimit(unittest.TestCase):
    """ MUSS-4: data the client does not take never grows the channel queue without a limit. """

    def setUp(self):
        self.a = FakeAdapter()
        self.s = TncSession(self.a, {'channels': 2, 'start_mode': 'host', 'mycalls': ['MD1ABC']},
                            clock=lambda: FIXED_TS)
        self.s.client_connected(True)
        self.s.incoming_connect('MD1ABC', 'MD2XYZ')
        self.s.on_link_event(1, EV_CONNECTED, 'MD2XYZ')

    def test_flood_cuts_the_link(self):
        block = b'x' * 256
        with self.assertLogs('PoPT', 'WARNING'):
            for _ in range(CH_RX_MAX // 256 + 10):
                self.s.on_rx_data(1, block)
        ch = self.s.table.get(1)
        self.assertLessEqual(ch.queue.byte_count(), CH_RX_MAX)
        self.assertEqual(self.a.calls.count(('disconnect', 1)), 1)
        self.assertTrue(ch.overflow)
        self.s.on_link_event(1, EV_DISCONNECTED, 'MD2XYZ')
        self.assertFalse(ch.overflow)

    def test_connect_request_flood_bounded(self):
        for n in range(CH0_STATUS_MAX * 3):
            self.s.note_connect_request(f'MD3A{n % 10}')
        self.assertEqual(len(self.s.table.ch0_status._items), CH0_STATUS_MAX)
        self.assertEqual(self.s.table.ch0_status.dropped, CH0_STATUS_MAX * 2)


class TestTcpHardening(unittest.TestCase):
    def setUp(self):
        self.socks = []
        self.ts = []

    def tearDown(self):
        for sock in self.socks:
            sock.close()
        for t in self.ts:
            t.close()

    def server(self, bind='127.0.0.1', sec=None, port_id=93):
        # own port ids: the log throttle is per port and reason, other tests must not share it
        sec = sec or FakeSecurity()
        t = T.TcpTransport({'tcp_bind': bind, 'tcp_port': 0}, port_id=port_id, security=sec)
        t.open()
        self.ts.append(t)
        return t, sec

    def client(self, t):
        sock = socket.create_connection(('127.0.0.1', t.local_address[1]), timeout=2)
        self.socks.append(sock)
        return sock

    def test_whitelist_checked_on_accept(self):
        # SOLL-1: the whitelist was active at open() and is switched off later
        t, sec = self.server('0.0.0.0', FakeSecurity(dict(WHITELIST)), port_id=91)
        sec.admin.whitelist = {'enabled': False, 'nets': []}
        self.client(t)
        with self.assertLogs('PoPT', 'WARNING') as cm:
            poll_until(t, lambda d: t.refused)
        self.assertEqual(t.refused, 1)
        self.assertFalse(t.connected)
        self.assertIn('no active whitelist', cm.output[0])
        self.assertNotIn('127.0.0.1', cm.output[0])                     # SOLL-2: IP masked

    def test_refused_lines_throttled(self):
        t, _sec = self.server(sec=FakeSecurity(accept=False), port_id=92)
        with self.assertLogs('PoPT', 'WARNING') as cm:
            for _ in range(5):
                self.client(t)
                poll_until(t, lambda d, n=t.refused: t.refused > n)
        self.assertEqual(t.refused, 5)
        self.assertEqual(sum('refused (security)' in line for line in cm.output), 1)

    def test_write_never_blocks_slow_client_closed(self):
        # SOLL-7: a client that does not read: write() returns at once, above TX_PENDING_MAX it is closed
        t, _sec = self.server()
        sock = self.client(t)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4096)
        poll_until(t, lambda d: t.connected)
        chunk = b'y' * 16384
        start = time.monotonic()
        with self.assertLogs('PoPT', 'WARNING') as cm:
            for _ in range(2000):
                if not t.write(chunk):
                    break
        self.assertLess(time.monotonic() - start, 2.0)
        self.assertFalse(t.connected)
        self.assertIn('does not read', cm.output[-1])

    def test_stalled_client_closed(self):
        t, _sec = self.server()
        sock = self.client(t)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4096)
        poll_until(t, lambda d: t.connected)
        while t.connected and not t._out:
            t.write(b'z' * 8192)
        self.assertTrue(t._out)
        with mock.patch.object(T, 'TX_STALL_S', 0.05), self.assertLogs('PoPT', 'WARNING'):
            poll_until(t, lambda d: not t.connected, limit=2.0)
        self.assertFalse(t.connected)

    def test_pending_data_goes_out_with_poll(self):
        t, _sec = self.server()
        sock = self.client(t)
        poll_until(t, lambda d: t.connected)
        t._out += b'later'
        t.poll(0.01)
        sock.settimeout(2)
        self.assertEqual(sock.recv(10), b'later')


@unittest.skipUnless(hasattr(os, 'openpty'), 'no PTY on this system')
class TestPtyHardening(unittest.TestCase):
    def test_write_never_blocks(self):
        t = T.PtyTransport({})
        t.open()
        fd = os.open(t.slave_name, os.O_RDWR | os.O_NOCTTY)
        try:
            os.write(fd, b'x')
            poll_until(t, lambda d: t.connected)
            start = time.monotonic()
            results = [t.write(b'p' * 8192) for _ in range(40)]       # nobody reads the slave
            self.assertLess(time.monotonic() - start, 1.0)
            self.assertIn(False, results)                              # above TX_PENDING_MAX: dropped
            self.assertLessEqual(len(t._out), T.TX_PENDING_MAX)
        finally:
            os.close(fd)
            t.close()


if __name__ == '__main__':
    unittest.main()
