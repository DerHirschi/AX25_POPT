"""
R46 KOORDINATION>AX25-71 (DEV-AX25): the optional AXIP block works in the send path.

parm_axip_watch_block (off by default): finding C (peer reachable only after its own transmission) for
parm_axip_block_after min -> for parm_axip_block_for min at most frames to that address go out only within
parm_axip_block_answer_s after a frame from it; unsolicited ones are dropped and counted. ICMP alone never blocks,
incoming frames are never blocked. Clock of its own; addresses RFC 5737, calls invented (MD<n>xxx).
"""
import logging
import unittest
from unittest import mock

from ax25.ax25_l2.ax25dec_enc import AX25Frame
from ax25.ax25_ports import axip_watch as aw
from ax25.ax25_ports import ax25Port_AXIP
from ax25.ax25_ports.ax25Port import AX25Port
from ax25.ax25_ports.ax25Port_AXIP import AXIP
from ax25.ax25_ports.port_limits import PORT_LIMITS
from cfg.default_config import getNew_port_cfg
from cfg.logger_config import logger as popt_logger
from log_assert import assert_no_logs
from test_ax25_axip_watch_p44 import CALL, PEER, Clock, _Base

OTHER = ('198.51.100.9', 10094)
BLOCK_KEYS = ('parm_axip_watch_block', 'parm_axip_block_after', 'parm_axip_block_for', 'parm_axip_block_answer_s')


class _BlockBase(_Base):
    def setUp(self):
        super().setUp()
        self.cfg = {}
        self.w = aw.AxipWatch(2, self.logger, clock=self.clock, block=lambda: self.block, params=lambda: self.cfg)

    def closed(self, linked=True):
        """ C: three of our calls unanswered while the station keeps sending on its own (on a running link) """
        self.w.rx(CALL, PEER)
        for _ in range(aw.FAILS_NEEDED):
            self.attempt(station_sends_after=True, linked=linked)
        self.assertIn('C', self.findings())

    def hold(self, seconds, step=300):
        """ time goes by, the station sends on its own now and then (C stays); ends right after such a frame """
        left = seconds
        while left > 0:
            self.at(min(step, left))
            left -= step
            self.w.rx(CALL, PEER)

    def blocked(self):
        self.closed()
        self.hold(self.w.block_after_s + 60)
        self.assertTrue(self.w.unreachable(ip=PEER[0]))


class TestTxAllowed(_BlockBase):
    def test_off_by_default_sends_everything(self):
        self.block = False
        self.closed()
        self.hold(aw.BLOCK_AFTER_S * 2)
        self.at(aw.BLOCK_ANSWER_S + 10)
        self.assertTrue(self.w.tx_allowed(PEER))
        self.assertEqual(self.w.tx_blocked, 0)

    def test_not_before_the_time(self):
        self.block = True
        self.closed()
        self.hold(aw.BLOCK_AFTER_S - 400)
        self.at(aw.BLOCK_ANSWER_S + 10)
        self.assertTrue(self.w.tx_allowed(PEER))

    def test_unsolicited_dropped_answer_goes_out(self):
        self.block = True
        self.blocked()
        self.at(5)
        self.assertTrue(self.w.tx_allowed(PEER))            # answer to its frame 5 s ago
        self.at(aw.BLOCK_ANSWER_S)
        self.assertFalse(self.w.tx_allowed(PEER))           # beacon/connect into the void
        self.assertFalse(self.w.tx_allowed(PEER))
        self.assertEqual(self.w.tx_blocked, 2)
        self.assertEqual(self.w.snapshot()[0]['tx_dropped'], 2)
        self.w.rx(CALL, PEER)
        self.assertTrue(self.w.tx_allowed(PEER))
        self.assertTrue(self.w.tx_allowed(OTHER))           # other peers untouched
        self.assertTrue(self.w.tx_allowed(('', 0)))

    def test_one_warning_per_block_info_with_count_when_lifted(self):
        self.block = True
        self.blocked()
        blocks = [line for line in self.warnings() if 'parm_axip_watch_block' in line]
        self.assertEqual(len(blocks), 1)
        self.assertIn('dropped', blocks[0])
        self.assertNotIn(PEER[0], blocks[0])                # address masked (fmt_addr)
        self.at(aw.BLOCK_ANSWER_S + 1)
        for _ in range(7):
            self.assertFalse(self.w.tx_allowed(PEER))
        self.at(aw.BLOCK_FOR_S)
        self.assertTrue(self.w.tx_allowed(PEER))
        lifted = [line for line in self.log.lines(logging.INFO) if 'block lifted' in line]
        self.assertEqual(len(lifted), 1)
        self.assertIn('7 frames dropped', lifted[0])
        self.assertNotIn(PEER[0], lifted[0])
        self.assertEqual(len([line for line in self.warnings() if 'parm_axip_watch_block' in line]), 1)

    def test_answered_call_ends_the_block(self):
        self.block = True
        self.blocked()
        self.attempt(answered=True)
        self.at(aw.BLOCK_ANSWER_S + 10)
        self.assertTrue(self.w.tx_allowed(PEER))
        self.assertTrue(any('block lifted' in line for line in self.log.lines(logging.INFO)))

    def test_new_block_after_a_lift_needs_new_failed_calls(self):
        self.block = True
        self.blocked()
        self.hold(aw.BLOCK_FOR_S + 60)                      # lifted; no calls of ours in between
        self.hold(aw.BLOCK_AFTER_S * 2)
        self.at(aw.BLOCK_ANSWER_S + 10)
        self.assertTrue(self.w.tx_allowed(PEER))            # time alone is not enough
        for _ in range(aw.FAILS_NEEDED):
            self.attempt(station_sends_after=True, linked=True)
        self.hold(aw.BLOCK_AFTER_S)
        self.at(aw.BLOCK_ANSWER_S + 10)
        self.assertFalse(self.w.tx_allowed(PEER))
        self.assertEqual(len([line for line in self.warnings() if 'parm_axip_watch_block' in line]), 2)

    def test_icmp_alone_never_blocks_the_send_path(self):
        """ SECURITY>AX25-3 SOLL-1: ICMP can be forged """
        self.block = True
        self.w.rx(CALL, PEER)
        for _ in range(int(aw.BLOCK_AFTER_S * 3 / 300)):
            self.w.tx(PEER)
            for _ in range(aw.UNREACH_COUNT):
                self.w.unreachable_icmp(PEER)
            self.at(300)
        self.assertEqual(self.findings(), ['A'])
        self.assertTrue(self.w.tx_allowed(PEER))

    def test_switch_off_during_a_block_sends_at_once(self):
        self.block = True
        self.blocked()
        self.at(aw.BLOCK_ANSWER_S + 10)
        self.assertFalse(self.w.tx_allowed(PEER))
        self.block = False
        self.assertTrue(self.w.tx_allowed(PEER))


class TestParams(_BlockBase):
    def test_times_from_the_port_cfg(self):
        self.block = True
        self.cfg = dict(parm_axip_block_after=10, parm_axip_block_for=20, parm_axip_block_answer_s=90)
        self.closed()
        self.hold(8 * 60, step=60)
        self.at(60)
        self.assertTrue(self.w.tx_allowed(PEER))            # 9 min of C < 10 min
        self.hold(2 * 60, step=60)
        self.at(60)
        self.assertTrue(self.w.tx_allowed(PEER))            # 60 s < answer window 90 s
        self.at(31)
        self.assertFalse(self.w.tx_allowed(PEER))
        self.hold(20 * 60, step=60)
        self.at(100)
        self.assertTrue(self.w.tx_allowed(PEER))            # lifted after 20 min
        self.assertIn('after 20 min', [line for line in self.log.lines(logging.INFO) if 'lifted' in line][0])

    def test_broken_or_out_of_range_values(self):
        for bad, after in (('kaputt', aw.BLOCK_AFTER_S), (None, aw.BLOCK_AFTER_S), (True, aw.BLOCK_AFTER_S),
                           (0, PORT_LIMITS['parm_axip_block_after'][0] * 60.0),
                           (10 ** 9, PORT_LIMITS['parm_axip_block_after'][1] * 60.0)):
            self.cfg = dict(parm_axip_block_after=bad)
            self.assertEqual(self.w.block_after_s, after, bad)
        self.cfg = None
        self.assertEqual((self.w.block_after_s, self.w.block_for_s, self.w.block_answer_s),
                         (aw.BLOCK_AFTER_S, aw.BLOCK_FOR_S, aw.BLOCK_ANSWER_S))

    def test_factory_values(self):
        cfg = getNew_port_cfg()
        self.assertEqual([cfg[k] for k in BLOCK_KEYS], [False, 30, 60, 30])
        self.assertEqual((aw.BLOCK_AFTER_S, aw.BLOCK_FOR_S, aw.BLOCK_ANSWER_S), (1800.0, 3600.0, 30.0))

    def test_schema_offers_the_keys(self):
        from cfg.schema import ax25 as schema_ax25
        text = open(schema_ax25.__file__, encoding='utf-8').read()
        for key in BLOCK_KEYS:
            self.assertIn(f"'{key}'", text)
        for key in BLOCK_KEYS[1:]:
            low, high = PORT_LIMITS[key]
            self.assertLessEqual(low, getNew_port_cfg()[key])
            self.assertLessEqual(getNew_port_cfg()[key], high)


class _Sock:
    def __init__(self):
        self.sent = []

    def sendto(self, data, addr):
        self.sent.append(addr)
        return len(data)

    def recvmsg(self, *args):
        raise BlockingIOError()


class TestSendPath(unittest.TestCase):
    """ the real AXIP.__init__ wiring and _tx_device: a blocked peer gets no datagram """

    def _port(self, **cfg_over):
        cfg = dict(getNew_port_cfg())
        cfg.update(cfg_over)

        def fake_base_init(port, port_id, _handler):
            port.port_id = port_id
            port._port_cfg = cfg

        with mock.patch.object(AX25Port, '__init__', fake_base_init), mock.patch.object(AXIP, 'init'):
            port = AXIP(5, None)
        self.clock = Clock()
        port._axip_watch._clock = self.clock
        port._axip_watch._warn._clock = self.clock
        port.device = _Sock()
        port._mcast_server = None
        return port

    @staticmethod
    def _frame(sabm=False):
        frame = AX25Frame(dict(from_call_str='MD1AAA', to_call_str=CALL))
        if sabm:
            frame.ctl_byte.SABMcByte()
        else:
            frame.ctl_byte.UIcByte()
            frame.pid_byte.text()
            frame.payload = b'beacon'
        frame.encode_ax25frame()
        frame.axip_add = PEER
        return frame

    def _send(self, port, n=1, sabm=False):
        security = mock.MagicMock()
        security.allow_tx.return_value = True
        with mock.patch.object(ax25Port_AXIP, 'get_security', return_value=security), \
                mock.patch.object(ax25Port_AXIP, 'get_ip_by_hostname', side_effect=lambda h: h):
            for _ in range(n):
                port._tx_device(self._frame(sabm))

    def _make_c_and_wait(self, port):
        w = port._axip_watch

        def at(s):
            self.clock.now += s
            w.cron()
        w.rx(CALL, PEER)
        for _ in range(aw.FAILS_NEEDED):
            at(aw.ATTEMPT_GAP_S + 1)
            self._send(port, sabm=True)                     # our call, unanswered
            at(aw.ATTEMPT_ANSWER_S + 1)
            at(10)
            w.rx(CALL, PEER, linked=True)                   # it sends on its own, on a running link
        for _ in range(int(w.block_after_s / 300) + 1):
            at(300)
            w.rx(CALL, PEER)
        at(aw.BLOCK_ANSWER_S + 5)
        return at

    def test_block_on_drops_unsolicited(self):
        port = self._port(parm_axip_watch_block=True)
        at = self._make_c_and_wait(port)
        before = len(port.device.sent)
        with assert_no_logs(self, popt_logger, logging.ERROR):
            self._send(port, 3)
        self.assertEqual(len(port.device.sent), before)
        self.assertEqual(port._axip_watch.tx_blocked, 3)
        port._axip_watch.rx(CALL, PEER)                     # it calls us: our answer goes out
        at(2)
        self._send(port)
        self.assertEqual(len(port.device.sent), before + 1)

    def test_ui_beacons_through_the_port_start_no_attempt(self):
        """ MUSS-1 in the real send path: our UI beacons never start an attempt """
        port = self._port(parm_axip_watch_block=True)
        w = port._axip_watch
        w.rx(CALL, PEER)
        for _ in range(10):
            self.clock.now += aw.ATTEMPT_GAP_S + 1
            self._send(port)
            self.clock.now += aw.ATTEMPT_ANSWER_S + 11
            w.cron()
            w.rx(CALL, PEER, linked=True)
        self.assertIsNone(w._peers[PEER[0]].attempt_last)
        self.assertEqual(w.snapshot(), [])
        self.clock.now += aw.ATTEMPT_GAP_S + 1
        self._send(port, sabm=True)                         # a connect attempt does start one
        self.assertIsNotNone(w._peers[PEER[0]].attempt_last)

    def test_block_off_by_default_sends(self):
        port = self._port()
        self._make_c_and_wait(port)
        before = len(port.device.sent)
        self._send(port, 3)
        self.assertEqual(len(port.device.sent), before + 3)
        self.assertEqual(port._axip_watch.tx_blocked, 0)

    def test_switch_and_times_read_live_from_the_port_cfg(self):
        port = self._port(parm_axip_block_after=5)
        self.assertEqual(port._axip_watch.block_after_s, 300.0)
        port._port_cfg['parm_axip_block_after'] = 15
        self.assertEqual(port._axip_watch.block_after_s, 900.0)
        self.assertFalse(port._axip_watch._block())
        port._port_cfg['parm_axip_watch_block'] = True
        self.assertTrue(port._axip_watch._block())

    def test_watch_off_never_blocks(self):
        port = self._port(parm_axip_watch_block=True, parm_axip_watch=False)
        self._make_c_and_wait(port)
        before = len(port.device.sent)
        self._send(port, 2)
        self.assertEqual(len(port.device.sent), before + 2)


class TestMuss1OnlyFramesThatWantAnAnswer(_BlockBase):
    """ SECURITY>AX25-41 MUSS-1: a UI frame is never answered - two healthy nodes that only exchange NODES and
    beacons must never make C, let alone a block """

    def test_three_hours_of_nodes_and_beacons_only(self):
        self.block = True
        self.w.rx(CALL, PEER)
        for _ in range(int(3 * 3600 / 300)):
            self.at(300)
            self.w.tx(PEER, wants_answer=False)             # our NODES / beacon
            self.at(60)
            self.w.rx(CALL, PEER, linked=False)             # its NODES / beacon
        self.assertEqual(self.findings(), [])
        self.assertTrue(self.w.tx_allowed(PEER))
        self.assertFalse(self.w.unreachable(ip=PEER[0]))

    def test_frames_that_want_an_answer(self):
        def frame(flag, pf=False, cmd=True):
            return type('F', (), dict(ctl_byte=type('C', (), dict(flag=flag, pf=pf, cmd=cmd))()))()
        wants = AXIP._axip_wants_answer
        self.assertTrue(wants(frame('SABM')))
        self.assertTrue(wants(frame('SABME')))
        for flag in ('I', 'RR', 'RNR', 'REJ', 'XID', 'TEST'):
            self.assertTrue(wants(frame(flag, pf=True)), flag)
            self.assertFalse(wants(frame(flag, pf=False)), flag)
            self.assertFalse(wants(frame(flag, pf=True, cmd=False)), flag)     # a response
        for flag in ('UI', 'UA', 'DM', 'DISC', 'FRMR'):
            self.assertFalse(wants(frame(flag, pf=True)), flag)
        self.assertFalse(wants(object()))


class TestMuss2Forgery(_BlockBase):
    """ MUSS-2: a third party forges UDP frames with the sender address of the peer after each of our attempts """

    def test_forged_frames_without_a_link_never_block(self):
        self.block = True
        self.w.rx(CALL, PEER)
        for _ in range(12):
            self.attempt(station_sends_after=True, linked=False)
        self.hold(aw.BLOCK_AFTER_S * 3)
        self.at(aw.BLOCK_ANSWER_S + 10)
        self.assertTrue(self.w.tx_allowed(PEER))
        self.assertFalse(self.w.unreachable(ip=PEER[0]))
        self.assertFalse(any('parm_axip_watch_block' in line for line in self.warnings()))

    def test_the_same_frames_on_a_running_link_count(self):
        """ shows that the link check is the protection """
        self.block = True
        self.closed(linked=True)
        self.hold(aw.BLOCK_AFTER_S + 60)
        self.at(aw.BLOCK_ANSWER_S + 10)
        self.assertFalse(self.w.tx_allowed(PEER))

    def test_frames_from_another_udp_port_are_no_finding(self):
        """ MUSS-2b: only frames from the port the attempt went to """
        self.block = True
        self.w.rx(CALL, PEER)
        for n in range(6):
            self.at(aw.ATTEMPT_GAP_S + 1)
            self.w.tx(PEER)
            self.at(aw.ATTEMPT_ANSWER_S + 11)
            self.w.rx(CALL, (PEER[0], 40000 + n), linked=True)
        self.assertNotIn('C', self.findings())
        self.hold(aw.BLOCK_AFTER_S + 60)
        self.at(aw.BLOCK_ANSWER_S + 10)
        self.assertTrue(self.w.tx_allowed(PEER))


class _Conn:
    def __init__(self, state=5, vs=3, unack=(1, 2)):
        self.l3_state_id = state
        self.vs = vs
        self.tx_buf_unACK = {n: None for n in unack}


class TestLinkedFrame(unittest.TestCase):
    """ AXIP._axip_linked: the real frame check before L2 """

    def _rx_frame(self, kind, nr=0):
        frame = AX25Frame(dict(from_call_str=CALL, to_call_str='MD1AAA'))
        if kind == 'I':
            frame.ctl_byte.IcByte()
            frame.ctl_byte.nr = nr
            frame.pid_byte.text()
            frame.payload = b'x'
        elif kind == 'RR':
            frame.ctl_byte.RRcByte()
            frame.ctl_byte.nr = nr
        elif kind == 'SABM':
            frame.ctl_byte.SABMcByte()
        else:
            frame.ctl_byte.UIcByte()
            frame.pid_byte.text()
            frame.payload = b'x'
        frame.encode_ax25frame()
        return frame

    def _port(self, conn):
        port = AXIP.__new__(AXIP)
        port.connections = {}
        if conn is not None:
            port.connections[str(self._rx_frame('UI').addr_uid)] = conn
        return port

    def test_cases(self):
        conn = _Conn()
        port = self._port(conn)
        for kind, nr, want in (('I', 3, True), ('I', 1, True), ('RR', 2, True), ('RR', 3, True),
                               ('I', 5, False), ('RR', 7, False), ('SABM', 0, False), ('UI', 0, False)):
            self.assertIs(port._axip_linked(self._rx_frame(kind, nr)), want, (kind, nr))
        self.assertFalse(self._port(None)._axip_linked(self._rx_frame('I', 3)))           # no link
        self.assertFalse(self._port(_Conn(state=2))._axip_linked(self._rx_frame('I', 3)))  # being set up
        self.assertFalse(self._port(_Conn())._axip_linked(object()))                      # never raises


class TestRxWiring(TestLinkedFrame):
    """ _axip_rx_seen hands the link check to axip_watch """

    def test_rx_seen_passes_linked(self):
        port = self._port(_Conn())
        port.port_id = 5
        port._port_cfg = dict(getNew_port_cfg())
        port._axip_watch = mock.MagicMock()
        for kind, nr, want in (('I', 3, True), ('UI', 0, False), ('I', 6, False)):
            frame = self._rx_frame(kind, nr)
            frame.axip_add = PEER
            port._axip_rx_seen(frame)
            self.assertEqual(port._axip_watch.rx.call_args, mock.call(CALL, PEER, linked=want), kind)


class TestSecurityEvent(_BlockBase):
    """ SOLL-1: security event 'axip_block' at start and end of a block """

    def test_start_and_end(self):
        events = []
        self.w = aw.AxipWatch(2, self.logger, clock=self.clock, block=lambda: self.block, params=lambda: self.cfg,
                              on_block=lambda ip, calls, what, dropped: events.append((ip, calls, what, dropped)))
        self.block = True
        self.blocked()
        self.at(aw.BLOCK_ANSWER_S + 1)
        self.w.tx_allowed(PEER)
        self.at(aw.BLOCK_FOR_S)
        self.assertEqual(events, [(PEER[0], [CALL], 'start', 0), (PEER[0], [CALL], 'end', 1)])

    def test_broken_hook_never_breaks_the_watch(self):
        def broken(*args):
            raise RuntimeError('x')
        self.w = aw.AxipWatch(2, self.logger, clock=self.clock, block=lambda: self.block, on_block=broken)
        self.block = True
        self.blocked()
        self.at(aw.BLOCK_ANSWER_S + 1)
        self.assertFalse(self.w.tx_allowed(PEER))
        lines = [line for line in self.warnings() if 'event' in line]
        self.assertEqual(len(lines), 1)                     # SECURITY>AX25-43 SOLL-1: visible, not silent
        self.assertIn('RuntimeError', lines[0])
        self.assertNotIn(PEER[0], lines[0])

    def test_port_reports_to_the_security_system(self):
        port = AXIP.__new__(AXIP)
        port.port_id = 5
        security = mock.MagicMock()
        with mock.patch.object(ax25Port_AXIP, 'get_security', return_value=security):
            port._axip_block_event(PEER[0], [CALL], 'start', 0)
        security.report.assert_called_once_with('axip', PEER[0], 'axip_block', 5, call=CALL, what='start',
                                                dropped=0)


if __name__ == '__main__':
    unittest.main()
