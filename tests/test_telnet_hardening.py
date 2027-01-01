"""
Telnet hardening (KOORDINATION>TELNET-21): fuzz and limit tests for the telnet codec and the
TCP server. Goals: no exception escapes, no thread hangs or dies, no unthrottled log, the server
keeps serving other clients. Example values only RFC 5737 / test ports / MD calls.
"""
import random
import shutil
import socket
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

import cli  # noqa: F401  # Must be imported before UserDB/cfg to avoid circular imports.
from ax25.ax25_ports.telnet.access_log import TelnetAccessLog
from ax25.ax25_ports.telnet.security_hook import TelnetSecurity, fallback_probe
from ax25.ax25_ports.telnet.telnet_proto import TelnetDecoder, LineEditor, IAC, SB, SE, DO, DONT, WILL, WONT, \
    MAX_LINE_LEN
from ax25.ax25_ports.telnet.telnet_server import TelnetServer
from tests.test_telnet_port import FakePort, FakeUserDB, Client

SEED = 4711


class TestDecoderFuzz(unittest.TestCase):
    def test_random_streams_never_raise(self):
        rnd = random.Random(SEED)
        alphabet = [IAC, SB, SE, DO, DONT, WILL, WONT, 0, 1, 3, 13, 10, 65, 0x7F, 0x08]
        for _ in range(500):
            dec, ed = TelnetDecoder(), LineEditor()
            total_in = total_answer = 0
            for _chunk in range(rnd.randint(1, 20)):
                if rnd.random() < 0.5:
                    data = bytes(rnd.choice(alphabet) for _ in range(rnd.randint(0, 64)))
                else:
                    data = bytes(rnd.randrange(256) for _ in range(rnd.randint(0, 256)))
                clean, answer = dec.feed(data)
                total_in += len(data)
                total_answer += len(answer)
                for line in ed.feed(clean):
                    self.assertLessEqual(len(line), MAX_LINE_LEN)
            # an answer is at most one 3-byte reply per 3-byte request: no amplification
            self.assertLessEqual(total_answer, total_in)

    def test_option_ping_pong_bounded(self):
        """ A client flipping DO/DONT for an option we never offered gets one answer, not one per flip. """
        dec = TelnetDecoder()
        answer = b''
        for _ in range(1000):
            answer += dec.feed(bytes((IAC, DO, 24, IAC, DONT, 24, IAC, WILL, 31, IAC, WONT, 31)))[1]
        # CORE-335 (TN83-1): a DO after a DONT is a new request (RFC 854); against ping-pong REFUSE_MAX answers per
        # option in REFUSE_WINDOW_S (telnet_proto), not one per flip: 3 WONT 24 + 1 DONT 31
        self.assertLessEqual(len(answer), (3 + 1) * 3)

    def test_all_256_options_once(self):
        dec = TelnetDecoder()
        data = b''.join(bytes((IAC, cmd, opt)) for opt in range(256) for cmd in (DO, WILL))
        clean, answer = dec.feed(data)
        self.assertEqual(clean, b'')
        self.assertEqual(len(answer), 2 * 256 * 3)
        self.assertEqual(dec.feed(data)[1], b'')            # same requests again: silence

    def test_truncated_sequences_at_chunk_ends(self):
        for tail in (bytes((IAC,)), bytes((IAC, DO)), bytes((IAC, SB, 24)), bytes((IAC, SB, 24, IAC))):
            dec = TelnetDecoder()
            self.assertEqual(dec.feed(b'ab' + tail)[0], b'ab')
            if SB in tail:
                rest = (b'' if tail.endswith(bytes((IAC,))) else bytes((IAC,))) + bytes((SE,)) + b'cd'
            else:
                rest = bytes((1,)) + b'cd'
            clean, _ = dec.feed(rest)
            self.assertTrue(clean.endswith(b'cd'), (tail, clean))

    def test_long_subnegotiation_does_not_leak_into_input(self):
        """ MUSS (hardening): an over-long SB is dropped up to its IAC SE; the payload never becomes
        login input (else every 1024 bytes count as a failed login and lock the IP). """
        dec = TelnetDecoder()
        clean, _ = dec.feed(bytes((IAC, SB, 39)) + b'z' * 5000)
        self.assertEqual(clean, b'')
        clean, _ = dec.feed(b'z' * 100 + bytes((IAC, SE)) + b'MD1CAL\r')
        self.assertEqual(clean, b'MD1CAL\r')

    def test_line_end_variants_and_nul(self):
        ed = LineEditor()
        # LF CR is ONE line end (zeilenende.md rule 2; TN83-2, CORE-326: before an empty line more)
        self.assertEqual(ed.feed(b'a\r\x00b\r\nc\n\rd\x00e\r'), [b'a', b'b', b'c', b'de'])

    def test_very_long_line_is_cut(self):
        # one line stays one line: cut to MAX_LINE_LEN, the rest dropped (R42 bug hunt, before: 4 lines)
        ed = LineEditor()
        lines = ed.feed(b'x' * (MAX_LINE_LEN * 3 + 5) + b'\r')
        self.assertEqual([len(line) for line in lines], [MAX_LINE_LEN])
        self.assertEqual(ed.take_cut(), 1)


class _ServerCase(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix='popt_tn_hard_')
        self.log = TelnetAccessLog(self.dir)
        self.clients = []

    def start(self, **cfg):
        self.port = FakePort(**cfg)
        self.server = TelnetServer(self.port, user_db=FakeUserDB(), access_log=self.log,
                                   security=TelnetSecurity(9, self.port.telnet_cfg, get_security=lambda: None,
                                                           probe=fallback_probe))
        self.server.start()
        return self.server.local_addr

    def client(self):
        client = Client(self.server.local_addr)
        self.clients.append(client)
        return client

    def tearDown(self):
        for client in self.clients:
            try:
                client.close()
            except OSError:
                pass
        if hasattr(self, 'server'):
            self.server.stop()
        self.log.stop()
        shutil.rmtree(self.dir, ignore_errors=True)

    def wait(self, cond, timeout=3.0):
        end = time.time() + timeout
        while not cond() and time.time() < end:
            time.sleep(0.02)
        return cond()

    def assert_alive_and_serving(self):
        self.assertTrue(self.server._thread.is_alive(), 'server thread died')
        self.assertTrue(self.server._auth_thread.is_alive(), 'auth thread died')
        c = self.client()
        self.assertIsNotNone(c.read_until(b'Call: '))
        c.send(b'MD1CAL\r\n')
        self.assertIsNotNone(c.read_until(b'MD1NOD> '), 'no login after the test')


class TestServerFuzz(_ServerCase):
    def test_binary_garbage_in_login(self):
        self.start(max_attempts=50, fail_lock_count=1000)
        rnd = random.Random(SEED)
        for _ in range(5):
            c = self.client()
            c.read_until(b'Call: ')
            for _chunk in range(20):
                try:
                    c.send(bytes(rnd.randrange(256) for _ in range(rnd.randint(1, 512))))
                except OSError:
                    break
            c.close()
        self.assert_alive_and_serving()

    def test_iac_flood_and_endless_subnegotiation(self):
        self.start()
        c = self.client()
        c.read_until(b'Call: ')
        c.send(bytes((IAC, SB, 24)) + b'z' * 100000)
        c.send(b''.join(bytes((IAC, DO, opt)) for opt in range(256)) * 20)
        self.assert_alive_and_serving()

    def test_very_long_lines(self):
        self.start(max_attempts=50, fail_lock_count=1000)
        c = self.client()
        c.read_until(b'Call: ')
        c.send(b'M' * 200000 + b'\r\n')
        self.assert_alive_and_serving()

    def test_abort_during_auth(self):
        """ Client closes while the auth worker checks its password: no reserved call left behind. """
        self.start()
        slow = threading.Event()
        orig = self.server.auth.authenticate

        def auth(call, password):
            slow.wait(1.0)
            return orig(call, password)
        self.server.auth.authenticate = auth
        c = self.client()
        c.read_until(b'Call: ')
        c.send(b'MD2SAW\r\n')
        c.read_until(b'Password: ')
        c.send(b'geheim1\r\n')
        time.sleep(0.2)
        c.close()
        slow.set()
        self.assertTrue(self.wait(lambda: not self.server._sessions))
        time.sleep(0.2)
        self.assertNotIn('MD2SAW', self.port._reserved)
        self.assertEqual(self.port.sessions, [])
        self.assert_alive_and_serving()

    def test_auth_worker_exception(self):
        self.start()
        with patch.object(self.server.auth, 'authenticate', side_effect=RuntimeError('boom')):
            c = self.client()
            c.read_until(b'Call: ')
            c.send(b'MD2SAW\r\n')
            c.read_until(b'Password: ')
            c.send(b'x\r\n')
            self.assertIsNotNone(c.read_until(b'Login incorrect.'))
        self.assert_alive_and_serving()


class TestServerErrors(_ServerCase):
    def test_accept_error_does_not_spin(self):
        """ accept() failing (e.g. EMFILE: no file handles left) must neither spin the loop nor
        flood the log; the server serves again once accept works. """
        import errno
        self.start()
        listen = self.server._listen
        real_accept = listen.accept
        calls = []

        def failing_accept():
            calls.append(1)
            raise OSError(errno.EMFILE, 'Too many open files')
        sock = None
        try:
            with patch.object(type(listen), 'accept', lambda self_: failing_accept()), \
                    self.assertLogs('PoPT', level='WARNING') as logs:
                sock = socket.create_connection(self.server.local_addr, timeout=2)
                time.sleep(1.5)
            self.assertGreater(len(calls), 0)
            self.assertLess(len(calls), 10, f'{len(calls)} accept calls in 1.5 s')
            self.assertEqual(len([line for line in logs.output if 'accept' in line]), 1)
        finally:
            if sock is not None:
                sock.close()
        del real_accept
        self.assert_alive_and_serving()

    def test_error_in_one_session_does_not_stop_the_server(self):
        """ An unexpected exception while serving one client closes that client only. """
        self.start()
        victim = self.client()
        victim.read_until(b'Call: ')
        orig = self.server.security.check_first
        with patch.object(self.server.security, 'check_first',
                          side_effect=lambda ip, data: (_ for _ in ()).throw(RuntimeError('boom'))):
            victim.send(b'MD1CAL\r\n')
            self.assertTrue(victim.closed(), 'broken session not closed')
        self.server.security.check_first = orig
        self.assert_alive_and_serving()


class TestServerStop(_ServerCase):
    def test_stop_with_clients_that_do_not_read(self):
        """ Clients with a full TCP window: stop() ends within its join, the port can listen again. """
        self.start(max_sessions=20, max_per_ip=20)
        clients = []
        for _ in range(12):
            sock = socket.create_connection(self.server.local_addr, timeout=2)
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 1024)
            clients.append(sock)
        deadline = time.time() + 5
        while len(self.server._sessions) < 12 and time.time() < deadline:
            time.sleep(0.02)
        self.assertEqual(len(self.server._sessions), 12)
        for session in list(self.server._sessions.values()):
            session.take_out = lambda big=b'x' * 4_000_000: big     # more than any socket buffer
        addr = self.server.local_addr
        started = time.monotonic()
        self.server.stop()
        took = time.monotonic() - started
        try:
            self.assertFalse(self.server._thread.is_alive())
            self.assertLess(took, 2.5)
            again = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            again.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            again.bind(addr)                                  # listener closed
            again.close()
        finally:
            for sock in clients:
                sock.close()


class TestServerLimits(_ServerCase):
    def test_slowloris_login_timeout(self):
        """ One byte every 0.1 s, never a line end: closed by the login timeout. """
        self.start()
        self.port.telnet_cfg['login_timeout'] = 1          # config minimum is 10 s; shorter for the test
        c = self.client()
        c.read_until(b'Call: ')
        closed = False
        end = time.time() + 4
        while time.time() < end:
            try:
                c.sock.sendall(b'M')
            except OSError:
                closed = True
                break
            time.sleep(0.1)
            if c.closed(timeout=0.01):
                closed = True
                break
        self.assertTrue(closed, 'slow client not closed by the login timeout')
        self.assert_alive_and_serving()

    def test_many_connections_one_ip(self):
        self.start(max_per_ip=3, max_sessions=10)
        socks = [socket.create_connection(self.server.local_addr, timeout=2) for _ in range(30)]
        try:
            self.assertTrue(self.wait(lambda: len(self.server._sessions) <= 3, 3))
            time.sleep(0.3)
            self.assertLessEqual(len(self.server._sessions), 3)
        finally:
            for sock in socks:
                sock.close()
        self.assertTrue(self.wait(lambda: not self.server._sessions))
        self.assert_alive_and_serving()

    def test_faillock_bounds_the_log(self):
        """ Wrong passwords in a loop: the IP gets locked, logbook lines stop growing. """
        self.start(max_attempts=3, fail_lock_count=3)
        with self.assertLogs('Logbook', level='WARNING') as logs:
            for _ in range(10):
                try:
                    c = self.client()
                    if c.read_until(b'Call: ', timeout=0.5) is None:
                        continue
                    for _try in range(3):
                        c.send(b'MD2SAW\r\n')
                        c.read_until(b'Password: ', timeout=0.5)
                        c.send(b'wrong\r\n')
                        c.read_until(b'Call: ', timeout=0.5)
                except OSError:
                    pass
        fails = [line for line in logs.output if 'login failed' in line]
        self.assertLessEqual(len(fails), 6, fails)
