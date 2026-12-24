"""
Live report 21.12. (Koordination, anonymised): PoPT (EAX.25) connects to a TNN 1.79 node with SABME, sent XID
after the UA (since AX25-50 22.12. only before the SABME); TNN answers FRMR (l2rx.c: a U frame with an I field other than FRMR -> sdfrmr(0x03), W+X) and stays
in its frame reject state (l2stma.c L2SFRREJ): every further frame gets FRMR until the link is reset with SABM(E)
(stbl08: UA, 'LINK RESET from', the session stays). PoPT took the FRMR as 'XID refused, values unchanged' and went
on: its I frame was never acknowledged, the next FRMR made PoPT send DISC.

Now (AX.25 2.0 2.4.4.3, 2.2 SDL 'FRMR received': establish data link): FRMR on an established link -> SABM(E),
the unacknowledged frames go out again after the UA, no new session (no accept, no C text, no XID). The monitor
reads a modulo-128 FRMR (5 octets) and names the rejected frame and W/X/Y/Z.

Two real AX25Conn (tests/test_ax25_l2_two_station_sim.py); B gets a TNN-like frame reject state around its real
handle_rx.
"""
import logging
import unittest
from unittest import mock

import cli  # noqa: F401  (import order: circular imports in PoPT)
from ax25.ax25_l2.ax25dec_enc import AX25Frame, decode_FRMR, describe_frmr, encode_frmr_info, frmr_info_of
from ax25.ax25_l3 import ax25Connection
from ax25.ax25_l3.eax_config import eax_peers_clear, xid_refused
from tests.test_ax25_l2_two_station_sim import Sim, _data
from tests.log_assert import assert_no_logs


# R53 fix (AX25_PEER_RESET.md 2a): these tests reset the link by SABM right after the connect, with the
# clock standing; a real peer reset comes later than PEER_SABM_REPEAT_S. The repeat rule is off here
# (tested in test_ax25_peer_reset_r53).
_SABM_REPEAT_OFF = mock.patch.object(ax25Connection, 'PEER_SABM_REPEAT_S', 0.0)


def setUpModule():
    _SABM_REPEAT_OFF.start()


def tearDownModule():
    _SABM_REPEAT_OFF.stop()


class _TnnFrameReject:
    """ B like TNN: XID (or the n-th I frame, frmr_on_i) -> FRMR with 5 octets (modulo 128), then FRMR to every
    I/S frame until SABM(E); counts what it rejected """

    def __init__(self, sim, frmr_on_i=None):
        self.sim, self.b = sim, sim.b
        self.real = sim.b.handle_rx
        self.frrej = False
        self.frmr_sent = 0
        self.i_seen = 0
        self.frmr_on_i = frmr_on_i
        sim.b.handle_rx = self.rx

    def _frmr(self, rejected_ctl, zyxw):
        frame = self.b._get_new_ax25frame()
        frame.ctl_byte.cmd, frame.ctl_byte.pf = False, False
        frame.ctl_byte.FRMRcByte()
        frame.payload = encode_frmr_info(rejected_ctl, self.b.vs, self.b.vr, cr=False,
                                         w=bool(zyxw & 1), x=bool(zyxw & 2), y=bool(zyxw & 4), z=bool(zyxw & 8),
                                         modulo=128)
        self.b.tx_buf_ctl.append(frame)
        self.frmr_sent += 1

    def rx(self, frame):
        flag = frame.ctl_byte.flag
        if self.frrej:
            if flag in ('SABM', 'SABME', 'DISC'):
                self.frrej = False
                return self.real(frame)
            if flag in ('I', 'RR', 'RNR', 'REJ', 'SREJ', 'XID'):
                self._frmr(bytes(frame.data_bytes)[14:16], 0x03)
            return None
        if flag == 'XID':
            self._frmr(b'\xaf', 0x03)           # W + X: U frame with an I field
            self.frrej = True
            return None
        if flag == 'I':
            self.i_seen += 1
            if self.frmr_on_i and self.i_seen == self.frmr_on_i:
                self._frmr(bytes(frame.data_bytes)[14:16], 0x08)     # Z: N(R) wrong
                self.frrej = True
                return None
        return self.real(frame)


class _Base(unittest.TestCase):
    def setUp(self):
        eax_peers_clear()
        self.addCleanup(eax_peers_clear)
        # the sim switches logging off below ERROR (logging.disable): the warnings are caught at the call
        self.warnings = []
        patcher = mock.patch.object(ax25Connection.logger, 'warning', side_effect=self.warnings.append)
        patcher.start()
        self.addCleanup(patcher.stop)

    def _sim(self, xid=True):
        sim = Sim(maxframe=7, baud=9600, renew_b=True)
        sim.a._port_cfg['parm_eax_mode'] = 'try'
        sim.a._port_cfg['parm_eax_xid'] = xid
        return sim

    def _up(self, sim):
        self.assertTrue(sim.run_until(lambda: sim.b is not None))
        return sim.b


class TestXidFrmrFromTnn(_Base):
    """ KOORDINATION>AX25-50, user report 22.12. (anonymised; station PoPT r41, node TNN 1.79mh03, port with
    parm_eax_mode), the frame sequence as the fixture of the TNN model:
        PoPT SABME+ -> TNN UA+ ; PoPT XID+ (mod 128, k 63, N1 256, T1 8198, N2 20, REJ, half duplex) ;
        TNN I0,0 / I0,1 (C text) ; PoPT RR2- ; PoPT XID+ after 8 s and 16 s (no answer: 'values unchanged') ;
        PoPT I N(R) 2 N(S) 0 'h' ; RR2+ 8 s later ; TNN FRMR- 'rejected XID, ctl AF00, V(S) 2, V(R) 0, W+X' ;
        PoPT SABME+ -> FRMR+ -> UA+ ; then the 'h' again
    TNN takes no XID: before a link it gives no answer (live TEST03 22.12.), on the link it goes into its frame
    reject state. Now our XID goes before the SABME only: three tries unanswered, then SABME - the link never sees
    an XID, the first input is not lost, no link reset. """

    def _tnn(self, sim):
        """ no answer to an XID before the link (TNN 1.79, live TEST03); the frame reject model once B is there """
        sim.chan.drop = lambda src, conf, n: src == 'A' and conf['ctl_flag'] == 'XID' and sim.b is None
        self.assertTrue(sim.run_until(lambda: sim.b is not None))
        return _TnnFrameReject(sim)

    def test_user_report_replay(self):
        with self._sim() as sim:
            tnn = self._tnn(sim)
            self.assertTrue(sim.run_until(lambda: sim.a.l3_state_id == 5))
            sim.a.tx_raw += b'h\r'                             # the user's first input
            self.assertTrue(sim.run_until(lambda: bytes(sim.b.rx_data) == b'h\r' and not sim.a.tx_buf_unACK))
            data = _data(600, 3)
            sim.a.tx_raw += data
            self.assertTrue(sim.run_until(lambda: bytes(sim.b.rx_data) == b'h\r' + data and not sim.a.tx_buf_unACK,
                                          max_ticks=30000))
            mon = sim.chan.mon('A')
            self.assertEqual(mon[:4], ['XID+', 'XID+', 'XID+', 'SABME+'])
            self.assertEqual(mon.count('SABME+'), 1)            # no link reset
            self.assertNotIn('XID+', mon[4:])
            self.assertEqual(tnn.frmr_sent, 0)
            self.assertEqual((sim.a.l3_state_id, sim.a.modulo), (5, 128))
            self.assertTrue(xid_refused('MD2BBB', sim.clock.time()))
            self.assertEqual([w for w in self.warnings if 'FRMR' in w], [])

    def test_next_connect_without_xid(self):
        """ the result is remembered: the next connect to that station goes with SABME at once """
        with self._sim() as sim:
            self._tnn(sim)
            self.assertTrue(sim.run_until(lambda: sim.a.l3_state_id == 5))
        with self._sim() as sim:
            self.assertTrue(sim.run_until(lambda: sim.b is not None and sim.a.l3_state_id == 5))
            self.assertEqual(sim.chan.mon('A')[0], 'SABME+')
            self.assertNotIn('XID+', sim.chan.mon())

    def test_no_second_session(self):
        """ a link reset after FRMR is no new connect: no accept, no C text, no XID """
        with self._sim() as sim:
            self.assertTrue(sim.run_until(lambda: sim.a.l3_state_id == 5))
            _TnnFrameReject(sim, frmr_on_i=2)                   # on B's link object (its XID answer had its own)
            accepted = []
            real_accept = sim.a.accept_connection

            def accept(*a, **kw):
                accepted.append(1)
                return real_accept(*a, **kw)
            sim.a.accept_connection = accept
            data = _data(600, 3)
            sim.a.tx_raw += data
            self.assertTrue(sim.run_until(lambda: sim.chan.mon('A').count('SABME+') == 2
                                          and sim.a.l3_state_id == 5 and not sim.a.tx_buf_unACK, max_ticks=30000))
            self.assertEqual(bytes(sim.b.rx_data), data)
            self.assertEqual(accepted, [])                      # the reset only, no new session
            self.assertEqual(sim.chan.mon('A').count('XID+'), 1)  # the one before the first SABME


class _FrmrAfterEveryReset(_TnnFrameReject):
    """ a peer that answers the first I frame after every UA with FRMR (live TEST03 22.12., cause: PoPT's stale N(R),
    tests/test_ax25_nr_at_tx.py) """

    def rx(self, frame):
        if not self.frrej and frame.ctl_byte.flag == 'I':
            self._frmr(bytes(frame.data_bytes)[14:16], 0x08)
            self.frrej = True
            return None
        return super().rx(frame)


class TestFrmrResetLoop(_Base):
    def test_gives_up_after_three_resets(self):
        with self._sim(xid=False) as sim:
            self._up(sim)
            self.assertTrue(sim.run_until(lambda: sim.a.l3_state_id == 5))
            peer = _FrmrAfterEveryReset(sim)
            sim.a.tx_raw += _data(600, 3)
            self.assertTrue(sim.run_until(lambda: sim.a.l3_state_id in (0, 1, 4) or sim.a.closed, max_ticks=40000))
            mon = sim.chan.mon('A')
            self.assertEqual(mon.count('SABME+'), 1 + ax25Connection.AX25Conn.FRMR_RESETS_MAX)
            self.assertIn('DISC+', mon)
            self.assertGreaterEqual(peer.frmr_sent, ax25Connection.AX25Conn.FRMR_RESETS_MAX + 1)
            self.assertTrue([w for w in self.warnings if 'link given up' in w])

    def test_progress_in_between_goes_on(self):
        """ AX-FRMR1: a frame acknowledged after the resets clears the count, a later FRMR is one reset again """
        with self._sim(xid=False) as sim:
            self._up(sim)
            self.assertTrue(sim.run_until(lambda: sim.a.l3_state_id == 5))
            sim.a._frmr_no_progress = ax25Connection.AX25Conn.FRMR_RESETS_MAX      # as after 3 resets
            first = _data(100, 2)
            sim.a.tx_raw += first
            self.assertTrue(sim.run_until(lambda: bytes(sim.b.rx_data) == first and not sim.a.tx_buf_unACK,
                                          max_ticks=30000))
            self.assertEqual(sim.a.__dict__.get('_frmr_no_progress'), 0)
            sim.b.rx_data.clear()
            _TnnFrameReject(sim, frmr_on_i=1)
            data = _data(300, 3)
            sim.a.tx_raw += data
            self.assertTrue(sim.run_until(lambda: bytes(sim.b.rx_data) == data and not sim.a.tx_buf_unACK,
                                          max_ticks=30000))
            self.assertNotIn('DISC+', sim.chan.mon('A'))


class TestFrmrResetsWithoutProgress(unittest.TestCase):
    """ AX-FRMR1 (TESTWACHE>AX25-15): resets are counted without progress, not per minute; limit per port """

    def _conn(self, **port_cfg):
        conn = ax25Connection.AX25Conn.__new__(ax25Connection.AX25Conn)
        conn.uid, conn.to_call_str, conn._port_cfg = 'MD1AAA:MD2BBB', 'MD2BBB', dict(port_cfg)
        return conn

    def test_slow_resets_still_end_the_link(self):
        """ a reset cycle of 100 s (busy channel): before, 4 FRMR never fell into 60 s and the loop ran on """
        conn = self._conn()
        clock = iter(range(0, 10000, 100))
        with mock.patch.object(ax25Connection.time, 'time', side_effect=lambda: float(next(clock))), \
                self.assertLogs('PoPT', 'WARNING'):
            answers = [conn.frmr_reset_loop() for _ in range(4)]
        self.assertEqual(answers, [False, False, False, True])

    def test_port_limit(self):
        for value, resets in ((1, 1), (5, 5), (0, 1), (99, 20), ('kaputt', 3), (None, 3)):
            with self.subTest(value=value):
                conn = self._conn(parm_frmr_resets_max=value)
                with self.assertLogs('PoPT', 'WARNING'):
                    answers = [conn.frmr_reset_loop() for _ in range(resets + 1)]
                self.assertEqual(answers, [False] * resets + [True])

    def test_factory_value_and_schema(self):
        from cfg.default_config import getNew_port_cfg
        from cfg import cfg_schema
        self.assertEqual(getNew_port_cfg()['parm_frmr_resets_max'], ax25Connection.AX25Conn.FRMR_RESETS_MAX)
        entry = cfg_schema.find('port_cfgs.0.parm_frmr_resets_max')
        self.assertEqual((entry['type'], entry['range']), ('int', (1, 20)))


class TestFrmrOnEstablishedLink(_Base):
    def test_frmr_to_an_i_frame_resets_and_resends(self):
        with self._sim(xid=False) as sim:
            b = self._up(sim)
            self.assertTrue(sim.run_until(lambda: sim.a.l3_state_id == 5 and b.l3_state_id == 5))
            tnn = _TnnFrameReject(sim, frmr_on_i=2)
            data = _data(1200, 5)
            sim.a.tx_raw += data
            self.assertTrue(sim.run_until(lambda: len(sim.b.rx_data) == len(data) and not sim.a.tx_buf_unACK,
                                          max_ticks=40000))
            self.assertEqual(bytes(sim.b.rx_data), data)                    # nothing lost, nothing twice
            self.assertGreaterEqual(tnn.frmr_sent, 1)
            self.assertNotIn('DISC+', sim.chan.mon('A'))
            self.assertEqual(sim.a.l3_state_id, 5)

    def test_peer_gone_during_the_reset(self):
        """ DM to our SABM(E): the link is gone, the session ends (no endless reset) """
        with self._sim(xid=False) as sim:
            b = self._up(sim)
            self.assertTrue(sim.run_until(lambda: sim.a.l3_state_id == 5 and b.l3_state_id == 5))
            tnn = _TnnFrameReject(sim, frmr_on_i=1)

            def dm_to_sabme(frame):
                if frame.ctl_byte.flag in ('SABM', 'SABME'):
                    sim.b.send_DM()
                    return None
                return tnn.rx(frame)
            sim.b.handle_rx = dm_to_sabme
            sim.a.tx_raw += _data(100, 1)
            self.assertTrue(sim.run_until(lambda: sim.a.l3_state_id in (0, 1), max_ticks=20000))


class TestFrmrDecoder(unittest.TestCase):
    def _frame(self, info):
        def addr(call, c=False, last=False):
            return bytes(ord(ch) << 1 for ch in call.ljust(6)) + bytes([(0x80 if c else 0) | 0x60 | (1 if last else 0)])
        frame = AX25Frame()
        frame.decode_ax25frame(addr('MD1AAA') + addr('MD2BBB', c=True, last=True) + bytes([0x87]) + info)
        return frame

    def test_modulo_128_read_by_the_port(self):
        """ the port decodes modulo 8: the 5-octet FRMR is read all the same (before: 'Invalid I-Field length') """
        info = encode_frmr_info(b'\xaf', vs=0, vr=2, cr=False, w=True, x=True, modulo=128)
        with assert_no_logs(self, 'PoPT', level=logging.WARNING):
            frame = self._frame(info)
        self.assertEqual(frame.frmr_info['vr'], 2)
        text = bytes(frame.payload).decode()
        self.assertIn('rejected XID', text)
        self.assertIn('V(S) 0, V(R) 2', text)
        self.assertIn('W: control field unknown', text)
        self.assertIn('X: I field not allowed', text)
        self.assertNotIn('Invalid', text)

    def test_modulo_8(self):
        info = encode_frmr_info(b'\x00', vs=3, vr=5, cr=True, z=True)
        frame = self._frame(info)
        text = bytes(frame.payload).decode()
        self.assertIn('rejected I', text)
        self.assertIn('V(S) 3, V(R) 5', text)
        self.assertIn('Z: invalid N(R)', text)

    def test_other_length(self):
        self.assertIsNone(frmr_info_of(b'\x01\x02'))
        self.assertIn(b'2 octets', decode_FRMR(b'\x01\x02'))
        self.assertEqual(describe_frmr(None), 'FRMR')


class _nothing:
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


if __name__ == '__main__':
    unittest.main()
