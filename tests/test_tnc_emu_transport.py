"""DEV-TNC T3: client transports of the TNC2 emulator (TCP, PTY, serial)."""
import os
import select
import shutil
import socket
import tempfile
import time
import unittest
from unittest import mock

from ax25.ax25_ports.tnc_emu.transport import (
    TcpTransport, PtyTransport, SerialTransport, TransportError, make_transport, parse_ser_format,
    probe_expect, whitelist_active, http_verdict, http_request_line,
)


class FakeAdmin:
    def __init__(self, whitelist):
        self.whitelist = whitelist

    def get_cfg(self):
        return {'whitelist': {'tnc_emu': self.whitelist}}


class FakeSecurity:
    active = True
    enabled = True          # is_active(): the master switch of the security system

    def __init__(self, whitelist=None, accept=True, probe_ok=True):
        self.admin = FakeAdmin(whitelist or {'enabled': False, 'nets': []})
        self._accept = accept
        self._probe_ok = probe_ok
        self.banned = False
        self.tx_ok = True
        self.calls = []

    def is_active(self):
        return self.enabled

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

    def report(self, service, ip, kind, port_id=-1, **detail):
        self.calls.append(('report', kind, detail.get('probe')))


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
        off = FakeSecurity({'enabled': True, 'nets': [{'net': '192.0.2.0/24'}]})
        off.enabled = False                 # HAERTE R40: system switched off, 'active' still True
        self.assertFalse(whitelist_active(off))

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
        c.sendall(b'SSH-2.0-OpenSSH_9.6\r\n')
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

    def _http_closed(self, chunks):
        c = self.client()
        poll_until(self.t, lambda d: self.t.connected)
        got = b''
        for chunk in chunks:
            c.sendall(chunk)
            got += poll_until(self.t, lambda d: not self.t.connected, 0.2)
        got += poll_until(self.t, lambda d: not self.t.connected)
        return got

    def test_browser_post_long_path_closes(self):
        """ review R19f 4.3: path > 256 bytes, ESC lines in the body; nothing reaches the session """
        request = (b'POST /' + b'a' * 300 + b' HTTP/1.1\r\nHost: 127.0.0.1:10093\r\nOrigin: null\r\n'
                   b'Content-Type: text/plain\r\nContent-Length: 40\r\n\r\n'
                   b'\r\x1bI MD1ABC\r\x1bS1\r\x1bC MD9XYZ\rhello\r')
        got = self._http_closed([request])
        self.assertEqual(got, b'')
        self.assertFalse(self.t.connected)
        self.assertEqual(self.t.http_refused, 1)
        self.assertIn(('report', 'protocol_probe', 'http'), self.sec.calls)

    def test_request_line_split_over_reads(self):
        got = self._http_closed([b'P', b'OS', b'T ', b'/x'])
        self.assertEqual(got, b'')
        self.assertEqual(self.t.http_refused, 1)

    def test_absolute_form_and_options(self):
        self.assertTrue(http_verdict(b'GET http://127.0.0.1/ HTTP/1.1'))
        self.assertTrue(http_verdict(b'OPTIONS * HTTP/1.1'))
        self.assertIsNone(http_verdict(b'GET htt'))
        self.assertIsNone(http_verdict(b'OPTI'))
        self.assertFalse(http_verdict(b'GET file.txt'))         # TF terminal text, not a request line
        self.assertFalse(http_verdict(b'get /x'))               # methods are case-sensitive
        self.assertFalse(http_verdict(b'\x00\x01\x00G'))
        self.assertFalse(http_verdict(b'\x1bI MD1ABC\r'))

    def test_leading_empty_lines(self):
        """ review R19g TNC-S5: empty lines before the request line do not hide it """
        self.assertTrue(http_verdict(b'\r\n\r\nPOST /x'))
        self.assertIsNone(http_verdict(b'\r\n'))
        self.assertFalse(http_verdict(b'\r\x1bI MD1ABC\r'))
        self.assertFalse(http_verdict(b'\n\x01\x00G'))                 # hostmode block on channel 10
        got = self._http_closed([b'\r\n' * 100, b'POST /' + b'a' * 300 + b' HTTP/1.1\r\nHost: x\r\n\r\n'])
        self.assertEqual(got, b'')
        self.assertEqual(self.t.http_refused, 1)

    def test_leading_cr_then_request_line(self):
        """ CR first must not count as binary start: the scan stays on (D2: request lines at a line start) """
        got = self._http_closed([b'\rhallo\r\nPOST /x HTTP/1.1\r\nOrigin: null\r\n\r\n\x1bC MD9XYZ\r'])
        self.assertNotIn(b'MD9XYZ', got)
        self.assertFalse(self.t.connected)

    def test_terminal_starting_with_cr_passes(self):
        c = self.client()
        poll_until(self.t, lambda d: self.t.connected)
        c.sendall(b'\r')
        self.assertEqual(poll_until(self.t, lambda d: d, 0.2), b'')          # held: could be an empty line
        c.sendall(b'\x1bI MD1ABC\r')
        self.assertEqual(poll_until(self.t, lambda d: d.endswith(b'MD1ABC\r')), b'\r\x1bI MD1ABC\r')
        self.assertTrue(self.t.connected)

    def test_later_request_line_split_over_reads_closes(self):
        """ D2 (SECURITY>TNC-6): a request line at a line start later in the session, split over two reads """
        got = self._http_closed([b'hallo\r', b'\nGET /ind', b'ex.html HTTP/1.1\r\n\r\n\x1bC MD9XYZ\r'])
        self.assertNotIn(b'MD9XYZ', got)
        self.assertFalse(self.t.connected)
        self.assertEqual(self.t.http_refused, 1)
        self.assertIn(('report', 'protocol_probe', 'http'), self.sec.calls)

    def test_typed_header_words_pass(self):
        """ D2 counter checks: header lines alone and a request line in the middle of a line do not close """
        c = self.client()
        poll_until(self.t, lambda d: self.t.connected)
        text = b'hallo\rHost: x\rOrigin: y\rReferer: z\rhallo GET / HTTP/1.1\rFOO /x HTTP/1.1\r\x1bI MD1ABC\r'
        c.sendall(text)
        self.assertEqual(poll_until(self.t, lambda d: d.endswith(b'MD1ABC\r')), text)
        self.assertTrue(self.t.connected)
        self.assertEqual(self.t.http_refused, 0)

    def test_terminal_and_hostmode_pass(self):
        c = self.client()
        poll_until(self.t, lambda d: self.t.connected)
        c.sendall(b'G')                                         # held: could become "GET /"
        self.assertEqual(poll_until(self.t, lambda d: d, 0.2), b'')
        c.sendall(b'ood morning\r\x1bI MD1ABC\r')
        self.assertEqual(poll_until(self.t, lambda d: d.endswith(b'MD1ABC\r')),
                         b'Good morning\r\x1bI MD1ABC\r')
        self.assertTrue(self.t.connected)
        self.assertTrue(http_request_line(b'POST /x HTTP/1.1'))
        self.assertTrue(http_request_line(b'OPTIONS * HTTP/2'))
        self.assertFalse(http_request_line(b'post /x HTTP/1.1'))          # methods in capitals as a browser sends
        self.assertFalse(http_request_line(b'hallo GET / HTTP/1.1'))
        self.assertFalse(http_request_line(b'Host: x'))
        c.close()
        poll_until(self.t, lambda d: not self.t.connected)
        c = self.client()
        poll_until(self.t, lambda d: self.t.connected)
        block = b'\x01\x00\x0b\nHost: abc\r\n'                  # hostmode data, binary start: no scan
        c.sendall(block)
        self.assertEqual(poll_until(self.t, lambda d: len(d) >= len(block)), block)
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

    def test_reopen_failure_is_logged_throttled(self):
        """ AP-10 A3: a device that does not open again gave no log line, the port looked dead """
        from cfg import log_helpers
        now = [0.0]
        t = SerialTransport({'ser_dev': '/nonexistent/ttyG3'}, clock=lambda: now[0])
        t.port_id = 77
        with mock.patch.object(log_helpers, '_THROTTLE', log_helpers.Throttle(60.0)):
            with self.assertLogs('PoPT', 'WARNING') as logs:
                for n in range(5):
                    now[0] = n * 10.0
                    t.poll(0)
        lines = [r for r in logs.output if 'open failed' in r]
        self.assertEqual(len(lines), 1)                     # throttled: 5 failures, one line
        self.assertIn('/nonexistent/ttyG3', lines[0])
        self.assertEqual(t._open_fails, 5)
        t.device = 'loop://'
        now[0] = 100.0
        with self.assertLogs('PoPT', 'INFO') as logs:
            t.poll(0)
        self.assertTrue(t.connected)
        self.assertTrue(any('open again after 5' in r for r in logs.output))
        t.close()


if __name__ == '__main__':
    unittest.main()
