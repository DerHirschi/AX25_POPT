"""
PRIO 44 (DEV-AX25): AXIP - is the UDP port of the other station open? (ax25/ax25_ports/axip_watch.py)

Unit tests with a clock of their own, and the real AXIP socket code on 127.0.0.1 (Linux: a closed UDP port answers
with ICMP port unreachable, IP_RECVERR). Addresses of peers are RFC 5737 examples, calls invented (MD<n>xxx).
"""
import logging
import socket
import sys
import time
import unittest
from types import SimpleNamespace
from unittest import mock

from ax25.ax25_l2.ax25dec_enc import AX25Frame
from ax25.ax25_ports import axip_watch as aw
from ax25.ax25_ports.ax25Port_AXIP import AXIP, RX_ERR_ROUNDS
from cfg.default_config import getNew_port_cfg
from cfg.logger_config import logger as popt_logger

PEER = ('192.0.2.7', 10093)
CALL = 'MD4XYZ'


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


class _Log(logging.Handler):
    def __init__(self):
        super().__init__()
        self.records = []

    def emit(self, record):
        self.records.append(record)

    def lines(self, level):
        return [r.getMessage() for r in self.records if r.levelno == level]


class _Base(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.log = _Log()
        self.logger = logging.getLogger('test_axip_watch')
        self.logger.propagate = False
        self.logger.setLevel(logging.DEBUG)
        self.logger.addHandler(self.log)
        self.addCleanup(self.logger.removeHandler, self.log)
        self.block = False
        self.w = aw.AxipWatch(2, self.logger, clock=self.clock, block=lambda: self.block)

    def at(self, seconds):
        self.clock.now += seconds
        self.w.cron()

    def warnings(self):
        return self.log.lines(logging.WARNING)

    def findings(self):
        snap = self.w.snapshot()
        return sorted(snap[0]['findings']) if snap else []

    def attempt(self, answered=False, station_sends_after=False, linked=False):
        """ we are quiet for ATTEMPT_QUIET_S from the peer, send, and it answers or not. linked: its own frame
            belongs to a running link (R46 MUSS-2a: only such frames confirm a failed attempt for the block) """
        self.at(aw.ATTEMPT_GAP_S + 1)
        self.w.tx(PEER)
        if answered:
            self.at(5)
            self.w.rx(CALL, PEER)
            return
        self.at(aw.ATTEMPT_ANSWER_S + 1)
        if station_sends_after:
            self.at(10)
            self.w.rx(CALL, PEER, linked=linked)   # e.g. its NODES broadcast: alive, our call did not get through


class TestPortClosedICMP(_Base):
    def setUp(self):
        super().setUp()
        self.w.rx(CALL, PEER)
        self.w.tx(PEER)

    def test_three_icmp_make_a_finding(self):
        for _ in range(aw.UNREACH_COUNT - 1):
            self.w.unreachable_icmp(PEER)
            self.at(60)
        self.assertEqual(self.warnings(), [])
        self.w.unreachable_icmp(PEER)
        self.assertEqual(self.findings(), ['A'])
        self.assertEqual(len(self.warnings()), 1)
        line = self.warnings()[0]
        self.assertIn(f'AXIP {CALL} host-', line)                    # masked address (fmt_addr), call
        self.assertIn(':10093', line)
        self.assertNotIn(PEER[0], line)
        self.assertIn('ICMP reports the UDP port closed', line)       # a suspicion (SOLL-1)
        self.assertIn('open UDP 10093', line)

    def test_a_frame_from_there_ends_it(self):
        for _ in range(aw.UNREACH_COUNT):
            self.w.unreachable_icmp(PEER)
        self.w.rx(CALL, PEER)
        self.assertEqual(self.findings(), [])
        infos = self.log.lines(logging.INFO)
        self.assertTrue(any('ended' in line for line in infos))
        self.assertFalse(any('host-' in line or PEER[0] in line for line in infos))   # INFO without address

    def test_end_line_only_after_a_logged_start(self):
        """ CLEANUP>R39: forged ICMP + the next real frame, again and again: one start and one end line per hour,
        not one INFO line per cycle """
        for _ in range(10):
            self.w.tx(PEER)
            for _ in range(aw.UNREACH_COUNT):
                self.w.unreachable_icmp(PEER)
            self.w.rx(CALL, PEER)
            self.at(30)
        self.assertEqual(len(self.warnings()), 1)
        self.assertEqual(len([x for x in self.log.lines(logging.INFO) if 'ended' in x]), 1)

    def test_spread_icmp_is_no_finding(self):
        for _ in range(5):
            self.w.tx(PEER)
            self.w.unreachable_icmp(PEER)
            self.at(aw.UNREACH_WINDOW_S / 2 + 1)
        self.assertEqual(self.findings(), [])

    def test_warning_once_per_hour(self):
        for _ in range(20):
            self.w.tx(PEER)
            self.w.unreachable_icmp(PEER)
            self.at(60)
        self.assertEqual(len(self.warnings()), 1)
        self.at(aw.WARN_EVERY_S)
        self.w.tx(PEER)
        for _ in range(aw.UNREACH_COUNT):
            self.w.unreachable_icmp(PEER)
        self.assertEqual(len(self.warnings()), 2)

    def test_icmp_for_an_address_we_did_not_send_to_is_dropped(self):
        """ SOLL-2: forged ICMP for other addresses neither fill the table nor write lines """
        before = len(self.w._peers)
        for n in range(2000):
            self.w.unreachable_icmp((f'10.{n // 250}.{n % 250}.9', 10093))
        self.assertEqual((len(self.w._peers), self.w.icmp_dropped, self.warnings()), (before, 2000, []))
        self.assertIn(PEER[0], self.w._peers)                        # the real entry is still there

    def test_icmp_long_after_our_last_frame_is_dropped(self):
        self.at(aw.UNREACH_WINDOW_S + 1)
        for _ in range(aw.UNREACH_COUNT):
            self.w.unreachable_icmp(PEER)
        self.assertEqual(self.findings(), [])


class TestWarningCap(_Base):
    def test_no_end_line_for_a_start_left_out_by_the_cap(self):
        """ CLEANUP-5 remainder: a start the per-port cap left out gives no 'ended' line either """
        peers = [(f'192.0.2.{n + 1}', 10093) for n in range(aw.WARN_MAX_PER_HOUR + 5)]
        for peer in peers:
            self.w.rx(CALL, peer)
            self.w.tx(peer)
            for _ in range(aw.UNREACH_COUNT):
                self.w.unreachable_icmp(peer)
        self.assertEqual(len(self.warnings()), aw.WARN_MAX_PER_HOUR)
        for peer in peers:
            self.w.rx(CALL, peer)
        self.assertEqual(len([x for x in self.log.lines(logging.INFO) if 'ended' in x]), aw.WARN_MAX_PER_HOUR)

    def test_at_most_20_per_port_and_hour(self):
        for n in range(30):
            ip = f'192.0.2.{n + 1}'
            self.w.rx(CALL, (ip, 10093))
            self.w.tx((ip, 10093))
            for _ in range(aw.UNREACH_COUNT):
                self.w.unreachable_icmp((ip, 10093))
        self.assertEqual(len(self.warnings()), aw.WARN_MAX_PER_HOUR)
        self.at(3601)
        self.w.rx(CALL, ('198.51.100.1', 10093))
        self.w.tx(('198.51.100.1', 10093))
        for _ in range(aw.UNREACH_COUNT):
            self.w.unreachable_icmp(('198.51.100.1', 10093))
        self.assertIn('(+10 AXIP warnings of this port left out', self.warnings()[-1])


class TestSourcePortWanders(_Base):
    def test_changes_make_a_finding_and_end_when_stable(self):
        for port in (10093, 40001, 40002, 40003):
            self.w.rx(CALL, (PEER[0], port))
            self.at(60)
        self.assertEqual(self.findings(), ['B'])
        self.assertIn('fixed UDP port forwarding', self.warnings()[0])
        self.at(aw.PORT_WINDOW_S + 1)
        self.assertEqual(self.findings(), [])

    def test_two_calls_behind_one_address_are_no_change(self):
        for _ in range(5):
            self.w.rx(CALL, (PEER[0], 40001))
            self.w.rx('MD4ABC', (PEER[0], 40002))
            self.at(60)
        self.assertEqual(self.findings(), [])


class TestOnlyAfterOwnTransmission(_Base):
    def setUp(self):
        super().setUp()
        self.w.rx(CALL, PEER)

    def test_finding(self):
        for _ in range(aw.FAILS_NEEDED):
            self.attempt(station_sends_after=True)
        self.assertEqual(self.findings(), ['C'])
        self.assertIn('only reachable shortly after its own transmission', self.warnings()[0])

    def test_answered_attempt_ends_it(self):
        for _ in range(aw.FAILS_NEEDED):
            self.attempt(station_sends_after=True)
        self.attempt(answered=True)
        self.assertEqual(self.findings(), [])

    def test_away_for_a_while_is_no_finding(self):
        """ Koordination: a neighbour that is away for 20 min (no frames at all) and then comes back """
        for _ in range(6):
            self.attempt()                  # unanswered, it does not send either
        self.at(60)
        self.w.rx(CALL, PEER)               # back
        self.attempt(answered=True)
        self.assertEqual(self.findings(), [])
        self.assertEqual(self.warnings(), [])

    def test_away_twice_is_no_finding(self):
        for _ in range(2):
            for _ in range(4):
                self.attempt()
            self.at(60)
            self.w.rx(CALL, PEER)
        self.assertEqual(self.findings(), [])

    def test_t1_repeats_of_one_connect_are_one_attempt(self):
        self.at(aw.ATTEMPT_QUIET_S + 1)
        for _ in range(10):                 # SABM, N2 = 10, T1 = 3 s
            self.w.tx(PEER)
            self.at(3)
        self.at(30)
        self.w.rx(CALL, PEER)
        self.assertEqual(list(self.w._peers[PEER[0]].results), [False])

    def test_address_never_heard_is_no_attempt(self):
        other = ('198.51.100.3', 10093)
        for _ in range(6):
            self.at(aw.ATTEMPT_GAP_S + 1)
            self.w.tx(other)
        self.assertEqual(self.w._peers[other[0]].attempt_last, None)


class TestBlock(_Base):
    def _closed(self):
        self.w.rx(CALL, PEER)
        for _ in range(aw.FAILS_NEEDED):
            self.attempt(station_sends_after=True, linked=True)

    def test_off_by_default(self):
        self._closed()
        self.at(aw.BLOCK_AFTER_S + 60)
        self.assertFalse(self.w.unreachable(ip=PEER[0]))
        self.assertFalse(self.w.unreachable(call=CALL))
        self.assertFalse(any('route' in line for line in self.warnings()))
        self.assertFalse(aw.AxipWatch(0, self.logger).unreachable(ip=PEER[0]))
        self.assertIs(getNew_port_cfg()['parm_axip_watch_block'], False)     # R46: offered, off by default
        self.assertTrue(getNew_port_cfg()['parm_axip_watch'])

    def test_icmp_alone_never_blocks(self):
        """ SOLL-1: ICMP can be forged """
        self.block = True
        self.w.rx(CALL, PEER)
        for _ in range(int(aw.BLOCK_AFTER_S * 2 / 300)):
            self.w.tx(PEER)
            for _ in range(aw.UNREACH_COUNT):
                self.w.unreachable_icmp(PEER)
            self.at(300)
        self.assertEqual(self.findings(), ['A'])
        self.assertFalse(self.w.unreachable(ip=PEER[0]))

    def test_after_30_min_for_60_min(self):
        self.block = True
        self._closed()
        self.at(aw.BLOCK_AFTER_S - 120)
        self.assertFalse(self.w.unreachable(call=CALL))
        for _ in range(4):
            self.at(60)
            self.w.rx(CALL, PEER)           # still sends on its own, C stays
        self.assertTrue(self.w.unreachable(call=CALL))
        self.assertTrue(self.w.unreachable(ip=PEER[0]))
        self.assertTrue(self.w.snapshot()[0]['blocked'])
        for _ in range(int(aw.BLOCK_FOR_S / 600)):
            self.at(600)
            self.w.rx(CALL, PEER)
        self.assertFalse(self.w.unreachable(call=CALL))      # lifted after 60 min, no new block for this episode

    def test_ends_with_an_answered_call(self):
        self.block = True
        self._closed()
        for _ in range(int(aw.BLOCK_AFTER_S / 300) + 1):
            self.at(300)
            self.w.rx(CALL, PEER)
        self.assertTrue(self.w.unreachable(call=CALL))
        self.attempt(answered=True)
        self.assertFalse(self.w.unreachable(call=CALL))

    def test_port_wandering_alone_never_blocks(self):
        self.block = True
        for n in range(40):
            self.w.rx(CALL, (PEER[0], 40000 + n))
            self.at(120)
        self.assertEqual(self.findings(), ['B'])
        self.assertFalse(self.w.unreachable(call=CALL))


class TestTable(_Base):
    def test_bounded(self):
        for n in range(aw.MAX_PEERS + 50):
            self.w.rx(CALL, (f'10.{n // 250}.{n % 250}.1', 10093))
        self.assertEqual(len(self.w._peers), aw.MAX_PEERS)


@unittest.skipUnless(sys.platform.startswith('linux'), 'ICMP via IP_RECVERR: Linux')
class TestRealSocket(unittest.TestCase):
    """ real AXIP._tx_device/_rx on 127.0.0.1: a closed UDP port answers with ICMP port unreachable """

    def setUp(self):
        self.log = _Log()
        logger = popt_logger
        logger.addHandler(self.log)
        self.addCleanup(logger.removeHandler, self.log)
        free = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        free.bind(('127.0.0.1', 0))
        self.closed = free.getsockname()
        free.close()                                       # nothing listens there now
        self.port = AXIP.__new__(AXIP)
        self.port.port_id = 5
        self.port._port_cfg = dict(getNew_port_cfg())
        self.port._port_param = ('127.0.0.1', 0)
        self.port._mcast_server = None
        self.port._loop_is_running = True
        self.port._popt_handler = SimpleNamespace(get_mcast_server=lambda: None)
        self.port._axip_watch = aw.AxipWatch(5, logger)
        self.port.init()                                   # real socket, IP_RECVERR
        self.addCleanup(self.port.close_device)
        self.sock = self.port.device

    def _frame(self, addr):
        frame = AX25Frame(dict(from_call_str='MD1AAA', to_call_str=CALL, axip_add=addr))
        frame.ctl_byte.UIcByte()
        frame.pid_byte.text()
        frame.payload = b'test'
        frame.encode_ax25frame()
        return frame

    def _pump(self):
        end = time.time() + 0.3
        while time.time() < end:
            self.port._rx()
            time.sleep(0.01)

    def test_icmp_port_unreachable_is_seen_and_the_socket_stays(self):
        self.port._axip_watch.rx(CALL, self.closed)       # a peer we have heard (A does not need it)
        for _ in range(aw.UNREACH_COUNT):
            self.port._tx_device(self._frame(self.closed))
            self._pump()
        self.assertIs(self.port.device, self.sock)         # no reinit
        self.assertGreaterEqual(self.port._axip_watch.icmp_seen, aw.UNREACH_COUNT)
        self.assertEqual(sorted(self.port.axip_watch_snapshot()[0]['findings']), ['A'])
        warnings = self.log.lines(logging.WARNING)
        self.assertEqual(sum('ICMP reports the UDP port closed' in w for w in warnings), 1, warnings)
        self.assertFalse(any('127.0.0.1' in w for w in warnings))
        self.assertEqual(self.log.lines(logging.ERROR), [])

    def test_switch_off_no_recverr_no_finding(self):
        self.port._port_cfg['parm_axip_watch'] = False
        self.port.close_device()
        self.port._loop_is_running = True
        self.port.init()
        for _ in range(aw.UNREACH_COUNT):
            self.port._tx_device(self._frame(self.closed))
            self._pump()
        self.assertEqual(self.port.axip_watch_snapshot(), [])
        self.assertEqual(self.port._axip_watch.icmp_seen, 0)
        self.assertEqual(self.log.lines(logging.ERROR), [])


class _RefusingSocket:
    """ SOLL-3: recvfrom raises ECONNREFUSED (Linux, pending ICMP) or WSAECONNRESET (Windows) `fails` times, then
    returns one datagram; the error queue is empty """

    def __init__(self, fails, exc, datagram):
        self.fails, self.exc, self.datagram = fails, exc, datagram
        self.errqueue_reads = 0
        self.closed = False

    def recvfrom(self, size):
        if self.fails:
            self.fails -= 1
            raise self.exc()
        if self.datagram is None:
            raise BlockingIOError()
        data, self.datagram = self.datagram, None
        return data, ('192.0.2.7', 10093)

    def recvmsg(self, *args):
        self.errqueue_reads += 1
        raise BlockingIOError()

    def close(self):
        self.closed = True


class TestReceiveGoesOn(unittest.TestCase):
    """ SOLL-3: many refused datagrams in a row: _rx goes on, no reinit, no ERROR, then a normal frame """

    def _port(self, sock):
        port = AXIP.__new__(AXIP)
        port.port_id = 5
        port._port_cfg = dict(getNew_port_cfg())
        port.device = sock
        port._axip_watch = aw.AxipWatch(5, popt_logger)
        return port

    def _datagram(self):
        from ax25 import crc_x25
        frame = AX25Frame(dict(from_call_str=CALL, to_call_str='MD1AAA'))
        frame.ctl_byte.UIcByte()
        frame.pid_byte.text()
        frame.payload = b'test'
        frame.encode_ax25frame()
        raw = bytes(frame.data_bytes)
        return raw + bytes.fromhex(hex(crc_x25(raw))[2:].zfill(4))[::-1], raw

    def _run(self, exc, icmp_seen):
        log = _Log()
        popt_logger.addHandler(log)
        self.addCleanup(popt_logger.removeHandler, log)
        datagram, raw = self._datagram()
        sock = _RefusingSocket(500, exc, datagram)
        port = self._port(sock)
        calls = 500 // RX_ERR_ROUNDS                # each call reads on after up to RX_ERR_ROUNDS errors
        got = [port._rx() for _ in range(calls + 1)]
        self.assertTrue(all(not buf.raw_data for buf in got[:calls]))
        self.assertEqual(got[calls].raw_data, raw)
        self.assertIs(port.device, sock)
        self.assertFalse(sock.closed)
        self.assertEqual(log.lines(logging.ERROR) + log.lines(logging.WARNING), [])
        self.assertEqual(port._axip_watch.icmp_seen, icmp_seen)
        return sock, port

    @unittest.skipUnless(sys.platform.startswith('linux'), 'IP_RECVERR path: Linux')
    def test_linux_econnrefused(self):
        sock, _port = self._run(ConnectionRefusedError, 0)         # error queue empty: nothing to count
        self.assertEqual(sock.errqueue_reads, 500)                   # one empty read per error

    def test_windows_wsaeconnreset_is_only_counted(self):
        from ax25.ax25_ports import ax25Port_AXIP
        with mock.patch.object(ax25Port_AXIP.sys, 'platform', 'win32'):
            sock, port = self._run(ConnectionResetError, 500)
        self.assertEqual(sock.errqueue_reads, 0)
        self.assertEqual(port.axip_watch_snapshot(), [])              # no finding A on Windows (KANN-2)


    def test_datagram_after_errors_in_the_same_call(self):
        """ SECURITY>AX25-4 SOLL-1: ICMP errors before a datagram do not delay it to the next call """
        datagram, raw = self._datagram()
        sock = _RefusingSocket(RX_ERR_ROUNDS - 1, ConnectionResetError, datagram)
        port = self._port(sock)
        with mock.patch.object(port, '_axip_icmp_error'):
            self.assertEqual(port._rx().raw_data, raw)


class _RefusingSendSocket:
    """ sendto always raises ECONNREFUSED: a stream of (forged) ICMP for our port """

    def __init__(self):
        self.sent = 0

    def sendto(self, data, addr):
        self.sent += 1
        raise ConnectionRefusedError()

    def recvmsg(self, *args):
        raise BlockingIOError()


class TestSendRefused(unittest.TestCase):
    """ SECURITY>AX25-4 MUSS-1: a refused second sendto never reinitialises the port (before: 'failed, reinit',
    init(), AX25DeviceFAIL if that failed: anyone who can forge ICMP could restart or switch off the port) """

    def test_no_reinit_frame_dropped(self):
        port = TestReceiveGoesOn._port(self, _RefusingSendSocket())
        port._mcast_server = None
        frame = AX25Frame(dict(from_call_str=CALL, to_call_str='MD1AAA'))
        frame.ctl_byte.UIcByte()
        frame.pid_byte.text()
        frame.encode_ax25frame()
        frame.axip_add = ('192.0.2.7', 10093)
        security = mock.MagicMock()
        security.allow_tx.return_value = True
        from ax25.ax25_ports import ax25Port_AXIP
        with mock.patch.object(ax25Port_AXIP, 'get_security', return_value=security), \
                mock.patch.object(ax25Port_AXIP, 'get_ip_by_hostname', side_effect=lambda h: h), \
                mock.patch.object(AXIP, 'init', side_effect=AssertionError('reinit')) as init:
            for _ in range(50):
                port._tx_device(frame)
        init.assert_not_called()
        self.assertEqual(port.device.sent, 100)                 # first try and one more, per frame
        self.assertEqual(port.axip_tx_refused, 50)
        security.count.assert_not_called()


if __name__ == '__main__':
    unittest.main()
