"""
R42 hunt: every login line pair "call, password" queued one password check (PBKDF2, ~50 ms on a desktop, seconds
on a Pi) for the auth worker, also when the client had closed the connection before its turn. The result of such
a check is dropped (the session is no longer in login), so it only cost time: a client that connects, sends a call
and a password and closes, in a loop, queued checks without bound ahead of the real logins. Now the worker skips
jobs of sessions that are no longer in login.

Example values only: calls MD..., loopback, server port chosen by the OS.
"""
import queue
import threading
import time
import unittest
from types import SimpleNamespace

import cli  # noqa: F401  # Must be imported before UserDB/cfg to avoid circular imports.
from ax25.ax25_ports.telnet.telnet_server import TelnetServer, LOGIN, CLOSING
from ax25.ax25_ports.telnet.telnet_login import CLOSED
from tests.test_telnet_hardening import _ServerCase

FLOOD = 30


class TestAuthLoopSkipsGoneSessions(unittest.TestCase):
    def _server(self, calls):
        srv = TelnetServer.__new__(TelnetServer)
        srv.port_id = 1
        srv._stop = SimpleNamespace(is_set=lambda: False)
        srv._auth_q, srv._result_q = queue.Queue(), queue.Queue()
        srv.security = SimpleNamespace(login_wait=lambda ip, call: 0.0)
        srv.auth = SimpleNamespace(needs_password=lambda call: True,
                                   authenticate=lambda call, pw: calls.append(call) or (False, 'bad_pw'))
        return srv

    def test_closed_and_closing_sessions_are_not_checked(self):
        calls = []
        srv = self._server(calls)
        live = SimpleNamespace(state=LOGIN, ip='192.0.2.1')
        for state in (CLOSED, CLOSING):
            srv._auth_q.put((SimpleNamespace(state=state, ip='192.0.2.1'), 'MD2GON', 'x'))
        srv._auth_q.put((live, 'MD2SAW', 'x'))
        srv._auth_q.put(None)
        srv._auth_loop()
        self.assertEqual(calls, ['MD2SAW'])
        self.assertEqual(srv._result_q.get_nowait(), (live, False, 'bad_pw'))
        self.assertTrue(srv._result_q.empty())


class TestConnectSendCloseFlood(_ServerCase):
    def test_gone_clients_cost_no_password_check(self):
        self.start(max_per_ip=FLOOD + 10, max_sessions=FLOOD + 10, max_attempts=50, fail_lock_count=1000)
        gate = threading.Event()
        calls = []
        orig = self.server.auth.authenticate

        def auth(call, password):
            calls.append(call)
            gate.wait(10)                   # the worker is busy with the first check
            return orig(call, password)

        self.server.auth.authenticate = auth
        first = self.client()
        first.read_until(b'Call: ')
        first.send(b'MD2SAW\r\n')
        first.read_until(b'Password: ')
        first.send(b'falsch1\r\n')
        self.assertTrue(self.wait(lambda: calls == ['MD2SAW']))
        for _ in range(FLOOD):
            c = self.client()
            self.assertIsNotNone(c.read_until(b'Call: '))
            c.send(b'MD2SAW\r\n')
            self.assertIsNotNone(c.read_until(b'Password: '))
            c.send(b'falsch1\r\n')
            c.close()
        self.assertTrue(self.wait(lambda: len(self.server._sessions) == 1, 10), len(self.server._sessions))
        gate.set()
        self.assertIsNotNone(first.read_until(b'Login incorrect.', timeout=5))
        start = time.time()
        self.assert_alive_and_serving()
        self.assertLess(time.time() - start, 3.0)
        # before: one check per gone client (FLOOD more), each a full PBKDF2 run ahead of the next real login
        self.assertEqual([c for c in calls if c == 'MD2SAW'], ['MD2SAW'])


if __name__ == '__main__':
    unittest.main()
