"""
R42 soak find: the telnet session of a call ended and its call was free again while the node's AX.25 link of
that call was still ending (DISC/UA, cleanup). A new login of the call at once sent its SABM onto that old link,
got DM and read "*** Node refused the connection.". Now the open waits for the old link (OPEN_WAIT_SEC at most).

Example values only: calls MD..., loopback, server port chosen by the OS.
"""
import time
import unittest
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: F401  # Must be imported before UserDB/cfg to avoid circular imports.
from ax25.ax25_ports import ax25Port_Telnet
from ax25.ax25_ports.telnet.virtual_l2 import RETRY_SEC
import tests.test_telnet_dauerbetrieb as soak

NODE = soak.NODE
CALL = soak.USERS[0]


class TestOldLink(soak._Stack):
    def test_old_link_found_by_uid(self):
        port = self.port
        with mock.patch.object(port, 'connections', {'x': SimpleNamespace(uid=f'{CALL}:{NODE}')}):
            self.assertTrue(port._old_link(CALL, NODE))
            self.assertFalse(port._old_link('MD1OTH', NODE))
        with mock.patch.object(port, 'connections', {'x': SimpleNamespace(uid=f'{NODE}:{CALL}')}):
            self.assertTrue(port._old_link(CALL, NODE))


class TestReloginWaitsForOldLink(soak._Stack):
    def setUp(self):
        super().setUp()
        self.linger = True
        real = self.port._old_link
        self.port._old_link = lambda call, node: (self.linger and call == CALL) or real(call, node)

    def test_login_waits_then_gets_the_prompt(self):
        c = soak.Client(self.addr)
        try:
            c.read_until(b'Call: ', timeout=5)
            c.send(CALL.encode() + b'\r\n')
            self.assertTrue(soak.wait_until(lambda: CALL in self.port._open_wait, 5))
            self.assertIsNone(c.read_until(b')>', timeout=0.5))          # waits, no refusal
            self.assertNotIn(b'refused', c.buf)
            self.linger = False                                           # the old link is gone
            self.assertIsNotNone(c.read_until(b')>', timeout=10))
            self.assertFalse(self.port._open_wait)
            c.send(b'BYE\r\n')
            self.assertTrue(c.closed(5))
        finally:
            c.close()
        self.assert_all_gone()

    def test_client_leaves_while_waiting(self):
        c = soak.Client(self.addr)
        c.read_until(b'Call: ', timeout=5)
        c.send(CALL.encode() + b'\r\n')
        self.assertTrue(soak.wait_until(lambda: CALL in self.port._open_wait, 5))
        c.close()
        self.assertTrue(soak.wait_until(lambda: not self.port._open_wait and not self.port._reserved, 10),
                        (self.port._open_wait, self.port._reserved))
        self.linger = False
        self.assert_all_gone()

    def test_wait_has_an_end(self):
        with mock.patch.object(ax25Port_Telnet, 'OPEN_WAIT_SEC', 0.3):
            c = soak.Client(self.addr)
            try:
                c.read_until(b'Call: ', timeout=5)
                c.send(CALL.encode() + b'\r\n')
                start = time.time()
                self.assertTrue(soak.wait_until(lambda: CALL in self.port._stations, 5))     # opened anyway
                self.assertLess(time.time() - start, 5)
                self.assertFalse(self.port._open_wait)
            finally:
                self.linger = False
                c.close()
        self.assert_all_gone()

    def test_shutdown_ends_waiting_login(self):
        c = soak.Client(self.addr)
        try:
            c.read_until(b'Call: ', timeout=5)
            c.send(CALL.encode() + b'\r\n')
            self.assertTrue(soak.wait_until(lambda: CALL in self.port._open_wait, 5))
            self._stop.set()
            self._thread.join(2)
            self.port._end_sessions('shutdown')
            self.assertFalse(self.port._open_wait)
            self.assertFalse(self.port._reserved)
        finally:
            c.close()


class TestReloginRealLink(soak._Stack):
    """ The real race: logout with BYE and log in again at once, many times. The QSO data of a link is taken
    every GUI_DRAIN_SEC (GUI/core rhythm, not every port round): conn_cleanup waits for it, the old link stays
    that long after the DISC. """
    GUI_DRAIN_SEC = 0.3

    def _loop(self):
        next_drain = 0.0
        while not self._stop.is_set():
            buf = self.port._rx()
            if buf and buf.raw_data:
                self.port._process_rx_buf(buf)
            self.port._task_Port()
            self.port._tx_handler()
            if time.time() >= next_drain:
                next_drain = time.time() + self.GUI_DRAIN_SEC
                for conn in list(self.port.connections.values()):
                    conn.rx_tx_buf_guiData.buffer_read_all()
            time.sleep(0.002)

    def test_relogin_at_once_never_refused(self):
        for n in range(15):
            c = self.login(CALL)
            c.send(b'BYE\r\n')
            self.assertTrue(c.closed(5))
            c.close()
            self.assertTrue(soak.wait_until(lambda: CALL not in self.port._reserved, 10))
            again = soak.Client(self.addr)
            again.read_until(b'Call: ', timeout=5)
            again.send(CALL.encode() + b'\r\n')
            start = time.time()
            out = again.read_until(b')>', timeout=15)
            self.assertIsNotNone(out, f'round {n}: {again.buf[-120:]!r}')
            # before: the SABM went to the old link (DM -> refused, or lost -> repeated after RETRY_SEC)
            self.assertLess(time.time() - start, RETRY_SEC, f'round {n}: SABM repeated')
            again.send(b'BYE\r\n')
            again.closed(5)
            again.close()
        self.assert_all_gone()


if __name__ == '__main__':
    unittest.main()
