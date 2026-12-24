"""
TESTBBS N1 (KISS-TCP port, T2 auto from 1200 Bd, TNN with a short T1): PoPT acknowledged I frames only after
~3.5 s, TNN repeated every frame 2-3 times with P and got REJ. Causes:
- every received I frame starts T2 again, also a repeat with P, and while T2 runs the port sends nothing of
  the link, also not the F answer to the poll: it went out only once the peer was quiet;
- in REJ state (S6) an I frame with P that is not the rejected one got no answer at all.
Now an F answer goes out without T2, S6 answers a poll with RR F. A repeat without P still starts T2: on a
shared channel more of the burst may follow (tests/test_ax25_portgroup_sim).
- the port waited parm_TXD (0.4 s) after every reception, also after TNN's repeats every 0.4 s: a poll or a
  repeated SABM for one of our links (it waits for us) no longer restarts that wait;
- three SABM (TNN repeats, our UA still waiting) gave 3 UA and the greeting I00 3x: SABM on an established
  link is a link reset now (one UA, counters 0, unacknowledged data again from N(S) 0).
"""
import unittest
from types import SimpleNamespace
from unittest import mock

from ax25.ax25_l2.ax25dec_enc import AX25Frame
from ax25.ax25_ports.ax25Port import AX25Port
from test_ax25_l2_two_station_sim import Sim, SimConn
from ax25.ax25_l3 import ax25Connection  # noqa: E402


# R53 fix (AX25_PEER_RESET.md 2a): these tests reset the link by SABM right after the connect, with the
# clock standing; a real peer reset comes later than PEER_SABM_REPEAT_S. The repeat rule is off here
# (tested in test_ax25_peer_reset_r53).
_SABM_REPEAT_OFF = mock.patch.object(ax25Connection, 'PEER_SABM_REPEAT_S', 0.0)


def setUpModule():
    _SABM_REPEAT_OFF.start()


def tearDownModule():
    _SABM_REPEAT_OFF.stop()


def _i(sim, ns, pf=False, payload=b'x'):
    """ I frame A -> B as B receives it """
    frame = sim.a._get_new_ax25frame()
    frame.ctl_byte.pf = pf
    frame.ctl_byte.nr = 0
    frame.ctl_byte.ns = ns
    frame.ctl_byte.IcByte()
    frame.pid_byte.text()
    frame.payload = payload
    frame.encode_ax25frame()
    rx = AX25Frame()
    rx.decode_ax25frame(bytes(frame.data_bytes))
    return rx


def _ctl(conn):
    return [(f.ctl_byte.flag, f.ctl_byte.pf, f.ctl_byte.cmd) for f in conn.tx_buf_ctl]


class TestT2(unittest.TestCase):
    def _up(self, sim):
        self.assertTrue(sim.run_until(lambda: sim.b is not None and sim.a.l3_state_id == 5
                                      and sim.b.l3_state_id == 5))
        return sim.b

    def test_new_frame_starts_t2(self):
        with Sim() as sim:
            b = self._up(sim)
            b.handle_rx(_i(sim, 0))
            self.assertGreater(b.t2, sim.clock.now)            # wait for more of the burst (unchanged)
            self.assertEqual(_ctl(b), [('RR', False, False)])

    def test_repeat_with_poll_answered_at_once(self):
        with Sim() as sim:
            b = self._up(sim)
            b.handle_rx(_i(sim, 0))
            self.assertGreater(b.t2, sim.clock.now)
            sim.clock.now += 0.5
            b.handle_rx(_i(sim, 0, pf=True))                   # TNN repeats with P: it waits for us
            self.assertEqual(b.t2, 0)
            self.assertEqual(_ctl(b), [('REJ', True, False)])  # N(R) = V(R): the peer goes on from there

    def test_poll_answered_without_t2(self):
        with Sim() as sim:
            b = self._up(sim)
            b.handle_rx(_i(sim, 0, pf=True))
            self.assertEqual(b.t2, 0)
            self.assertEqual(_ctl(b), [('RR', True, False)])

    def test_rej_state_answers_a_poll(self):
        with Sim() as sim:
            b = self._up(sim)
            b.handle_rx(_i(sim, 1))                            # frame 0 lost: REJ, S6
            self.assertEqual(b.l3_state_id, 6)
            self.assertEqual(_ctl(b), [('REJ', False, False)])
            b.tx_buf_ctl, b.REJ_is_set = [], False             # the REJ went out
            b.handle_rx(_i(sim, 1, pf=True))                   # the peer polls with its next frame again
            self.assertEqual(_ctl(b), [('RR', True, False)])
            self.assertEqual(b.t2, 0)
            self.assertEqual(b.vr, 0)

    def test_end_to_end_ack_within_t2(self):
        """ A sends a burst, B's acknowledgement comes T2 after the last new frame at the latest """
        with Sim() as sim:
            b = self._up(sim)
            n0 = len(sim.chan.log)
            sim.a.tx_raw += bytes(300)
            self.assertTrue(sim.run_until(lambda: len(b.rx_data) >= 300, max_ticks=sim.tick + 2000))
            rej = [m for _t, s, m, _d in sim.chan.log[n0:] if s == 'B' and m.startswith('REJ')]
            self.assertEqual(rej, [])



def _sabm(sim):
    frame = sim.a._get_new_ax25frame()
    frame.ctl_byte.pf = True
    frame.ctl_byte.SABMcByte()
    frame.encode_ax25frame()
    rx = AX25Frame()
    rx.decode_ax25frame(bytes(frame.data_bytes))
    return rx


class TestRepeatedSabm(unittest.TestCase):
    def _queued(self, b):
        return ([f.ctl_byte.flag for f in b.tx_buf_ctl],
                [(f.ctl_byte.ns, bytes(f.payload)) for f in b.tx_buf_2send])

    def test_three_sabm_one_ua_one_greeting(self):
        with Sim() as sim:
            b = sim.b = SimConn('MD2BBB', 'MD1AAA', incoming=True)
            b.set_T1()
            b.set_T3()
            b.handle_rx(_sabm(sim))
            b.tx_raw += b'greeting\r'                         # the C text of the CLI
            b.exec_cron()
            for _ in range(2):                                  # TNN repeats, nothing went out yet
                sim.clock.now += 0.4
                b.handle_rx(_sabm(sim))
                b.exec_cron()
            self.assertEqual(self._queued(b), (['UA'], [(0, b'greeting\r')]))
            self.assertEqual((b.vs, list(b.tx_buf_unACK)), (1, [0]))

    def test_reset_after_data_keeps_the_data(self):
        with Sim() as sim:
            self.assertTrue(sim.run_until(lambda: sim.b is not None and sim.a.l3_state_id == 5
                                          and sim.b.l3_state_id == 5))
            b = sim.b
            b.vr = 3                                            # we had received 3 frames
            b.tx_raw += b'one'
            b.exec_cron()
            b.tx_buf_2send = []                                 # I00 went out, not acknowledged
            b.handle_rx(_sabm(sim))
            self.assertEqual((b.vs, b.vr, b.tx_buf_unACK), (0, 0, {}))
            b.exec_cron()
            self.assertEqual(self._queued(b), (['UA'], [(0, b'one')]))

    def test_whole_link_after_a_lost_ua(self):
        """ A's first SABM is answered, the UA is lost: A repeats, B resets, the data arrives once """
        lost = []

        def drop(src, conf, n):
            if src == 'B' and conf['ctl_flag'] == 'UA' and not lost:
                lost.append(1)
                return True
            return False
        with Sim(drop=drop) as sim:
            self.assertTrue(sim.run_until(lambda: sim.b is not None and sim.a.l3_state_id == 5))
            sim.a.tx_raw += bytes(range(200))
            sim.b.tx_raw += bytes(range(100))
            self.assertTrue(sim.run_until(lambda: len(sim.b.rx_data) >= 200 and len(sim.a.rx_data) >= 100))
            self.assertEqual((bytes(sim.b.rx_data), bytes(sim.a.rx_data)), (bytes(range(200)), bytes(range(100))))


def _port():
    port = object.__new__(AX25Port)
    port.port_id = 1
    port.tnc_channel = 0
    port.portname = 'P1'
    port._port_cfg = {'parm_TXD': 400}
    port._TXD = 0.0
    port._digi_TXD = 0.0
    port._parm_digi_TXD = 1600
    port.port_group = None
    port.connections = {}
    port._rx_dualPort_handler = lambda ax25_frame, frame_conf=None: True
    port._rx_echo = mock.Mock()
    return port


def _raw(flag, pf, cmd, via=()):
    frame = AX25Frame(dict(from_call_str='MD1AAA', to_call_str='MD2BBB', via_calls=list(via)))
    frame.ctl_byte.pf, frame.ctl_byte.cmd = pf, cmd
    if flag == 'I':
        frame.ctl_byte.ns = frame.ctl_byte.nr = 0
        frame.pid_byte.text()
        frame.payload = b'x'
    getattr(frame.ctl_byte, f'{flag}cByte')()
    frame.encode_ax25frame()
    return bytes(frame.data_bytes)


class TestRxWait(unittest.TestCase):
    def _rx(self, port, raw):
        port._TXD = 0.0
        port._process_rx_buf(SimpleNamespace(tnc_channel=0, raw_data=raw, axip_add=('', 0), kiss_frame=b''))
        return port._TXD > 0

    def _with_link(self, state=5):
        port = _port()
        uid = AX25Frame()
        uid.decode_ax25frame(_raw('RR', True, True))
        port.connections[str(uid.addr_uid)] = SimpleNamespace(l3_state_id=state)
        return port

    def test_poll_or_sabm_for_our_link_does_not_restart_the_wait(self):
        port = self._with_link()
        self.assertFalse(self._rx(port, _raw('RR', True, True)))
        self.assertFalse(self._rx(port, _raw('I', True, True)))
        self.assertFalse(self._rx(port, _raw('SABM', True, True)))

    def test_other_frames_still_wait(self):
        port = self._with_link()
        self.assertTrue(self._rx(port, _raw('I', False, True)))         # part of a burst
        self.assertTrue(self._rx(port, _raw('RR', True, False)))        # a final, no poll
        self.assertTrue(self._rx(_port(), _raw('RR', True, True)))      # no link of ours
        self.assertTrue(self._rx(self._with_link(state=1), _raw('SABM', True, True)))   # a new link
        self.assertTrue(self._rx(port, b'\x00garbage'))                 # not decodable

    def test_sabm_for_a_new_link_to_us_does_not_wait(self):
        # R28 (TESTBBS>AX25-4): before, the UA waited parm_TXD (0.4 s) = TNN's T1, every connect came twice
        with mock.patch('ax25.ax25_ports.ax25Port.POPT_CFG.get_stationCalls_fm_port', return_value=['MD2BBB']):
            self.assertFalse(self._rx(_port(), _raw('SABM', True, True)))
            self.assertFalse(self._rx(_port(), _raw('SABME', True, True)))

    def test_new_frames_not_for_us_still_wait(self):
        with mock.patch('ax25.ax25_ports.ax25Port.POPT_CFG.get_stationCalls_fm_port', return_value=['MD9XXX']):
            self.assertTrue(self._rx(_port(), _raw('SABM', True, True)))             # someone else's link
        with mock.patch('ax25.ax25_ports.ax25Port.POPT_CFG.get_stationCalls_fm_port', return_value=['MD2BBB']):
            self.assertTrue(self._rx(_port(), _raw('SABM', True, True, via=('MD3DIG',))))   # digi still to come
            self.assertTrue(self._rx(_port(), _raw('I', True, True)))                # poll, but no link


if __name__ == '__main__':
    unittest.main()
