"""
DEV-Testwache R52, against doc/protokolle/AX25_RNR_HOEFLICHKEIT.md 3.4a (T2 paragraph, new in 0d453a3f5) with the R50
automatic T2 (foreign_protocols_ax25.md L11): the courtesy RNR goes out only after T2, so it never cuts into a burst of
the peer, and at most T2 (1200 Bd: below the cap 2.30 s) after the peer's last I frame; RNR F / RR F to a poll at once;
the RR at the end without delay; a T2 measured after the courtesy stays under the cap. Real AX25Port and AX25Conn of
D (tests/node_e2e_sim.py, helpers _sim/_setup of tests/test_ax25_t2_auto_r50.py); frames of the peer A and of third
stations go straight into D's port (as _process_rx_buf: _note_heard, _courtesy_notice, rx_handler), D's port loop runs by
hand, every frame D hands to the driver is recorded with its time.
Calls: MD1AAA the peer (A), MD2DIG PoPT's station (D), MD3OTH / MD4OTH third stations.
"""
import unittest
from unittest import mock

from node_e2e_sim import TICK
from portgroup_sim import decode
from test_ax25_t2_auto_r50 import _setup, _sim

from ax25.ax25_l2.ax25dec_enc import AX25Frame
from ax25.ax25_l3 import ax25Connection


class _Radio(unittest.TestCase):
    """ D at 1200 Bd, T2 automatic (2.22 s), courtesy on for the link A-D """

    port_typ = None

    def setUp(self):
        self.sim, self.port, self.conn = _sim(self)
        self.conn.via_calls = []
        _setup(self.conn)
        if self.port_typ:
            self.port.port_typ = self.port_typ
        self.conn.set_courtesy(True)
        self.sent = []
        patcher = mock.patch.object(self.port, 'tx', side_effect=lambda frame: self.sent.append(
            (round(self.sim.clock.now, 3), frame)))
        patcher.start()
        self.addCleanup(patcher.stop)
        self.ns = self.sim.a.vs
        self._run(3.0)                                  # what is left from the login goes out first
        self.sent.clear()

    def now(self):
        return self.sim.clock.now

    def _i(self, pf=False):
        a = self.sim.a
        frame = a._get_new_ax25frame()
        frame.ctl_byte.pf = pf
        frame.ctl_byte.nr = a.vr
        frame.ctl_byte.ns = self.ns
        frame.ctl_byte.IcByte()
        frame.pid_byte.text()
        frame.payload = b'x\r'
        frame.encode_ax25frame()
        self.ns = (self.ns + 1) % 8
        self._feed(frame)

    def _s(self, kind, pf=False, cmd=True, nr=None):
        a = self.sim.a
        frame = a._get_new_ax25frame()
        frame.ctl_byte.pf = pf
        frame.ctl_byte.cmd = cmd
        frame.ctl_byte.nr = a.vr if nr is None else nr
        getattr(frame.ctl_byte, kind + 'cByte')()
        frame.encode_ax25frame()
        self._feed(frame)

    def _foreign(self, src='MD3OTH', dst='MD4OTH'):
        frame = AX25Frame(dict(from_call_str=src, to_call_str=dst, via_calls=[]))
        frame.ctl_byte.IcByte()
        frame.pid_byte.text()
        frame.payload = b'qso text\r'
        frame.encode_ax25frame()
        self._feed(frame)

    def _feed(self, frame):
        """ as AX25Port._process_rx_buf: channel notice and foreign-traffic notice, then the RX handler """
        frame = decode(bytes(frame.data_bytes))
        self.port._note_heard(frame)
        self.port._courtesy_notice(frame)
        self.port.rx_handler(frame)

    def _run(self, seconds):
        end = self.sim.clock.now + seconds
        while self.sim.clock.now < end:
            self.port._task_Port()
            if self.sim.clock.now > self.port._TXD:
                self.port._tx_handler()
            self.sim.clock.now += TICK

    def responses(self, since=0.0):
        """ (t, flag, nr, pf) of D's S frames that are responses (not its own polls) """
        return [(t, f.ctl_byte.flag, int(f.ctl_byte.nr), bool(f.ctl_byte.pf)) for t, f in self.sent
                if t >= since and f.ctl_byte.flag in ('RR', 'RNR', 'REJ') and not f.ctl_byte.cmd]


class TestRnrAfterT2(_Radio):

    def test_precondition(self):
        self.assertAlmostEqual(self.conn._parm_T2, 2.22, places=2)
        self.assertTrue(self.conn.courtesy_active())

    def test_foreign_frame_inside_the_peers_burst(self):
        """ 3.4a: the courtesy RNR never cuts into a burst of the peer: one RNR after the last I frame + T2 """
        vr0 = self.conn.vr
        start = self.now()
        self._i()
        self._run(0.1)
        self._foreign()                                 # heard during the burst: the courtesy starts
        self.assertIn('courtesy', self.conn.busy_reasons())
        self._run(0.4)
        self._i()
        self._run(0.5)
        self._i()
        last = self.now()
        self._run(4.0)
        out = self.responses(start)
        self.assertEqual([(f, nr) for _t, f, nr, _pf in out], [('RNR', (vr0 + 3) % 8)], out)
        delay = out[0][0] - last
        self.assertGreaterEqual(delay, self.conn._parm_T2 - TICK)
        self.assertLessEqual(delay, self.conn._parm_T2 + 2 * TICK)
        self.assertLess(self.conn._parm_T2, 2.30 + 1e-9, 'T2 at 1200 Bd at most 2.30 s (L11)')

    def test_quiet_peer_rnr_at_once(self):
        """ T2 does not run (the peer's last I frame is older than T2): the RNR goes out at once """
        self._i()
        self._run(5.0)
        start = self.now()
        self._foreign()
        self._run(0.3)
        out = self.responses(start)
        self.assertEqual([f for _t, f, _nr, _pf in out], ['RNR'])
        self.assertLessEqual(out[0][0] - start, 2 * TICK)

    def test_rr_at_the_end_without_delay(self):
        self._i()
        self._run(3.0)
        self._foreign()
        held = self.now()
        self._run(12.0)
        out = self.responses(held)
        self.assertEqual([f for _t, f, _nr, _pf in out], ['RNR', 'RR'])
        self.assertAlmostEqual(out[1][0] - held, 10.0, delta=2 * TICK + 0.001)

    def test_poll_answered_at_once_while_t2_runs(self):
        """ 3.4a: RNR F to a poll at once, also when an I frame of the peer has just started T2 """
        self._i()
        self._run(3.0)
        self._foreign()
        self._run(0.5)
        self._i()                                       # the peer did not hear our RNR: T2 runs again
        self._run(0.3)
        start = self.now()
        self._s('RR', pf=True, cmd=True)                # and polls (its T1)
        self._run(0.3)
        out = self.responses(start)
        self.assertTrue(out, 'the poll must be answered before T2 runs out')
        t, flag, nr, pf = out[0]
        self.assertEqual((flag, nr, pf), ('RNR', self.conn.vr, True))
        self.assertLessEqual(t - start, 2 * TICK)

    def test_own_burst_goes_on(self):
        """ 3.4: own I frames are not kept back by the courtesy (the peer acknowledges what is out, new data goes) """
        self._i()
        self._run(3.0)
        self._foreign()
        self._s('RR', cmd=False, nr=self.conn.vs)       # the peer acknowledges everything of ours
        self._run(0.5)
        self.assertFalse(self.conn.tx_buf_unACK)
        start = self.now()
        self.conn.send_data(b'y' * 300)
        self._run(3.0)
        own_i = [f for t, f in self.sent if t >= start and f.ctl_byte.flag == 'I']
        self.assertEqual(len(own_i), 2, 'own I frames (300 bytes, PacLen 160) go out while the peer is held')
        self.assertIn('courtesy', self.conn.busy_reasons())
        self.assertTrue(self.conn.t1, 'T1 runs for them')


class TestMeasuredT2AfterCourtesy(_Radio):
    """ 3.4a: a T2 measured on the first I frames after the RR of the courtesy end stays under the cap of L11 """

    def test_late_frame_after_the_rr(self):
        self._i()
        self._run(3.0)
        self._foreign()
        held = self.now()
        self._run(10.05)
        out = self.responses(held)
        self.assertEqual(out[-1][1], 'RR')
        self._run(0.2)
        self._i()                                       # faster than the peer could answer the RR
        self._run(2.6)
        self._i()
        self._run(3.0)
        self.assertLessEqual(self.conn._parm_T2, 2.30 + 1e-9)
        answer = self.conn._parm_T2 + ax25Connection.T2_LATENCY_S + self.conn._airtime(17, txd=True)
        self.assertLess(answer, 3.0, 'our answer before a peer T1 of 3 s')


class TestNoRadioChannel(_Radio):
    """ 5.1: ports without a shared radio channel - the real port path, nothing happens """

    def test_types(self):
        for typ in ('AXIP', 'TELNET', 'INTERN'):
            with self.subTest(typ):
                self.port.port_typ = typ
                self._i()
                self._run(3.0)
                start = self.now()
                self._foreign()
                self._run(1.0)
                self.assertEqual(self.conn.busy_reasons(), ())
                self.assertNotIn('RNR', [f for _t, f, _nr, _pf in self.responses(start)])
        self.port.port_typ = 'KISSTCP'

    def test_full_duplex_and_dama(self):
        self.conn._port_cfg['parm_kiss_F_Duplex'] = 1
        self._i()
        self._run(3.0)
        self._foreign()
        self.assertEqual(self.conn.busy_reasons(), ())
        self.conn._port_cfg['parm_kiss_F_Duplex'] = 0
        self.port._dama = object()
        try:
            self._foreign()
            self.assertEqual(self.conn.busy_reasons(), ())
        finally:
            self.port._dama = None


class TestFramesThatDoNotCount(_Radio):
    """ 3.2 on the real port: the peer, our own calls, UI by default """

    def test_not_counting(self):
        self._i()
        self._run(3.0)
        for src, dst in (('MD1AAA', 'MD4OTH'), ('MD3OTH', 'MD1AAA'), ('MD2DIG', 'MD4OTH'), ('MD3OTH', 'MD2DIG')):
            with self.subTest(src=src, dst=dst):
                self._foreign(src, dst)
                self.assertEqual(self.conn.busy_reasons(), ())

    def test_ui_only_with_the_setting(self):
        self._i()
        self._run(3.0)
        beacon = AX25Frame(dict(from_call_str='MD3OTH', to_call_str='BEACON', via_calls=[]))
        beacon.ctl_byte.UIcByte()
        beacon.pid_byte.text()
        beacon.payload = b'beacon\r'
        beacon.encode_ax25frame()
        self._feed(beacon)
        self.assertEqual(self.conn.busy_reasons(), ())
        self.conn.set_courtesy(True, rnr_courtesy_ui=True)
        self._feed(beacon)
        self.assertEqual(self.conn.busy_reasons(), ('courtesy',))


if __name__ == '__main__':
    unittest.main()
