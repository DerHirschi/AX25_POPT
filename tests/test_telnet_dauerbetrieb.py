"""
Telnet port in continuous operation (TNN node -> PoPT, KOORDINATION>TELNET): many connects, many parallel
sessions, clients that vanish, TCP keepalive. Full stack: TCP client -> TelnetServer -> TelnetPort -> AX25Conn
-> node CLI. After every load the counters must be back where they started: no session, no virtual station,
no reserved call, no AX.25 connection, no extra thread, no extra file descriptor.

Example values only: calls MD..., loopback, server port chosen by the OS.
"""
import os
import shutil
import socket
import struct
import tempfile
import threading
import time
import unittest
import unittest.mock

import cli  # noqa: F401  # Must be imported before UserDB/cfg to avoid circular imports.
from ax25.ax25_ports.telnet import telnet_auth
from ax25.ax25_ports.telnet.access_log import TelnetAccessLog
from ax25.ax25_ports.telnet.security_hook import TelnetSecurity, fallback_probe
from ax25.ax25_ports.telnet.telnet_server import TelnetServer, KEEPALIVE_IDLE, KEEPALIVE_INTVL, KEEPALIVE_CNT
from tests.test_telnet_port import setup_popt_cfg, make_handler, Client, NODE

PORT_ID = 6
PARALLEL = 40
USERS = [f'MD1C{i:02d}' for i in range(PARALLEL)]


def open_fds() -> int:
    try:
        return len(os.listdir('/proc/self/fd'))
    except OSError:
        return -1                       # no /proc (not Linux): fd check skipped


def wait_until(cond, timeout=10.0) -> bool:
    end = time.time() + timeout
    while not cond() and time.time() < end:
        time.sleep(0.02)
    return bool(cond())


def isolate_throttled_logs(test: unittest.TestCase):
    """ For assertLogs on a log_throttled line, deterministic whatever ran before in this process: an own
    throttle for the whole test (no key of an earlier test or of a thread still running) and logging switched
    on (a test that left logging.disable behind). """
    import logging
    from cfg import log_helpers
    patcher = unittest.mock.patch.object(log_helpers, '_THROTTLE', log_helpers.Throttle())
    patcher.start()
    test.addCleanup(patcher.stop)
    disabled = logging.root.manager.disable
    logging.disable(logging.NOTSET)
    test.addCleanup(logging.disable, disabled)


class _Stack(unittest.TestCase):
    def setUp(self):
        from ax25.ax25_ports.ax25Port_Telnet import TelnetPort
        setup_popt_cfg(PORT_ID, telnet={'station': NODE, 'max_sessions': PARALLEL + 10,
                                        'max_per_ip': PARALLEL + 10, 'max_attempts': 2,
                                        'fail_lock_count': 100})
        handler = make_handler()
        for call in USERS:
            telnet_auth.set_access(handler.userDB.get_entry(call, add_new=True), 'call')
        self.dir = tempfile.mkdtemp(prefix='popt_tn_soak_')
        self.log = TelnetAccessLog(self.dir)

        def factory(port):
            return TelnetServer(port, access_log=self.log,
                                security=TelnetSecurity(port.port_id, port.telnet_cfg, get_security=lambda: None,
                                                        probe=fallback_probe))
        self.port = TelnetPort(PORT_ID, handler, server_factory=factory)
        self.port.set_block_incoming_conn(0)
        self.assertTrue(self.port.device_is_running)
        self.addr = self.port.server.local_addr
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._loop, daemon=True, name='test_port_loop')
        self._thread.start()

    def _loop(self):
        while not self._stop.is_set():
            buf = self.port._rx()
            if buf and buf.raw_data:
                self.port._process_rx_buf(buf)
            self.port._task_Port()
            self.port._tx_handler()
            for conn in list(self.port.connections.values()):
                conn.rx_tx_buf_guiData.buffer_read_all()     # the GUI drains this in the real program
            time.sleep(0.002)

    def tearDown(self):
        self.port.close_device()
        self._stop.set()
        self._thread.join(2)
        self.log.stop()
        shutil.rmtree(self.dir, ignore_errors=True)

    def login(self, call: str) -> Client:
        c = Client(self.addr)
        self.assertIsNotNone(c.read_until(b'Call: ', timeout=5), call)
        c.send(call.lower().encode() + b'\r\n')
        self.assertIsNotNone(c.read_until(b')>', timeout=10), call)
        return c

    def assert_all_gone(self, timeout=15.0):
        server = self.port.server
        ok = wait_until(lambda: (not server._sessions and self.port.session_count() == 0
                                 and not self.port._reserved and not self.port.connections), timeout)
        self.assertTrue(ok, f'left over: sessions {len(server._sessions)}, stations {self.port.session_count()}, '
                            f'reserved {len(self.port._reserved)}, conns {len(self.port.connections)}')


class TestKeepalive(_Stack):
    def test_accepted_socket_has_keepalive(self):
        c = Client(self.addr)
        try:
            self.assertIsNotNone(c.read_until(b'Call: '))
            sessions = list(self.port.server._sessions.values())
            self.assertEqual(len(sessions), 1)
            sock = sessions[0].sock
            self.assertEqual(sock.getsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE), 1)
            for name, value in (('TCP_KEEPIDLE', KEEPALIVE_IDLE), ('TCP_KEEPINTVL', KEEPALIVE_INTVL),
                                ('TCP_KEEPCNT', KEEPALIVE_CNT)):
                opt = getattr(socket, name, None)
                if opt is not None:
                    self.assertEqual(sock.getsockopt(socket.IPPROTO_TCP, opt), value, name)
        finally:
            c.close()
        self.assert_all_gone()


class TestThousandConnects(_Stack):
    def test_1000_connects_leave_nothing_behind(self):
        """ 1000 connects of all kinds; afterwards the same threads and file descriptors as before. """
        # warm-up: one login starts what runs once per process (access log writer, node CLI parts)
        self.login(USERS[0]).close()
        self.assert_all_gone()
        threads = {t.ident: t.name for t in threading.enumerate()}
        fds = open_fds()
        for i in range(1000):
            kind = i % 10
            if kind < 6:                                   # connect and drop at once (scanner, health check)
                s = socket.create_connection(self.addr, timeout=2)
                s.close()
            elif kind == 6:                                # drop while the server waits for the call
                c = Client(self.addr)
                c.read_until(b'Call: ')
                c.send(b'MD1')
                c.close()
            elif kind == 7:                                # unknown call, drop at the password prompt
                c = Client(self.addr)
                c.read_until(b'Call: ')
                c.send(b'MD9XYZ\r\n')
                c.read_until(b'Password: ')
                c.close()
            elif kind == 8:                                # telnet negotiation garbage, CR NUL, then drop
                c = Client(self.addr)
                c.send(b'\xff\xfb\x18\xff\xfd\x01\xff\xfa\x18\x00ANSI\xff\xf0\r\x00')
                c.read_until(b'Call: ')
                c.close()
            else:                                          # full login, node CLI, then drop without BYE
                c = self.login(USERS[i % PARALLEL])
                c.close()
                wait_until(lambda: not self.port._reserved, 10)
        self.assert_all_gone(timeout=30)
        def new_threads():
            return sorted(t.name for t in threading.enumerate() if t.ident not in threads)
        self.assertTrue(wait_until(lambda: not new_threads(), 10), f'new threads: {new_threads()}')
        if fds >= 0:
            # the access log may have opened its month file in the meantime: allow a few
            self.assertTrue(wait_until(lambda: open_fds() <= fds + 3, 10), f'fds {open_fds()} > {fds} + 3')
        self.assertTrue(self.port.server._thread.is_alive())


class TestParallelSessions(_Stack):
    def test_many_users_at_once_then_all_vanish(self):
        clients = []
        try:
            for call in USERS:
                clients.append(self.login(call))
            self.assertEqual(self.port.session_count(), PARALLEL)
            for c in clients:                                    # every session answers on its own
                c.send(b'?\r\n')
            for c, call in zip(clients, USERS):
                self.assertIsNotNone(c.read_until(b'ROUTES', timeout=10), call)
            again = Client(self.addr)                            # same call twice: refused
            again.read_until(b'Call: ')
            again.send(USERS[0].encode() + b'\r\n')
            self.assertIsNotNone(again.read_until(b'Already connected.', timeout=5))
            again.close()
        finally:
            for c in clients:                                    # all gone without BYE (no FIN wait)
                c.sock.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack('ii', 1, 0))
                c.close()
        self.assert_all_gone(timeout=30)
        c = self.login(USERS[0])                                 # the call can log in again
        c.send(b'BYE\r\n')
        self.assertTrue(c.closed(5))
        c.close()
        self.assert_all_gone()

    def test_limit_reached_then_free_again(self):
        self.port.telnet_cfg = dict(self.port.telnet_cfg, max_sessions=5)
        clients = [self.login(call) for call in USERS[:5]]
        extra = Client(self.addr)
        self.assertIsNotNone(extra.read_until(b'Too many connections', timeout=5))
        self.assertTrue(extra.closed())
        extra.close()
        clients.pop().close()
        self.assertTrue(wait_until(lambda: len(self.port.server._sessions) == 4, 10))
        clients.append(self.login(USERS[5]))
        for c in clients:
            c.close()
        self.assert_all_gone()


class TestServerLoopErrors(_Stack):
    """ CLEANUP>TELNET-1 L1: an error outside a session never leaves the port without a server. """

    def setUp(self):
        isolate_throttled_logs(self)
        super().setUp()

    def test_single_error_server_goes_on(self):
        server = self.port.server
        real = server._count_traffic
        calls = []

        def broken():
            calls.append(1)
            if len(calls) == 1:
                raise RuntimeError('counter broken')
            return real()
        server._count_traffic = broken
        with self.assertLogs('PoPT', level='ERROR'):
            self.assertTrue(wait_until(lambda: len(calls) >= 2, 5))
        self.assertTrue(server._thread.is_alive())
        self.assertEqual(server.failed, '')
        self.login(USERS[0]).close()
        self.assert_all_gone()

    def test_lasting_error_server_restarted_by_port(self):
        from ax25.ax25Error import AX25DeviceERROR
        from ax25.ax25_ports.telnet import telnet_server
        old = self.port.server
        c = self.login(USERS[0])
        self._stop.set()                                       # the test drives the port thread now
        self._thread.join(2)
        with unittest.mock.patch.object(telnet_server, 'LOOP_ERROR_MAX', 3), \
                unittest.mock.patch.object(old._sel, 'select', side_effect=OSError('select broken')), \
                self.assertLogs('PoPT', level='ERROR'):
            self.assertTrue(wait_until(lambda: old.failed, 10))
        old._thread.join(3)
        self.assertFalse(old._thread.is_alive())
        self.assertTrue(c.closed(5))                           # its client is gone with it
        c.close()
        with self.assertRaises(AX25DeviceERROR):               # the port loop sees a lost device ...
            self.port._rx()
        self.assertTrue(self.port._reconnect_enabled())        # ... and restarts it (X3b)
        self.port._device_reopen()
        self.assertIsNot(self.port.server, old)
        self.assertTrue(self.port.device_is_running)
        self.assertEqual(self.port.session_count(), 0)
        self.assertFalse(self.port._reserved)
        self.addr = self.port.server.local_addr
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, daemon=True, name='test_port_loop')
        self._thread.start()
        c = self.login(USERS[0])                               # the same call logs in again
        c.close()
        self.assert_all_gone()


PW_CALL = 'MD2PWD'
PW = 'geheim12'


class TestTakeover(_Stack):
    """ KOORDINATION decision: same call, same IP, right password -> the new login takes over the old session.
    Other IP, wrong password, call access without password or the switch off: 'Already connected.' """

    def setUp(self):
        super().setUp()
        entry = self.port._popt_handler.userDB.get_entry(PW_CALL, add_new=True)
        telnet_auth.apply_password(entry, PW, iterations=1000)
        telnet_auth.set_access(entry, 'password')

    def login_pw(self, password=PW, source=None, expect=b')>'):
        sock = socket.create_connection(self.addr, timeout=2, source_address=(source, 0) if source else None)
        c = Client.__new__(Client)
        c.sock, c.buf = sock, b''
        self.assertIsNotNone(c.read_until(b'Call: ', timeout=5))
        c.send(PW_CALL.encode() + b'\r\n')
        self.assertIsNotNone(c.read_until(b'Password: ', timeout=5))
        c.send(password.encode() + b'\r\n')
        if expect is not None:
            self.assertIsNotNone(c.read_until(expect, timeout=15), expect)
        return c

    def test_same_ip_right_password_takes_over(self):
        old = self.login_pw()
        with self.assertLogs('Logbook', level='WARNING') as logs:
            new = self.login_pw()
        self.assertIsNotNone(old.read_until(b'Session taken over by a new login.', timeout=5))
        self.assertTrue(old.closed(10))
        self.assertTrue(any('taken over' in r.getMessage() for r in logs.records))
        self.assertEqual(self.port.session_count(), 1)
        new.send(b'?\r\n')
        self.assertIsNotNone(new.read_until(b'ROUTES', timeout=10))           # the new session works
        self.assertTrue(wait_until(lambda: any(e['k'] == 'logout' and (e.get('d') or {}).get('by') == 'takeover'
                                               for e in self.log.recent(0)), 5))
        old.close()
        new.close()
        self.assert_all_gone()

    def test_ping_pong_log_book_throttled_audit_complete(self):
        audits = []
        self.port.server.security.audit_takeover = lambda ip, call: audits.append(call)
        c = self.login_pw()
        with self.assertLogs('Logbook', level='WARNING') as logs:
            for _ in range(4):                                  # two clients taking turns
                new = self.login_pw()
                self.assertTrue(c.closed(10))
                c.close()
                c = new
        lines = [r.getMessage() for r in logs.records if 'taken over' in r.getMessage()]
        self.assertEqual(len(lines), 1)
        self.assertEqual(audits, [PW_CALL] * 4)
        c.close()
        self.assert_all_gone()

    def test_other_ip_stays_already_connected(self):
        old = self.login_pw()
        try:
            other = self.login_pw(source='127.0.0.2', expect=b'Already connected.')
        except OSError as ex:
            old.close()
            self.skipTest(f'no second loopback address: {ex}')
        other.close()
        old.send(b'?\r\n')
        self.assertIsNotNone(old.read_until(b'ROUTES', timeout=10))           # the old session stays
        old.close()
        self.assert_all_gone()

    def test_wrong_password_never_takes_over(self):
        old = self.login_pw()
        bad = self.login_pw(password='falsch99', expect=b'Login incorrect.')
        bad.close()
        old.send(b'?\r\n')
        self.assertIsNotNone(old.read_until(b'ROUTES', timeout=10))
        old.close()
        self.assert_all_gone()

    def test_call_access_without_password_never_takes_over(self):
        old = self.login(USERS[0])
        again = Client(self.addr)
        again.read_until(b'Call: ')
        again.send(USERS[0].encode() + b'\r\n')
        self.assertIsNotNone(again.read_until(b'Already connected.', timeout=5))
        again.close()
        old.send(b'?\r\n')
        self.assertIsNotNone(old.read_until(b'ROUTES', timeout=10))
        old.close()
        self.assert_all_gone()

    def test_switch_off_stays_already_connected(self):
        self.port.telnet_cfg = dict(self.port.telnet_cfg, takeover_same_ip=False)
        old = self.login_pw()
        self.login_pw(expect=b'Already connected.').close()
        old.send(b'?\r\n')
        self.assertIsNotNone(old.read_until(b'ROUTES', timeout=10))
        old.close()
        self.assert_all_gone()

    def test_takeover_goes_to_the_sysop_audit(self):
        from tests.test_telnet_failclosed import RaisingSecurity
        sec = RaisingSecurity()
        calls = []
        sec.audit = lambda *args, **kwargs: calls.append((args, kwargs))
        from ax25.ax25_ports.telnet.security_hook import TelnetSecurity
        hook = TelnetSecurity(PORT_ID, {}, get_security=lambda: sec, probe=fallback_probe)
        hook.audit_takeover('192.0.2.70', PW_CALL)
        self.assertEqual(calls, [(('telnet', 'session_takeover'),
                                  {'call': PW_CALL, 'ip': '192.0.2.70', 'port_id': PORT_ID})])


class TestAccessLogWriter(unittest.TestCase):
    """ CLEANUP>TELNET-1 L2: an entry json cannot write never ends the writer or costs other entries. """

    def setUp(self):
        isolate_throttled_logs(self)
        self.dir = tempfile.mkdtemp(prefix='popt_tn_alog_')
        self.log = TelnetAccessLog(self.dir)

    def tearDown(self):
        self.log.stop()
        shutil.rmtree(self.dir, ignore_errors=True)

    def lines(self):
        out = []
        for name in os.listdir(self.dir):
            with open(os.path.join(self.dir, name), encoding='utf-8') as f:
                out += f.read().splitlines()
        return out

    def test_odd_detail_value_written_as_text(self):
        self.log.log('connect', 6, '192.0.2.50', note=object())
        self.log.log('connect', 6, '192.0.2.51')
        self.log.stop()
        self.assertEqual(len(self.lines()), 2)

    def test_entry_that_cannot_be_written_is_dropped_alone(self):
        import json as json_mod
        from ax25.ax25_ports.telnet import access_log
        real = json_mod.dumps

        def dumps(obj, **kwargs):
            if obj.get('ip') == '192.0.2.66':
                raise ValueError('circular')
            return real(obj, **kwargs)
        with unittest.mock.patch.object(access_log.json, 'dumps', side_effect=dumps), \
                self.assertLogs('PoPT', level='ERROR'):
            for ip in ('192.0.2.65', '192.0.2.66', '192.0.2.67'):
                self.log.log('connect', 6, ip)
            self.log.stop()                                    # writer and the rest flushed
        self.assertEqual(len(self.lines()), 2)
        self.log.log('connect', 6, '192.0.2.68')               # the writer still works
        self.log.stop()
        self.assertEqual(len(self.lines()), 3)


if __name__ == '__main__':
    unittest.main()
