"""
R42 hunt (login soak): a client whose connection dropped while it was logged in and that logs in again at once
read "Already connected." - its old session was gone on the server already, only the port still ended the
station and released the call. The takeover covers an old session that is still online (same address,
password); a session that is gone already is no one's login any more: the new login now waits for the release
(TAKEOVER_WAIT_SEC at most) instead of being refused.

Example values only: calls MD..., loopback, server port chosen by the OS.
"""
import time
import unittest

import cli  # noqa: F401  # Must be imported before UserDB/cfg to avoid circular imports.
import tests.test_telnet_dauerbetrieb as dauer
from tests.test_telnet_port import Client

CALL = dauer.USERS[0]
OTHER = dauer.USERS[1]
ROUNDS = 5


class TestReloginAfterDrop(dauer._Stack):
    LOOP_SEC = 0.3          # port loop round under heavy load: ending a station takes a few rounds (~1 s)

    def _loop(self):
        while not self._stop.is_set():
            buf = self.port._rx()
            if buf and buf.raw_data:
                self.port._process_rx_buf(buf)
            self.port._task_Port()
            self.port._tx_handler()
            for conn in list(self.port.connections.values()):
                conn.rx_tx_buf_guiData.buffer_read_all()
            time.sleep(self.LOOP_SEC)

    @staticmethod
    def _read(c, timeout=15.0) -> bytes:
        """ Everything until the node prompt or the refusal (the test client drops what it read on a miss). """
        data = b''
        end = time.time() + timeout
        while time.time() < end and b')>' not in data and b'Already connected' not in data:
            c.sock.settimeout(0.2)
            try:
                chunk = c.sock.recv(4096)
            except OSError:
                continue
            if not chunk:
                break
            data += chunk
        return data

    def _login_again(self, call):
        c = Client(self.addr)
        self.assertIsNotNone(c.read_until(b'Call: ', timeout=5))
        c.send(call.encode() + b'\r\n')
        return c

    def test_relogin_right_after_a_dropped_connection(self):
        for n in range(ROUNDS):
            old = self.login(CALL)
            old.close()                                  # the line drops, no BYE
            again = self._login_again(CALL)
            try:
                out = self._read(again)
                self.assertNotIn(b'Already connected', out, f'round {n}')
                self.assertIn(b')>', out, f'round {n}: {out[-120:]!r}')
                mode = [x.mode for x in self.port.server._sessions.values() if x.call == CALL]
                self.assertEqual(mode, ['call'], 'a call-only login must keep its mode after the wait')
                again.send(b'BYE\r\n')
                self.assertTrue(again.closed(5))
            finally:
                again.close()
        self.assert_all_gone()

    def test_call_online_elsewhere_is_still_busy(self):
        """ Counter check: the old session still online (here: other call-only login, no takeover) -> busy. """
        first = self.login(OTHER)
        try:
            second = self._login_again(OTHER)
            try:
                start = time.time()
                self.assertIsNotNone(second.read_until(b'Already connected.', timeout=5))
                self.assertLess(time.time() - start, 3.0)            # at once, no waiting
            finally:
                second.close()
            first.send(b'BYE\r\n')
            self.assertTrue(first.closed(5))
        finally:
            first.close()
        self.assert_all_gone()


if __name__ == '__main__':
    unittest.main()
