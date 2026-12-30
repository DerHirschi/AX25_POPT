"""
Telnet hardening, special cases (KOORDINATION R40): IAC cases the earlier tests do not cover, line ends and
UTF-8 split over TCP segments, aborts while a session takeover is pending, a flood of connections over
max_sessions, a client that never reads. Every full stack test ends with nothing left over (session, station,
reserved call, AX.25 connection).

Example values only: calls MD..., loopback, server port chosen by the OS.
"""
import socket
import sys
import threading
import time
import unittest
import unittest.mock

from ax25.ax25_ports.telnet import telnet_auth, telnet_server
from ax25.ax25_ports.telnet.telnet_proto import TelnetDecoder, LineEditor, IAC, SB, SE, DO, WONT, NOP, AYT
from tests.test_telnet_dauerbetrieb import _Stack, USERS, PARALLEL, wait_until
from tests.test_telnet_port import Client

PW_CALL = 'MD2EDG'
PW = 'geheim34'
OPT_TIMING_MARK = 6


class TestDecoderSpecialCases(unittest.TestCase):
    def feed_bytewise(self, data: bytes):
        dec = TelnetDecoder()
        out, answer = bytearray(), bytearray()
        for byte in data:
            o, a = dec.feed(bytes((byte,)))
            out += o
            answer += a
        return bytes(out), bytes(answer)

    def test_se_without_sb_is_dropped(self):
        self.assertEqual(TelnetDecoder().feed(b'A' + bytes((IAC, SE)) + b'B'), (b'AB', b''))

    def test_non_command_byte_after_iac_is_data(self):
        # R42 (test_telnet_raw_ff_r42): IAC + a byte below 240 is no telnet command - a raw client's Latin-1 0xFF,
        # both bytes stay data (before: both dropped)
        self.assertEqual(TelnetDecoder().feed(b'A' + bytes((IAC, 0)) + b'B'), (b'A\xff\x00B', b''))

    def test_ayt_answered_nop_ignored(self):
        # AYT: answered since R42 (KOORDINATION decision B, test_telnet_ayt_r42), NOP stays without answer
        self.assertEqual(TelnetDecoder().feed(bytes((IAC, AYT)) + b'x' + bytes((IAC, NOP))), (b'x', b'\r\n[Yes]\r\n'))
        self.assertEqual(TelnetDecoder().feed(b'x' + bytes((IAC, NOP))), (b'x', b''))

    def test_escaped_iac_inside_sb_does_not_end_it(self):
        data = bytes((IAC, SB, 24, IAC, IAC, 1, 2, IAC, SE)) + b'call'
        self.assertEqual(TelnetDecoder().feed(data), (b'call', b''))
        self.assertEqual(self.feed_bytewise(data), (b'call', b''))

    def test_timing_mark_refused_once(self):
        dec = TelnetDecoder()
        self.assertEqual(dec.feed(bytes((IAC, DO, OPT_TIMING_MARK))), (b'', bytes((IAC, WONT, OPT_TIMING_MARK))))
        self.assertEqual(dec.feed(bytes((IAC, DO, OPT_TIMING_MARK)) * 5), (b'', b''))      # no loop (RFC 854)

    def test_bytewise_equals_whole_for_mixed_stream(self):
        data = (b'md' + bytes((IAC, NOP, IAC, DO, 1, IAC, SB, 31, 0, 80, IAC, IAC, IAC, SE, IAC, IAC)) + b'1'
                + bytes((IAC, SE, IAC, 0)) + b'x\r\n')
        self.assertEqual(self.feed_bytewise(data), TelnetDecoder().feed(data))


class TestLineEndsOverSegments(unittest.TestCase):
    def feed(self, *parts) -> list:
        editor = LineEditor()
        lines = []
        for part in parts:
            lines += editor.feed(part)
        return lines

    def test_cr_lf_split(self):
        self.assertEqual(self.feed(b'md1abc\r', b'\n'), [b'md1abc'])

    def test_cr_nul_split(self):
        self.assertEqual(self.feed(b'md1abc\r', b'\x00'), [b'md1abc'])

    def test_cr_then_text(self):
        self.assertEqual(self.feed(b'one\r', b'two\n'), [b'one', b'two'])

    def test_utf8_split_stays_one_line(self):
        self.assertEqual(self.feed(b'md1\xc3', b'\x84\r\n'), ['md1Ä'.encode()])


class _PwStack(_Stack):
    def setUp(self):
        super().setUp()
        entry = self.port._popt_handler.userDB.get_entry(PW_CALL, add_new=True)
        telnet_auth.apply_password(entry, PW, iterations=1000)
        telnet_auth.set_access(entry, 'password')

    def login_pw(self, expect=b')>'):
        c = Client(self.addr)
        self.assertIsNotNone(c.read_until(b'Call: ', timeout=5))
        c.send(PW_CALL.encode() + b'\r\n')
        self.assertIsNotNone(c.read_until(b'Password: ', timeout=5))
        c.send(PW.encode() + b'\r\n')
        if expect is not None:
            self.assertIsNotNone(c.read_until(expect, timeout=15), expect)
        return c

    def answers(self, c) -> bool:
        c.send(b'?\r\n')
        return c.read_until(b'ROUTES', timeout=10) is not None


class TestLoginOverSegments(_PwStack):
    def test_call_with_utf8_split_is_refused_cleanly(self):
        c = Client(self.addr)
        c.read_until(b'Call: ')
        c.send(b'md1\xc3')
        time.sleep(0.1)
        c.send(b'\x84\r\n')
        self.assertIsNotNone(c.read_until(b'Invalid callsign.', timeout=5))
        self.assertIsNotNone(c.read_until(b'Call: ', timeout=5))           # the dialog goes on
        c.send(USERS[0].encode() + b'\r')
        time.sleep(0.1)
        c.send(b'\n')                                                     # CR | LF in two segments: one line
        self.assertIsNotNone(c.read_until(b')>', timeout=10))
        self.assertNotIn(b'Invalid callsign.', c.buf)
        c.close()
        self.assert_all_gone()


class TestTakeoverSpecialCases(_PwStack):
    def test_new_login_vanishes_while_it_waits(self):
        old = self.login_pw()
        new = self.login_pw(expect=None)
        new.sock.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, b'\x01\x00\x00\x00\x00\x00\x00\x00')
        new.close()                                                       # RST, right after the password
        old.close()
        self.assert_all_gone()
        again = self.login_pw()                                           # nothing stuck: the call is free
        self.assertTrue(self.answers(again))
        again.close()
        self.assert_all_gone()

    def test_old_session_does_not_end_in_time(self):
        old = self.login_pw()
        with unittest.mock.patch.object(telnet_server, 'TAKEOVER_WAIT_SEC', 0.5), \
                unittest.mock.patch.object(self.port, 'submit_client_closed', lambda session: None):
            self.login_pw(expect=b'Already connected.').close()
        self.assertEqual(self.port.session_count(), 1)
        self.assertTrue(self.answers(old))                                # the old one still works
        old.close()
        self.assert_all_gone()

    def test_two_takeovers_at_once_leave_one_session(self):
        """ Both want the old session. Whatever the order (one waits and then gets 'Already connected.', or the
        second takes over the first in turn): when no takeover waits any more, exactly one session is online and
        exactly one client answers; nothing is left over. """
        old = self.login_pw()
        clients = [None, None]

        def run(i):
            clients[i] = self.login_pw(expect=None)
        threads = [threading.Thread(target=run, args=(i,)) for i in range(2)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(15)
        self.assertTrue(old.closed(15))
        server = self.port.server

        def settled():
            return (not any(s.takeover_until for s in server.sessions())
                    and self.port.session_count() == 1 and len(self.port._reserved) == 1)
        self.assertTrue(wait_until(settled, telnet_server.TAKEOVER_WAIT_SEC + 15))
        time.sleep(0.5)
        self.assertTrue(settled())
        answering = 0
        for c in clients:
            if c.closed(0.5):
                continue                                                  # taken over in turn
            c.buf = b''
            c.send(b'?\r\n')
            answering += c.read_until(b'ROUTES', timeout=5) is not None   # the other one is back at 'Call: '
        self.assertEqual(answering, 1)
        for c in clients:
            c.close()
        old.close()
        self.assert_all_gone()


class TestFlood(_PwStack):
    def test_connections_over_max_sessions(self):
        idle = [Client(self.addr) for _ in range(PARALLEL + 10)]          # max_sessions of the stack
        for c in idle:
            self.assertIsNotNone(c.read_until(b'Call: ', timeout=10))
        extra = Client(self.addr)
        self.assertIsNotNone(extra.read_until(b'Too many connections, try again later.', timeout=10))
        self.assertTrue(extra.closed(5))
        extra.close()
        for c in idle:
            c.close()
        self.assert_all_gone()
        c = self.login(USERS[1])                                          # the port works afterwards
        c.close()
        self.assert_all_gone()

    def test_client_that_never_reads(self):
        c = Client(self.addr)
        c.sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4096)
        c.read_until(b'Call: ')
        c.send(USERS[2].encode() + b'\r\n')
        self.assertIsNotNone(c.read_until(b')>', timeout=10))
        (session,) = [s for s in self.port.server.sessions() if s.call == USERS[2]]
        session.sock.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 4096)
        if sys.platform == 'darwin':
            # R83 Mac M4: macOS keeps SO_RCVBUF at 256 KiB when set after connect and the test Mac makes little
            # output - the real buffers do not fill in 30 s; the kernel that takes nothing more is simulated
            from tests.test_telnet_send_stall_r83 import FullKernel
            session.sock = FullKernel(session.sock)
        # R83 Mac M4: macOS buffers so much that MAX_OUT_BUF may never be reached - the stall limit ends it then
        with unittest.mock.patch.object(telnet_server, 'MAX_OUT_BUF', 16 * 1024), \
                unittest.mock.patch.object(telnet_server, 'SEND_STALL_S', 5.0):
            end = time.time() + 30
            while time.time() < end and self.port.session_count():
                try:
                    c.send(b'?\r\n' * 20)                                 # lots of output, never read
                except OSError:
                    break
                time.sleep(0.05)
            self.assertTrue(wait_until(lambda: self.port.session_count() == 0, 30), 'session not ended')
        c.close()
        self.assert_all_gone()


if __name__ == '__main__':
    unittest.main()
