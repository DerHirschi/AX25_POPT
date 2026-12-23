"""
Telnet R42, KOORDINATION decision A: a client that half closes ('printf "call\\r\\npw\\r\\nP\\r\\n" | nc host port').
Before: the server closed at the EOF at once - before the password check, the piped commands never ran, nc got
nothing. Now the complete lines received before the EOF still run (at most EOF_MAX_LINES, at the latest after
EOF_DRAIN_SEC), their output goes out, then the session ends. Without a complete line waiting: closed at once.
The login brake and the failed login count are unchanged (a wrong password piped in: 'Login incorrect.', closed).
Example values only (calls MD1xxx, loopback).
"""
import socket
import time
import unittest

import cli  # noqa: F401  # Must be imported before UserDB/cfg to avoid circular imports.
from ax25.ax25_ports.telnet import telnet_auth
from ax25.ax25_ports.telnet import telnet_server
from tests import test_telnet_dauerbetrieb as dauer

PW_CALL = 'MD1HCP'
PASSWORD = 'Tst-hc-7319'


class _Stack(dauer._Stack):
    def runTest(self):
        pass


def piped(addr, script: bytes, timeout=25.0):
    """ Like nc in a pipe: send all, close the sending side, read until the server closes. -> (bytes, closed) """
    s = socket.create_connection(addr, timeout=5)
    try:
        s.sendall(script)
        s.shutdown(socket.SHUT_WR)
        buf = b''
        end = time.time() + timeout
        while time.time() < end:
            s.settimeout(max(0.05, end - time.time()))
            try:
                data = s.recv(65536)
            except socket.timeout:
                return buf, False
            except OSError:
                return buf, True
            if not data:
                return buf, True
            buf += data
        return buf, False
    finally:
        s.close()


class TestHalfClose(unittest.TestCase):
    def setUp(self):
        self.stack = _Stack()
        self.stack.setUp()
        self.addCleanup(self.stack.tearDown)
        entry = self.stack.port._popt_handler.userDB.get_entry(PW_CALL, add_new=True)
        telnet_auth.apply_password(entry, PASSWORD, iterations=1000)
        telnet_auth.set_access(entry, 'password')

    def test_piped_call_login_runs_the_commands(self):
        call = dauer.USERS[0].lower().encode()
        t0 = time.time()
        got, closed = piped(self.stack.addr, call + b'\r\nECHO piped-one\r\nECHO piped-two\r\n')
        self.assertTrue(closed, got[-200:])
        self.assertIn(b'piped-one', got)
        self.assertIn(b'piped-two', got)
        self.assertLess(time.time() - t0, telnet_server.EOF_DRAIN_SEC + telnet_server.FLUSH_TIMEOUT + 3)
        self.stack.assert_all_gone()

    def test_piped_password_login_runs_after_the_check(self):
        got, closed = piped(self.stack.addr, PW_CALL.lower().encode() + b'\r\n' + PASSWORD.encode()
                            + b'\r\nECHO piped-pw\r\n')
        self.assertTrue(closed, got[-200:])
        self.assertIn(b'piped-pw', got)
        self.assertNotIn(PASSWORD.encode(), got)
        self.stack.assert_all_gone()

    def test_piped_wrong_password_is_refused(self):
        got, closed = piped(self.stack.addr, PW_CALL.lower().encode() + b'\r\nwrong-pass\r\nECHO never\r\n')
        self.assertTrue(closed)
        self.assertIn(b'Login incorrect', got)
        self.assertNotIn(b'never', got.replace(b'ECHO never', b''))
        self.stack.assert_all_gone()

    def test_half_close_without_a_line_closes_at_once(self):
        t0 = time.time()
        got, closed = piped(self.stack.addr, PW_CALL.lower().encode(), timeout=10)
        self.assertTrue(closed)
        self.assertLess(time.time() - t0, 3)
        self.stack.assert_all_gone()

    def test_only_the_first_lines_run(self):
        # typed ahead while the password is checked, then EOF: at most EOF_MAX_LINES of them run
        n = telnet_server.EOF_MAX_LINES
        script = PW_CALL.lower().encode() + b'\r\n' + PASSWORD.encode() + b'\r\n' + b''.join(
            b'ECHO line-%03d\r\n' % i for i in range(n + 3))
        got, closed = piped(self.stack.addr, script)
        self.assertTrue(closed)
        got = got.replace(b'ECHO line', b'')
        self.assertIn(b'line-%03d' % (n - 1), got)
        self.assertNotIn(b'line-%03d' % n, got)
        self.stack.assert_all_gone()

class TestInputWhileOldLinkEnds(_Stack):
    """ R42 login soak find (with the half close): a login of a call whose old AX.25 link still ends waits for it
    (port OPEN_WAIT_SEC). Input typed in that time was dropped without a word - the command never ran. """
    CALL = dauer.USERS[2]

    def setUp(self):
        super().setUp()
        self.linger = True
        real = self.port._old_link
        self.port._old_link = lambda call, node: (self.linger and call == self.CALL) or real(call, node)

    def _wait_open_wait(self, c):
        c.send(self.CALL.lower().encode() + b'\r\n')
        self.assertTrue(dauer.wait_until(lambda: self.CALL in self.port._open_wait, 5))

    def test_typed_while_waiting_runs_after_the_open(self):
        c = dauer.Client(self.addr)
        try:
            self.assertIsNotNone(c.read_until(b'Call: ', timeout=5))
            self._wait_open_wait(c)
            c.send(b'ECHO kept-while-waiting\r\n')
            time.sleep(0.3)
            self.linger = False
            self.assertIsNotNone(c.read_until(b'kept-while-waiting', timeout=10))
            c.send(b'BYE\r\n')
            self.assertTrue(c.closed(5))
        finally:
            c.close()
        self.assert_all_gone()

    def test_half_close_while_waiting(self):
        c = dauer.Client(self.addr)
        try:
            self.assertIsNotNone(c.read_until(b'Call: ', timeout=5))
            self._wait_open_wait(c)
            c.send(b'ECHO piped-while-waiting\r\n')
            c.sock.shutdown(socket.SHUT_WR)
            time.sleep(0.5)
            self.linger = False
            self.assertIsNotNone(c.read_until(b'piped-while-waiting', timeout=10))
            self.assertTrue(c.closed(telnet_server.EOF_DRAIN_SEC + telnet_server.FLUSH_TIMEOUT))
        finally:
            c.close()
        self.assert_all_gone()

    def test_kept_input_is_bounded(self):
        from ax25.ax25_ports import ax25Port_Telnet
        c = dauer.Client(self.addr)
        try:
            self.assertIsNotNone(c.read_until(b'Call: ', timeout=5))
            self._wait_open_wait(c)
            line = b'ECHO ' + b'x' * 1000 + b'\r\n'
            for _ in range(ax25Port_Telnet.OPEN_WAIT_MAX_DATA // len(line) + 3):
                c.send(line)
            self.assertIsNotNone(c.read_until(b'Input buffer full', timeout=10))
            self.assertLessEqual(sum(len(x) for x in self.port._open_wait_data.get(self.CALL, [])),
                                 ax25Port_Telnet.OPEN_WAIT_MAX_DATA)
            self.linger = False
        finally:
            c.close()
        self.assertTrue(dauer.wait_until(lambda: not self.port._open_wait_data, 10))
        self.assert_all_gone()


if __name__ == '__main__':
    unittest.main()
