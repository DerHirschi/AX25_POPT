"""Fehlerjagd R42 B3 (DEV-TNC): TNC2 emulator TCP, a client reconnects quickly.

The old client sent its last bytes and closed; the new client connected before the next poll. recv() gave
the pending bytes (the EOF only with the next recv), so the old client was still there and the new one was
refused as a second client. The new client is now taken in the round after the old one is gone.
"""
import socket
import time
import unittest

from ax25.ax25_ports.tnc_emu.transport import TcpTransport
from tests.test_tnc_emu_transport import FakeSecurity, poll_until


class TestQuickReconnect(unittest.TestCase):
    def setUp(self):
        self.t = TcpTransport({'tcp_bind': '127.0.0.1', 'tcp_port': 0}, port_id=3, security=FakeSecurity())
        self.t.open()
        self.addCleanup(self.t.close)
        self.addr = self.t.local_address
        self.socks = []
        self.addCleanup(lambda: [s.close() for s in self.socks])

    def client(self):
        sock = socket.create_connection(self.addr, timeout=2)
        self.socks.append(sock)
        return sock

    def test_last_bytes_close_and_new_client_in_one_gap(self):
        old = self.client()
        poll_until(self.t, lambda d: self.t.connected)
        old.sendall(b'\x00\x01')                    # last bytes of the old client
        old.close()
        new = self.client()                         # before the port thread polls again
        new.sendall(b'\x00\x01\x00G')
        time.sleep(0.1)
        data = poll_until(self.t, lambda d: d.endswith(b'\x00\x01\x00G'))
        self.assertTrue(data.endswith(b'\x00\x01\x00G'), data)
        self.assertEqual(self.t.refused, 0)
        self.assertTrue(self.t.connected)
        self.assertTrue(self.t.write(b'ok'))
        self.assertEqual(new.recv(10), b'ok')

    def test_second_client_still_refused_while_the_first_stays(self):
        first = self.client()
        poll_until(self.t, lambda d: self.t.connected)
        first.sendall(b'\x00\x01\x00G')
        second = self.client()
        time.sleep(0.1)
        poll_until(self.t, lambda d: self.t.refused, limit=3)
        self.assertEqual(self.t.refused, 1)
        second.settimeout(2)
        self.assertEqual(second.recv(10), b'')
        self.assertTrue(self.t.connected)


if __name__ == '__main__':
    unittest.main()
