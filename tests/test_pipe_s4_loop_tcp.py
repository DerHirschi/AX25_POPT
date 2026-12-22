"""Pipe S4 (PRIO 60, P3b step 2): one PipeLoop for all pipes, TCP server and TCP client backends.
Real sockets on 127.0.0.1 with ports from the OS, fake security, fake clock for the backoff. The loop runs round by
round in the test (run_once), one test runs it as a thread. Covers: data both ways, greeting and c_text, the server
keeps listening when the client leaves (DOKU>CORE-2), security refuse, back-pressure without loss, bind retry,
client reconnect with backoff (S2), a broken backend does not stop the loop."""
import os
import shutil
import socket
import tempfile
import time
import unittest
from unittest import mock

from core.pipe import loop as loop_mod
from core.pipe.loop import PipeLoop
from core.pipe.buffers import LIMIT_MIN
from core.pipe.backends.base import Backend
from core.pipe.backends.file_dev import FileBackend
from core.pipe.backends.tcp_client import TcpClientBackend
from core.pipe.backends.tcp_server import TcpServerBackend


class _Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


class _Sec:
    def __init__(self, accept=True):
        self.ok = accept
        self.counted = [0, 0]

    def register_service(self, *a, **k):
        pass

    def unregister_service(self, *a, **k):
        self.unregistered = True

    def notice(self, *a, **k):
        return 0

    def accept(self, *a, **k):
        return self.ok

    def allow(self, *a, **k):
        return True

    def allow_tx(self, *a, **k):
        return True

    def check_data(self, *a, **k):
        return True

    def count(self, svc, ip, rx=0, tx=0, port_id=-1):
        self.counted[0] += rx
        self.counted[1] += tx


def _free_port():
    s = socket.socket()
    s.bind(('127.0.0.1', 0))
    port = s.getsockname()[1]
    s.close()
    return port


class _Base(unittest.TestCase):
    def setUp(self):
        self.clock = _Clock()
        self.loop = PipeLoop(clock=self.clock, start_thread=False)      # the test drives run_once()
        self.addCleanup(self.loop.stop)
        lp = mock.patch.object(loop_mod, 'logger')
        lp.start()
        self.addCleanup(lp.stop)
        self.socks = []
        self.addCleanup(self._close_socks)

    def _close_socks(self):
        for s in self.socks:
            try:
                s.close()
            except OSError:
                pass

    def spin(self, cond, rounds=400):
        for _ in range(rounds):
            self.loop.run_once(0.01)
            if cond():
                return True
        return cond()

    def client(self, port):
        c = socket.create_connection(('127.0.0.1', port), timeout=2)
        self.socks.append(c)
        return c

    @staticmethod
    def recv_all(sock, n, timeout=2.0):
        sock.settimeout(0.05)
        out, end = b'', time.monotonic() + timeout
        while len(out) < n and time.monotonic() < end:
            try:
                data = sock.recv(65536)
            except socket.timeout:
                continue
            if not data:
                break
            out += data
        return out


class TestTcpServer(_Base):
    def server(self, **kw):
        self.port = _free_port()
        kw.setdefault('security', _Sec())
        be = TcpServerBackend('127.0.0.1', self.port, port_id=1, clock=self.clock, **kw)
        with mock.patch('core.pipe.backends.tcp_server.warn_pipe_server_not_loopback'):
            ch = self.loop.add(be, name='srv')
            self.loop.run_once(0)
        return be, ch

    def test_data_both_ways_greeting_and_ctext(self):
        be, ch = self.server(send_at_init=b'HELLO\n', c_text=b'MD1ABC pipe\r')
        self.assertEqual(be.state, 'up')
        c = self.client(self.port)
        self.assertTrue(self.spin(lambda: be.client_connected))
        self.assertTrue(self.spin(lambda: len(ch.to_ax25) >= 12))
        self.assertEqual(ch.to_ax25.get(), b'MD1ABC pipe\r')
        self.assertEqual(self.recv_all(c, 6), b'HELLO\n')
        c.sendall(b'from program')
        self.clock.t += 2                   # no line end: the held start goes on after HEAD_WAIT (R40 SOLL-3)
        self.assertTrue(self.spin(lambda: len(ch.to_ax25) >= 12))
        self.assertEqual(ch.to_ax25.get(), b'from program')
        self.loop.put(ch, b'from air')
        self.spin(lambda: len(ch.to_backend) == 0)
        self.assertEqual(self.recv_all(c, 8), b'from air')

    def test_server_keeps_listening_after_client_left(self):
        be, ch = self.server()
        c1 = self.client(self.port)
        self.assertTrue(self.spin(lambda: be.client_connected))
        c1.close()
        self.assertTrue(self.spin(lambda: not be.client_connected))
        self.assertEqual(be.state, 'up')
        c2 = self.client(self.port)
        self.assertTrue(self.spin(lambda: be.client_connected))
        c2.sendall(b'again')
        self.clock.t += 2                   # no line end: the held start goes on after HEAD_WAIT (R40 SOLL-3)
        self.assertTrue(self.spin(lambda: len(ch.to_ax25) >= 5))
        self.assertEqual((ch.to_ax25.get(), be.clients), (b'again', 2))

    def test_security_refuse_keeps_listening(self):
        sec = _Sec(accept=False)
        be, ch = self.server(security=sec)
        c = self.client(self.port)
        self.spin(lambda: False, rounds=20)
        self.assertFalse(be.client_connected)
        c.settimeout(1)
        self.assertEqual(c.recv(10), b'')                              # closed by the server
        sec.ok = True
        self.client(self.port)
        self.assertTrue(self.spin(lambda: be.client_connected))

    def test_back_pressure_no_loss(self):
        self.port = _free_port()
        be = TcpServerBackend('127.0.0.1', self.port, security=_Sec(), clock=self.clock)
        with mock.patch('core.pipe.backends.tcp_server.warn_pipe_server_not_loopback'):
            ch = self.loop.add(be, limit=LIMIT_MIN)
            self.loop.run_once(0)
        c = self.client(self.port)
        self.assertTrue(self.spin(lambda: be.client_connected))
        sent = os.urandom(64 * 1024)
        c.setblocking(False)
        pos, got = 0, bytearray()
        for _ in range(4000):
            if pos < len(sent):
                try:
                    pos += c.send(sent[pos:pos + 8192])
                except BlockingIOError:
                    pass
            self.loop.run_once(0.002)
            self.assertLessEqual(len(ch.to_ax25), LIMIT_MIN)
            got += ch.to_ax25.get(512)                                 # slow AX.25 side
            if len(got) == len(sent):
                break
        self.assertEqual(bytes(got), sent)
        self.assertEqual(ch.to_ax25.dropped, 0)

    def test_bind_retry_with_backoff(self):
        self.port = _free_port()
        blocker = socket.socket()
        blocker.bind(('127.0.0.1', self.port))
        blocker.listen(1)
        self.socks.append(blocker)
        be = TcpServerBackend('127.0.0.1', self.port, security=_Sec(), clock=self.clock)
        with mock.patch('core.pipe.backends.tcp_server.warn_pipe_server_not_loopback'):
            self.loop.add(be)
            self.loop.run_once(0)
            self.assertEqual(be.state, 'waiting')
            blocker.close()
            self.loop.run_once(0)
            self.assertEqual(be.state, 'waiting')                     # not before the backoff
            self.clock.t += 2
            self.loop.run_once(0)
        self.assertEqual(be.state, 'up')

    def test_without_client_air_data_dropped(self):
        be, ch = self.server()
        self.loop.put(ch, b'nobody listens')
        self.spin(lambda: len(ch.to_backend) == 0)
        self.assertEqual(len(ch.to_backend), 0)


class TestTcpClient(_Base):
    def listener(self):
        srv = socket.socket()
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        srv.bind(('127.0.0.1', 0))
        srv.listen(2)
        srv.settimeout(2)
        self.socks.append(srv)
        return srv, srv.getsockname()[1]

    def test_connect_data_greeting(self):
        srv, port = self.listener()
        be = TcpClientBackend('127.0.0.1', port, send_at_init=b'LOGIN\n', c_text=b'hi\r', clock=self.clock)
        ch = self.loop.add(be)
        self.assertTrue(self.spin(lambda: be.state == 'up'))
        conn, _a = srv.accept()
        self.socks.append(conn)
        self.spin(lambda: False, rounds=5)
        self.assertEqual(self.recv_all(conn, 6), b'LOGIN\n')
        self.assertTrue(self.spin(lambda: len(ch.to_ax25) >= 3))
        self.assertEqual(ch.to_ax25.get(), b'hi\r')
        conn.sendall(b'data')
        self.assertTrue(self.spin(lambda: len(ch.to_ax25) >= 4))
        self.assertEqual(ch.to_ax25.get(), b'data')
        self.loop.put(ch, b'air')
        self.spin(lambda: len(ch.to_backend) == 0)
        self.assertEqual(self.recv_all(conn, 3), b'air')

    def test_reconnect_after_server_closed(self):
        srv, port = self.listener()
        be = TcpClientBackend('127.0.0.1', port, clock=self.clock)
        self.loop.add(be)
        self.assertTrue(self.spin(lambda: be.state == 'up'))
        conn, _a = srv.accept()
        conn.close()
        self.assertTrue(self.spin(lambda: be.state == 'waiting'))
        self.spin(lambda: False, rounds=5)
        self.assertEqual(be.state, 'waiting')                          # not before the backoff
        self.clock.t += 2
        self.assertTrue(self.spin(lambda: be.state == 'up'))
        self.assertEqual(be.connects, 2)

    def test_refused_backoff_and_no_reconnect(self):
        port = _free_port()
        be = TcpClientBackend('127.0.0.1', port, clock=self.clock)
        self.loop.add(be)
        self.assertTrue(self.spin(lambda: be.state == 'waiting'))
        self.assertIn('next try in 2 s', be.last_error)
        be2 = TcpClientBackend('127.0.0.1', _free_port(), reconnect=False, clock=self.clock)
        self.loop.add(be2)
        self.assertTrue(self.spin(lambda: be2.state == 'error'))

    def test_name_resolved_in_helper(self):
        srv, port = self.listener()
        be = TcpClientBackend('localhost', port, clock=self.clock)
        self.loop.add(be)
        self.assertTrue(self.spin(lambda: be.state == 'up', rounds=1000))

    def test_bad_address(self):
        be = TcpClientBackend('', 0, clock=self.clock)
        self.loop.add(be)
        self.loop.run_once(0)
        self.assertEqual(be.state, 'error')


class TestLoop(_Base):
    def test_broken_backend_does_not_stop_others(self):
        class Broken(Backend):
            kind = 'broken'

            def open(self):
                self._set_state('up')

            def read(self, room):
                raise RuntimeError('boom')

            def write(self, data):
                return len(data)

        tmp = tempfile.mkdtemp(prefix='pipe_s4_')
        self.addCleanup(shutil.rmtree, tmp, True)
        tx = os.path.join(tmp, 'tx')
        with open(tx, 'wb') as f:
            f.write(b'file data')
        bad = self.loop.add(Broken())
        good = self.loop.add(FileBackend(tx_path=tx, clock=self.clock))
        self.assertTrue(self.spin(lambda: len(good.to_ax25) >= 9))
        self.assertEqual(good.to_ax25.get(), b'file data')
        self.assertEqual(bad.backend.state, 'error')
        self.assertIn('boom', bad.backend.last_error)

    def test_thread_mode_and_stop(self):
        port = _free_port()
        be = TcpServerBackend('127.0.0.1', port, security=_Sec())
        loop = PipeLoop()
        with mock.patch('core.pipe.backends.tcp_server.warn_pipe_server_not_loopback'):
            ch = loop.add(be)
            end = time.monotonic() + 3
            while be.state != 'up' and time.monotonic() < end:
                time.sleep(0.01)
        c = self.client(port)
        c.sendall(b'threaded')
        end = time.monotonic() + 3
        while len(ch.to_ax25) < 8 and time.monotonic() < end:
            time.sleep(0.01)
        self.assertEqual(ch.to_ax25.get(), b'threaded')
        loop.put(ch, b'back')
        self.assertEqual(self.recv_all(c, 4), b'back')
        self.assertTrue(loop.remove(ch))
        self.assertEqual(be.state, 'off')
        loop.stop()
        self.assertFalse(loop._thread.is_alive())
        self.assertEqual(ch.status()['state'], 'off')


if __name__ == '__main__':
    unittest.main()
