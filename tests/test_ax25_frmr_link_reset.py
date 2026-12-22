"""
Live report 21.12. (Koordination, anonymised): PoPT (EAX.25) connects to a TNN 1.79 node with SABME, sends XID
after the UA; TNN answers FRMR (l2rx.c: a U frame with an I field other than FRMR -> sdfrmr(0x03), W+X) and stays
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
        sim = Sim(maxframe=7, baud=9600)
        sim.a._port_cfg['parm_eax_mode'] = 'try'
        sim.a._port_cfg['parm_eax_xid'] = xid
        return sim

    def _up(self, sim):
        self.assertTrue(sim.run_until(lambda: sim.b is not None))
        return sim.b


class TestXidFrmrFromTnn(_Base):
    def test_link_reset_and_data_goes_on(self):
        with self._sim() as sim:
            self._up(sim)
            tnn = _TnnFrameReject(sim)
            self.assertTrue(sim.run_until(lambda: sim.a.l3_state_id == 5 and tnn.frmr_sent))
            data = _data(600, 3)
            sim.a.tx_raw += data
            self.assertTrue(sim.run_until(lambda: len(sim.b.rx_data) == len(data) and not sim.a.tx_buf_unACK,
                                          max_ticks=30000))
            self.assertEqual(bytes(sim.b.rx_data), data)
            mon = sim.chan.mon('A')
            # one reset after the FRMR; R41c: the first I frames may go before the FRMR comes in (no T1 left from
            # the SABME), they go again after the reset
            self.assertEqual(mon[:2], ['SABME+', 'XID+'])
            self.assertEqual(mon.count('SABME+'), 2)
            self.assertNotIn('DISC+', mon)
            # R41c: the TNN answers every I frame that came before our reset with FRMR again (its frame reject state)
            self.assertEqual((sim.a.l3_state_id, sim.a.modulo), (5, 128))
            self.assertGreaterEqual(tnn.frmr_sent, 1)
            self.assertTrue(xid_refused('MD2BBB', sim.clock.time()))
            warnings = [w for w in self.warnings if 'FRMR' in w]
            self.assertEqual(len(warnings), 1)
            self.assertIn('rejected XID', warnings[0])
            self.assertIn('X: I field not allowed', warnings[0])
            self.assertIn('link reset', warnings[0])

    def test_no_second_session(self):
        """ the reset is no new connect: no accept, no C text, no XID again """
        with self._sim() as sim:
            self._up(sim)
            _TnnFrameReject(sim)
            accepted = []
            real_accept = sim.a.accept_connection

            def accept(*a, **kw):
                accepted.append(1)
                return real_accept(*a, **kw)
            sim.a.accept_connection = accept
            self.assertTrue(sim.run_until(lambda: sim.chan.mon('A').count('SABME+') == 2
                                          and sim.a.l3_state_id == 5))
            sim.run_until(lambda: False, max_ticks=sim.tick + 500)
            self.assertEqual(accepted, [1])                     # the connect only, not the reset
            self.assertEqual(sim.chan.mon('A').count('XID+'), 1)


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
