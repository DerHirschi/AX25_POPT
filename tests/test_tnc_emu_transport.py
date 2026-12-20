"""DEV-TNC T3: client transports of the TNC2 emulator (TCP, PTY, serial)."""
import os
import select
import shutil
import socket
import tempfile
import time
import unittest

from ax25.ax25_ports.tnc_emu.transport import (
    TcpTransport, PtyTransport, SerialTransport, TransportError, make_transport, parse_ser_format,
    probe_expect, whitelist_active,
)


class FakeAdmin:
    def __init__(self, whitelist):
        self.whitelist = whitelist

    def get_cfg(self):
        return {'whitelist': {'tnc_emu': self.whitelist}}


class FakeSecurity:
    active = True

    def __init__(self, whitelist=None, accept=True, probe_ok=True):
        self.admin = FakeAdmin(whitelist or {'enabled': False, 'nets': []})
        self._accept = accept
        self._probe_ok = probe_ok
        self.banned = False
        self.tx_ok = True
        self.calls = []

    def register_service(self, *args, **kwargs):
        self.calls.append(('register',) + args)

    def unregister_service(self, *args, **kwargs):
        self.calls.append(('unregister',) + args)

    def accept(self, service, ip, port_id=-1):
        self.calls.append(('accept', ip))
        return self._accept

    def allow(self, service, ip):
        return not self.banned

    def allow_tx(self, service, ip):
        return self.tx_ok

    def check_data(self, service, ip, data, expect='any', port_id=-1):
        self.calls.append(('check', bytes(data), expect))
        return self._probe_ok

    def count(self, *args, **kwargs):
        pass


def poll_until(transport, cond, limit=2.0):
    data = b''
    end = time.monotonic() + limit
    while time.monotonic() < end:
        data += transport.poll(0.02)
        if cond(data):
            break
    return data


class TestHelpers(unittest.TestCase):
    def test_parse_ser_format(self):
        self.assertEqual(parse_ser_format('8N1'), (8, 'N', 1))
        self.assertEqual(parse_ser_format('7e2'), (7, 'E', 2))
        self.assertEqual(parse_ser_format('8N1.5'), (8, 'N', 1.5))
        self.assertEqual(parse_ser_format(''), (8, 'N', 1))
        for bad in ('9N1', '8X1', '8N3', '8N'):
            with self.assertRaises(ValueError, msg=bad):
                parse_ser_format(bad)

    def test_probe_expect(self):
        self.assertEqual(probe_expect('kiss', 10, b'\xc0\x00'), 'kiss')
        self.assertEqual(probe_expect('terminal', 10, b'\x1bJHOST1\r'), 'any')
        self.assertIsNone(probe_expect('host', 10, b'\x05\x01\x00G'))      # would look like SOCKS5
        self.assertIsNone(probe_expect('host', 10, b'\xff\x01\x00G'))
        self.assertEqual(probe_expect('host', 10, b'\x16\x03\x01\x00'), 'any')   # TLS

    def test_whitelist_active(self):
        self.assertFalse(whitelist_active(FakeSecurity()))
        self.assertFalse(whitelist_active(FakeSecurity({'enabled': True, 'nets': []})))
        self.assertTrue(whitelist_active(FakeSecurity({'enabled': True, 'nets': [{'net': '192.0.2.0/24'}]})))

    def test_make_transport(self):
        self.assertIsInstance(make_transport({'transport': 'pty'}), PtyTransport)
        self.assertIsInstance(make_transport({}), TcpTransport)
        with self.assertRaises(TransportError):
            make_transport({'transport': 'usb'})


class TestTcp(unittest.TestCase):
    def setUp(self):
        self.sec = FakeSecurity()
        self.events = []
        self.t = TcpTransport({'tcp_bind': '127.0.0.1', 'tcp_port': 0}, port_id=3, security=self.sec)
        self.t.on_client = lambda c, p: self.events.append((c, p))
        self.t.open()
        self.addr = self.t.local_address
        self.socks = []

    def tearDown(self):
        for sock in self.socks:
            sock.close()
        self.t.close()

    def client(self):
        sock = socket.create_connection(self.addr, timeout=2)
        self.socks.append(sock)
        return sock

    def test_round_trip(self):
        c = self.client()
        poll_until(self.t, lambda d: self.t.connected)
        self.assertEqual(self.events, [(True, '127.0.0.1')])
        c.sendall(b'\x00\x01\x00G')
        self.assertEqual(poll_until(self.t, lambda d: len(d) >= 4), b'\x00\x01\x00G')
        self.assertTrue(self.t.write(b'\x00\x00'))
        self.assertEqual(c.recv(10), b'\x00\x00')
        c.close()
        poll_until(self.t, lambda d: not self.t.connected)
        self.assertEqual(self.events[-1], (False, ''))
        self.assertFalse(self.t.write(b'x'))

    def test_second_client_refused(self):
        self.client()
        poll_until(self.t, lambda d: self.t.connected)
        second = self.client()
        poll_until(self.t, lambda d: self.t.refused)
        self.assertEqual(self.t.refused, 1)
        second.settimeout(2)
        self.assertEqual(second.recv(10), b'')
        self.assertTrue(self.t.connected)

    def test_security_refuses(self):
        self.sec._accept = False
        c = self.client()
        poll_until(self.t, lambda d: self.t.refused)
        c.settimeout(2)
        self.assertEqual(c.recv(10), b'')
        self.assertFalse(self.t.connected)

    def test_foreign_protocol_closes(self):
        self.sec._probe_ok = False
        c = self.client()
        poll_until(self.t, lambda d: self.t.connected)
        c.sendall(b'GET / HTTP/1.1\r\n\r\n')
        poll_until(self.t, lambda d: not self.t.connected)
        self.assertFalse(self.t.connected)
        self.assertEqual(self.sec.calls[-1][2], 'any')

    def test_probe_skipped_for_hostmode_block(self):
        self.sec._probe_ok = False
        self.t.probe = lambda head: probe_expect('host', 10, head)
        c = self.client()
        poll_until(self.t, lambda d: self.t.connected)
        c.sendall(b'\x05\x01\x00G\x00\x01\x00G')
        self.assertEqual(len(poll_until(self.t, lambda d: len(d) >= 8)), 8)
        self.assertTrue(self.t.connected)

    def test_banned_client_dropped(self):
        self.client()
        poll_until(self.t, lambda d: self.t.connected)
        self.sec.banned = True
        self.t.poll(0.01)
        self.assertFalse(self.t.connected)

    def test_non_local_bind_needs_whitelist(self):
        t = TcpTransport({'tcp_bind': '0.0.0.0', 'tcp_port': 0}, security=FakeSecurity())
        with self.assertRaises(TransportError):
            t.open()
        sec = FakeSecurity({'enabled': True, 'nets': [{'net': '192.0.2.0/24'}]})
        t = TcpTransport({'tcp_bind': '0.0.0.0', 'tcp_port': 0}, security=sec)
        t.open()
        t.close()
        self.assertEqual([c[0] for c in sec.calls], ['register', 'unregister'])


@unittest.skipUnless(hasattr(os, 'openpty'), 'no PTY on this system')
class TestPty(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.link = os.path.join(self.tmp, 'tnc', 'ttyPOPT0')
        self.t = PtyTransport({'pty_link': self.link})
        self.t.open()
        self.fds = []

    def tearDown(self):
        for fd in self.fds:
            try:
                os.close(fd)
            except OSError:
                pass
        self.t.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def open_client(self, path=None):
        fd = os.open(path or self.t.slave_name, os.O_RDWR | os.O_NOCTTY)
        self.fds.append(fd)
        return fd

    def test_link_and_mode(self):
        self.assertTrue(os.path.islink(self.link))
        self.assertEqual(os.path.realpath(self.link), os.path.realpath(self.t.slave_name))
        self.assertEqual(os.stat(self.t.slave_name).st_mode & 0o777, 0o600)
        self.t.close()
        self.assertFalse(os.path.lexists(self.link))

    def test_no_client_no_data(self):
        self.assertEqual(self.t.poll(0.01), b'')
        self.assertFalse(self.t.connected)
        self.assertFalse(self.t.write(b'x'))

    def test_round_trip_raw(self):
        fd = self.open_client(self.link)
        os.write(fd, b'\x1bJHOST1\r\x00\x01\x00G')
        data = poll_until(self.t, lambda d: len(d) >= 12)
        self.assertEqual(data, b'\x1bJHOST1\r\x00\x01\x00G')      # raw: no CR/LF mapping, no echo
        self.assertTrue(self.t.connected)
        self.assertTrue(self.t.write(b'\x00\x00\r\n'))
        select.select([fd], [], [], 2)
        self.assertEqual(os.read(fd, 10), b'\x00\x00\r\n')
        os.close(fd)
        self.fds.remove(fd)
        poll_until(self.t, lambda d: not self.t.connected)
        self.assertFalse(self.t.connected)

    def test_existing_file_not_replaced(self):
        path = os.path.join(self.tmp, 'plain')
        with open(path, 'w') as f:
            f.write('keep')
        t = PtyTransport({'pty_link': path})
        t.open()
        t.close()
        with open(path) as f:
            self.assertEqual(f.read(), 'keep')


class TestSerial(unittest.TestCase):
    def test_loop_device(self):
        events = []
        t = SerialTransport({'ser_dev': 'loop://', 'ser_baud': 9600, 'ser_format': '8N1'})
        t.on_client = lambda c, p: events.append(c)
        t.open()
        self.assertTrue(t.connected)
        self.assertTrue(t.write(b'\x00\x01\x00G'))
        self.assertEqual(poll_until(t, lambda d: len(d) >= 4), b'\x00\x01\x00G')
        t.close()
        self.assertEqual(events, [True, False])
        self.assertFalse(t.write(b'x'))

    def test_bad_device(self):
        t = SerialTransport({'ser_dev': '/nonexistent/ttyX'})
        with self.assertRaises(TransportError):
            t.open()
        with self.assertRaises(TransportError):
            SerialTransport({}).open()

    def test_reopen_after_loss(self):
        now = [0.0]
        t = SerialTransport({'ser_dev': 'loop://'}, clock=lambda: now[0])
        t.open()
        t._lost(OSError('gone'))
        self.assertFalse(t.connected)
        t.poll(0)
        self.assertFalse(t.connected)
        now[0] = 10.0
        t.poll(0)
        self.assertTrue(t.connected)
        t.close()


if __name__ == '__main__':
    unittest.main()
