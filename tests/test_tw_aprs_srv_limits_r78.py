"""
    DEV-Testwache R78 (audit C2, KOORDINATION>TESTWACHE-106): the flood limits of the built-in APRS server per
    client, blind from doc/protokolle/foreign_protocols_aprs.md section 3.5 and section 5 (table of limits):
    LINE_MAX 510 / INBUF_MAX 4096 bytes ("overflow closes"), RX_LINES_PER_SEC 10 ("rest dropped"),
    OUT_LINES_MAX 256 / OUT_BYTES_MAX 64 KiB ("oldest lines dropped"), STALL_TIMEOUT 60 s ("client does not
    read"), IDLE_TIMEOUT 1800 s ("no traffic"), LOGIN_TIMEOUT_LOCAL / _PUBLIC 15 / 10 s, FEED_QUEUE_MAX 5000
    ("queue to the server thread"), login brake FAIL_COUNT 5 / FAIL_WINDOW 600 s / FAIL_LOCK 600 s, IPv6 per /64.

    No listener: clients on socket pairs with a pretended address and a test clock; no security system
    (get_security -> None), so only the own brake counts. Calls MD<n>xxx, addresses RFC 5737 / 2001:db8::/32.
"""
import selectors
import socket
import unittest
from unittest import mock

from ax25aprs import aprs_server
from ax25aprs.aprs_server import APRSServer, getNew_APRS_srv_cfg
from ax25aprs.aprs_srv_sec import APRSServerSecurity

PUB = '203.0.113.5'
LAN = '10.0.0.5'
LO = '127.0.0.1'


class Clock:
    def __init__(self, t=10000.0):
        self.t = t

    def __call__(self):
        return self.t


class Base(unittest.TestCase):
    secret_pw = 'a-long-server-pw'

    def setUp(self):
        self.clk = Clock()
        self.sec = APRSServerSecurity(clock=self.clk, get_security=lambda: None)
        self.srv = APRSServer(dict(getNew_APRS_srv_cfg(), secret=aprs_server.hash_secret(self.secret_pw)),
                              'MD9SRV-10', security=self.sec, clock=self.clk)
        self.srv._sel = selectors.DefaultSelector()
        self.addCleanup(self.srv._sel.close)

    def client(self, ip=LO, login=True, sndbuf=None):
        a, b = socket.socketpair()
        if sndbuf:
            a.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, sndbuf)
        a.setblocking(False)
        b.setblocking(False)
        self.addCleanup(a.close)
        self.addCleanup(b.close)
        c = aprs_server._Client(a, ip, self.clk())
        self.srv._clients[a.fileno()] = c
        self.srv._sel.register(a, selectors.EVENT_READ, c)
        if login:
            pw = '' if ip == LO else f' pass {self.secret_pw}'
            self.send(c, b, f'user MD1ABC{pw}\r\n'.encode())
            self.assertTrue(c.logged_in, f'login {ip}')
        return c, b

    def send(self, c, peer, data: bytes):
        """ bytes to the server as the client; the server reads all of it """
        peer.sendall(data)
        for _ in range(len(data) // 4096 + 3):
            if self.closed(c):
                return
            self.srv._read(c)

    @staticmethod
    def closed(c):
        return c.sock.fileno() == -1


class InputLimits(Base):
    """ LINE_MAX 510 / INBUF_MAX 4096 bytes: line / input buffer; overflow closes """

    def test_limits_have_the_spec_values(self):
        self.assertEqual((aprs_server.LINE_MAX, aprs_server.INBUF_MAX), (510, 4096))
        self.assertEqual(aprs_server.RX_LINES_PER_SEC, 10)
        self.assertEqual((aprs_server.OUT_LINES_MAX, aprs_server.OUT_BYTES_MAX), (256, 64 * 1024))
        self.assertEqual((aprs_server.STALL_TIMEOUT, aprs_server.IDLE_TIMEOUT), (60, 1800))
        self.assertEqual((aprs_server.LOGIN_TIMEOUT_LOCAL, aprs_server.LOGIN_TIMEOUT_PUBLIC), (15, 10))
        self.assertEqual(aprs_server.FEED_QUEUE_MAX, 5000)

    def test_line_of_510_taken_511_not(self):
        c, b = self.client()
        drop = self.srv.counts['drop']
        self.send(c, b, b'#' + b'x' * 509 + b'\r\n')
        self.assertEqual(self.srv.counts['drop'], drop, '510 bytes is a line')
        self.send(c, b, b'#' + b'x' * 510 + b'\r\n')
        self.assertEqual(self.srv.counts['drop'], drop + 1, '511 bytes is not taken')
        self.assertFalse(self.closed(c), 'a long line with its end is dropped, the client stays')

    def test_inbuf_4096_without_end_stays_4097_closes(self):
        c, b = self.client()
        self.send(c, b, b'#' + b'y' * 4095)
        self.assertFalse(self.closed(c), '4096 bytes without line end fit the buffer')
        self.send(c, b, b'y')
        self.assertTrue(self.closed(c), '4097 bytes without line end: overflow closes')
        self.assertNotIn(c, self.srv._clients.values())

    def test_inbuf_overflow_before_login_closes(self):
        c, b = self.client(LAN, login=False)
        self.send(c, b, b'u' * 5000)
        self.assertTrue(self.closed(c))

    def test_many_complete_lines_in_one_read_do_not_close(self):
        c, b = self.client()
        self.clk.t += 5
        self.send(c, b, b'# k\r\n' * 900)      # 4500 bytes, all ended: the buffer never holds more than a line
        self.assertFalse(self.closed(c))


class RxRate(Base):
    """ RX_LINES_PER_SEC 10: lines per client and second, rest dropped """

    def test_eleventh_line_in_a_second_dropped_next_second_taken(self):
        c, b = self.client()
        self.clk.t += 2
        drop = self.srv.counts['drop']
        self.send(c, b, b'# filter r/50/8/10\r\n' * 12)
        self.assertEqual(self.srv.counts['drop'] - drop, 2, '12 lines in one second: 2 dropped')
        self.assertFalse(self.closed(c), 'over the rate: dropped, not closed')
        self.clk.t += 1.0
        drop = self.srv.counts['drop']
        self.send(c, b, b'# filter r/50/8/10\r\n' * 10)
        self.assertEqual(self.srv.counts['drop'], drop, 'a new second: 10 lines taken again')

    def test_rate_is_per_client(self):
        c1, b1 = self.client()
        c2, b2 = self.client()
        self.clk.t += 2
        drop = self.srv.counts['drop']
        self.send(c1, b1, b'# a\r\n' * 10)
        self.send(c2, b2, b'# b\r\n' * 10)
        self.assertEqual(self.srv.counts['drop'], drop)


class OutputLimits(Base):
    """ OUT_LINES_MAX 256 / OUT_BYTES_MAX 64 KiB: output buffer per client, oldest lines dropped;
        STALL_TIMEOUT 60 s: client does not read """

    def fill(self, c, n, size):
        for i in range(n):
            self.srv._queue(c, f'MD2XYZ>APRS:>{i:06d} ' + 'z' * (size - 20))

    def test_slow_reader_bounded_newest_kept(self):
        c, b = self.client(sndbuf=4096)
        self.fill(c, 3000, 100)
        self.assertLessEqual(len(c.out), 256)
        self.assertLessEqual(c.out_bytes, 64 * 1024)
        self.assertGreater(c.dropped, 0, 'the overflow is counted')
        self.assertIn(b'>002999 ', bytes(c.out[-1]), 'the newest line is kept')
        self.assertNotIn(b'>000300 ', b''.join(c.out), 'old lines dropped')

    def test_bytes_bound_with_long_lines(self):
        c, b = self.client(sndbuf=4096)
        self.fill(c, 600, 500)                  # 256 x 502 bytes > 64 KiB: the byte bound acts first
        self.assertLessEqual(c.out_bytes, 64 * 1024)
        self.assertLess(len(c.out), 256)
        self.assertEqual(c.out_bytes, sum(len(x) for x in c.out), 'out_bytes matches the buffer')

    def test_stall_closes_after_60s_not_before(self):
        c, b = self.client(sndbuf=4096)
        self.fill(c, 3000, 100)
        t0 = self.clk.t
        self.clk.t = t0 + 59
        self.srv._timeouts(self.clk())
        self.assertFalse(self.closed(c), 'stalled 59 s: still open')
        self.clk.t = t0 + 61
        self.srv._timeouts(self.clk())
        self.assertTrue(self.closed(c), 'stalled over 60 s: closed')

    def test_reader_catching_up_is_not_stalled(self):
        c, b = self.client(sndbuf=4096)
        self.fill(c, 3000, 100)
        t0 = self.clk.t
        self.clk.t = t0 + 30
        for _ in range(200):                    # the client reads everything, the server sends the rest
            try:
                while b.recv(65536):
                    pass
            except BlockingIOError:
                pass
            self.srv._flush(c)
            if not c.out:
                break
        self.assertFalse(c.out, 'the buffer drained')
        self.clk.t = t0 + 61
        self.srv._timeouts(self.clk())
        self.assertFalse(self.closed(c), 'a client that read again is not stalled')


class Timeouts(Base):
    """ IDLE_TIMEOUT 1800 s no traffic; LOGIN_TIMEOUT_LOCAL / _PUBLIC 15 / 10 s time to login """

    def test_idle_1800(self):
        c, b = self.client()
        t0 = self.clk.t
        self.clk.t = t0 + 1790
        self.srv._timeouts(self.clk())
        self.assertFalse(self.closed(c))
        self.clk.t = t0 + 1810
        self.srv._timeouts(self.clk())
        self.assertTrue(self.closed(c), 'no traffic over 1800 s: closed')

    def test_traffic_restarts_idle(self):
        c, b = self.client()
        t0 = self.clk.t
        self.clk.t = t0 + 1700
        self.send(c, b, b'# still here\r\n')
        self.clk.t = t0 + 1810
        self.srv._timeouts(self.clk())
        self.assertFalse(self.closed(c), 'a line 110 s ago: not idle')

    def test_login_time_public_10_local_15(self):
        pub, _ = self.client(PUB, login=False)
        lan, _ = self.client(LAN, login=False)
        lo, _ = self.client(LO, login=False)
        t0 = self.clk.t
        self.clk.t = t0 + 9
        self.srv._timeouts(self.clk())
        self.assertEqual([self.closed(x) for x in (pub, lan, lo)], [False, False, False])
        self.clk.t = t0 + 11
        self.srv._timeouts(self.clk())
        self.assertEqual([self.closed(x) for x in (pub, lan, lo)], [True, False, False], 'public: 10 s')
        self.clk.t = t0 + 16
        self.srv._timeouts(self.clk())
        self.assertEqual([self.closed(x) for x in (lan, lo)], [True, True], 'local: 15 s')


class FeedQueue(Base):
    """ FEED_QUEUE_MAX 5000: queue to the server thread; feed never blocks """

    def test_5001st_packet_dropped_and_counted(self):
        with mock.patch.object(APRSServer, 'running', new_callable=mock.PropertyMock, return_value=True):
            for i in range(5000):
                self.srv.feed(f'MD2XYZ>APRS:>{i}', {}, 'rf')
            drop = self.srv.counts['drop']
            self.srv.feed('MD2XYZ>APRS:>over', {}, 'rf')
        self.assertEqual(self.srv._feed.qsize(), 5000)
        self.assertEqual(self.srv.counts['drop'], drop + 1, 'the packet over the queue is counted as drop')

    def test_feed_is_only_with_feed_is(self):
        with mock.patch.object(APRSServer, 'running', new_callable=mock.PropertyMock, return_value=True):
            self.srv.feed('MD2XYZ>APRS:>is', {}, 'is')
        self.assertEqual(self.srv._feed.qsize(), 0, 'feed_is off (default): own APRS-IS reception not passed on')


class LoginBrake(Base):
    """ normal -> locked 600 s after 5 failures in 600 s (FAIL_COUNT, FAIL_WINDOW, FAIL_LOCK); IPv6 per /64 """

    def fail_login(self, ip):
        c, b = self.client(ip, login=False)
        self.send(c, b, b'user MD1ABC pass wrong-password-xx\r\n')
        self.assertTrue(self.closed(c))

    def test_five_failures_lock_600s(self):
        for _ in range(4):
            self.fail_login(PUB)
        self.assertTrue(self.sec.admit(PUB), '4 failures: not yet locked')
        self.assertEqual(self.sec.login_wait(PUB, 'MD1ABC'), 0)
        self.fail_login(PUB)
        self.assertFalse(self.sec.admit(PUB), '5 failures: locked')
        t0 = self.clk.t
        self.clk.t = t0 + 595
        self.assertFalse(self.sec.admit(PUB), 'still locked before 600 s')
        self.clk.t = t0 + 605
        self.assertTrue(self.sec.admit(PUB), 'free again after 600 s')

    def test_locked_address_right_password_still_refused(self):
        for _ in range(5):
            self.fail_login(PUB)
        c, b = self.client(PUB, login=False)
        self.send(c, b, f'user MD1ABC pass {self.secret_pw}\r\n'.encode())
        self.assertFalse(c.logged_in, 'while locked even the right password does not log in')

    def test_failures_older_than_window_do_not_count(self):
        for _ in range(4):
            self.fail_login(PUB)
        self.clk.t += 610
        self.fail_login(PUB)
        self.assertTrue(self.sec.admit(PUB), '4 old + 1 new failure in 600 s: not locked')

    def test_other_address_not_locked(self):
        for _ in range(5):
            self.fail_login(PUB)
        self.assertTrue(self.sec.admit('198.51.100.7'))

    def test_ipv6_counted_per_64(self):
        for n in range(5):
            self.fail_login(f'2001:db8:0:1::{n + 1}')
        self.assertFalse(self.sec.admit('2001:db8:0:1::abcd'), 'same /64: locked')
        self.assertTrue(self.sec.admit('2001:db8:0:2::1'), 'other /64: free')

    def test_loopback_never_braked(self):
        for _ in range(8):
            c, b = self.client(LO, login=False)
            self.send(c, b, b'user MD1ABC pass wrong-password-xx\r\n')
        self.assertTrue(self.sec.admit(LO))


if __name__ == '__main__':
    unittest.main()
