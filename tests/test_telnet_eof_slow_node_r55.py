"""
KOORDINATION>AX25-91 (DEV-Testwache F3, login soak R54): 'printf "call\\r\\npw\\r\\nECHO x\\r\\n" | nc' against a
busy node. The command line arrives while the password is checked (AUTH_WAIT) and goes with the login
(queued_lines) into the link; the server never counted it as input waiting. After the EOF it ended the session
EOF_QUIET_SEC after the first output of the link (the connect text): a node slower than that lost the answer.
Now the session waits while its input is still in the link (port backlog, not sent or not acknowledged by the
node yet), and the quiet time counts from then.
The slow node: the virtual station hands PoPT its I frames SLOW_SEC late. Example values only (calls MD1xxx).
"""
import time
import unittest

import cli  # noqa: F401  # Must be imported before UserDB/cfg to avoid circular imports.
from ax25.ax25_ports.telnet import telnet_auth
from ax25.ax25_ports.telnet import telnet_server
from ax25.ax25_ports.telnet.virtual_l2 import VirtualStation
from ax25.ax25_l2.ax25dec_enc import AX25Frame
from tests import test_telnet_dauerbetrieb as dauer
from tests import test_telnet_half_close_r42 as half

PW_CALL = 'MD1HCS'
PASSWORD = 'Tst-sl-4821'
SLOW_SEC = 2.5                  # > EOF_QUIET_SEC


def slow_node(test, delay=SLOW_SEC):
    """ I frames of the stations reach PoPT delay seconds late (busy node: GC pause, full node, Pi) """
    real_take, real_has = VirtualStation.take_rx_frames, VirtualStation.has_rx

    def take(vs):
        held = vs.__dict__.setdefault('_test_held', [])
        now = time.monotonic()
        for raw in real_take(vs):
            frame = AX25Frame()
            frame.decode_ax25frame(bytes(raw))
            held.append((now + delay if frame.ctl_byte.flag == 'I' else now, raw))
        out = []
        while held and held[0][0] <= now:       # in order: nothing overtakes a held I frame
            out.append(held.pop(0)[1])
        return out

    def has_rx(vs):
        held = vs.__dict__.get('_test_held')
        return real_has(vs) or bool(held and held[0][0] <= time.monotonic())
    VirtualStation.take_rx_frames, VirtualStation.has_rx = take, has_rx
    test.addCleanup(setattr, VirtualStation, 'take_rx_frames', real_take)
    test.addCleanup(setattr, VirtualStation, 'has_rx', real_has)


class TestEofSlowNode(unittest.TestCase):
    def setUp(self):
        self.stack = half._Stack()
        self.stack.setUp()
        self.addCleanup(self.stack.tearDown)
        entry = self.stack.port._popt_handler.userDB.get_entry(PW_CALL, add_new=True)
        telnet_auth.apply_password(entry, PASSWORD, iterations=1000)
        telnet_auth.set_access(entry, 'password')

    def test_line_typed_during_the_check_slow_node(self):
        slow_node(self)
        got, closed = half.piped(self.stack.addr, PW_CALL.lower().encode() + b'\r\n' + PASSWORD.encode()
                            + b'\r\nECHO piped-slow\r\n')
        self.assertTrue(closed, got[-200:])
        self.assertIn(b'piped-slow', got.replace(b'ECHO piped-slow', b''))
        self.stack.assert_all_gone()

    def test_online_line_slow_node(self):
        """ call login: lines handed on online - the same wait """
        slow_node(self)
        got, closed = half.piped(self.stack.addr, dauer.USERS[0].lower().encode() + b'\r\nECHO piped-on\r\n')
        self.assertTrue(closed, got[-200:])
        self.assertIn(b'piped-on', got.replace(b'ECHO piped-on', b''))
        self.stack.assert_all_gone()

    def test_still_ends_in_time(self):
        """ the wait ends with EOF_DRAIN_SEC at the latest (node far too slow) """
        slow_node(self, delay=telnet_server.EOF_DRAIN_SEC + 30)
        t0 = time.time()
        got, closed = half.piped(self.stack.addr, PW_CALL.lower().encode() + b'\r\n' + PASSWORD.encode()
                            + b'\r\nECHO never\r\n')
        self.assertTrue(closed)
        self.assertLess(time.time() - t0, telnet_server.EOF_DRAIN_SEC + telnet_server.FLUSH_TIMEOUT + 3)


if __name__ == '__main__':
    unittest.main()
