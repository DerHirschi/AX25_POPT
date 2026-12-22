"""
Telnet bug hunt R42 (KOORDINATION, real clients, slow reading): a client that sends more than ~64 KB at once
(a pasted text, a script) lost input: the port handed the data to the link's window buffer (MAX_PENDING) and
told the server 'done' at once; once that buffer was full the rest was dropped ('*** Input buffer full, input
dropped.'), commands went missing. Now the port keeps what the link has no room for and tells the server only
when the link took it - the server stops reading (MAX_INPUT_QUEUED) and TCP holds the client back. Nothing is lost.
Example values only (calls MD1xxx, loopback).
"""
import time
import unittest

import cli  # noqa: F401  # Must be imported before UserDB/cfg to avoid circular imports.
from ax25.ax25_ports.telnet import virtual_l2
from tests import test_telnet_dauerbetrieb as dauer


class _Stack(dauer._Stack):
    def runTest(self):
        pass


def read_all(c, token: bytes, timeout: float) -> bytes:
    got = c.read_until(token, timeout=timeout)
    return got if got is not None else c.buf


class TestBigInput(unittest.TestCase):
    def setUp(self):
        self.stack = _Stack()
        self.stack.setUp()
        self.addCleanup(self.stack.tearDown)

    def test_more_than_the_window_buffer_is_not_lost(self):
        lines = 200
        total = 0
        c = self.stack.login(dauer.USERS[0])
        try:
            data = b''.join(b'ECHO B%04d' % i + b'x' * 900 + b'\r\n' for i in range(lines))
            total = len(data)
            self.assertGreater(total, 2 * virtual_l2.MAX_PENDING)
            c.sock.settimeout(60)
            c.sock.sendall(data)
            got = read_all(c, b'B%04dx' % (lines - 1), timeout=90)
            self.assertNotIn(b'Input buffer full', got)
            pos = [got.find(b'B%04dx' % i) for i in range(lines)]
            missing = [i for i, p in enumerate(pos) if p < 0]
            self.assertEqual(missing, [], f'{len(missing)} of {lines} lines missing')
            self.assertEqual(pos, sorted(pos), 'lines out of order')
            c.send(b'ECHO still-here\r\n')
            self.assertIsNotNone(c.read_until(b'still-here', timeout=10))
        finally:
            c.close()
        self.stack.assert_all_gone()

    def test_kept_input_dropped_when_the_client_leaves(self):
        c = self.stack.login(dauer.USERS[1])
        c.sock.sendall(b''.join(b'ECHO G%04d' % i + b'y' * 900 + b'\r\n' for i in range(150)))
        time.sleep(0.3)
        c.close()
        self.stack.assert_all_gone(timeout=20)
        self.assertTrue(dauer.wait_until(lambda: not self.stack.port._input_backlog, 10))


class TestInputRoom(unittest.TestCase):
    def test_room(self):
        st = virtual_l2.VirtualStation('MD1ABC', 'MD1NOD', to_client=lambda d: None, on_closed=lambda by: None)
        self.assertEqual(st.input_room(), virtual_l2.MAX_PENDING)
        st.send_data(b'x' * 100)
        self.assertEqual(st.input_room(), virtual_l2.MAX_PENDING - 100)
        st.disconnect()
        self.assertEqual(st.input_room(), -1)


if __name__ == '__main__':
    unittest.main()
