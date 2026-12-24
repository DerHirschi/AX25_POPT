"""
SABM/SABME on an established link (S5-S16) resets it, as AX.25 2.2 (SDL connected / timer recovery) and Linux
(ax25_std_in.c state 3/4) do:
- one UA however often it comes; S frames still waiting (old N(R)) are dropped;
- V(S) = V(R) = 0, T1 stopped, REJ and peer busy cleared: S5;
- the unacknowledged I frames go out again from N(S) 0 (Linux requeue), nothing is lost;
- own busy (is_RNR) stays: S8 and RNR right after the UA;
- SABM sets modulo 8, SABME modulo 128 - the requeue comes first, a modulus change loses nothing.
Before: S5/S6 since N1 (TESTBBS), S7-S16 only sent UA and kept the counters.
"""
import unittest
from unittest import mock

from ax25.ax25_l2.ax25dec_enc import AX25Frame
from test_ax25_l2_two_station_sim import Sim
from ax25.ax25_l3 import ax25Connection  # noqa: E402

SELF_BUSY = (8, 10, 11, 13, 14, 16)


# R53 fix (AX25_PEER_RESET.md 2a): these tests reset the link by SABM right after the connect, with the
# clock standing; a real peer reset comes later than PEER_SABM_REPEAT_S. The repeat rule is off here
# (tested in test_ax25_peer_reset_r53).
_SABM_REPEAT_OFF = mock.patch.object(ax25Connection, 'PEER_SABM_REPEAT_S', 0.0)


def setUpModule():
    _SABM_REPEAT_OFF.start()


def tearDownModule():
    _SABM_REPEAT_OFF.stop()


def _rx(sim, flag='SABM'):
    frame = sim.a._get_new_ax25frame()
    frame.ctl_byte.pf = True
    frame.ctl_byte.cmd = True
    getattr(frame.ctl_byte, f'{flag}cByte')()
    frame.encode_ax25frame()
    rx = AX25Frame()
    rx.decode_ax25frame(bytes(frame.data_bytes))
    return rx


class TestSabmReset(unittest.TestCase):
    def _link(self, sim):
        """ B up, with one I frame on air (unacknowledged), three frames received and an RR waiting """
        self.assertTrue(sim.run_until(lambda: sim.b is not None and sim.a.l3_state_id == 5
                                      and sim.b.l3_state_id == 5))
        b = sim.b
        b.tx_raw += b'one'
        b.exec_cron()
        self.assertEqual(list(b.tx_buf_unACK), [0])
        b.tx_buf_2send = []                         # I00 went out
        b.tx_buf_ctl = []
        b.vr = 3
        b.send_RR()                                 # still waiting, N(R) 3
        return b

    def _check(self, b, state, busy):
        flags = [f.ctl_byte.flag for f in b.tx_buf_ctl]
        self.assertEqual(flags, ['UA', 'RNR'] if busy else ['UA'], state)
        if busy:
            self.assertEqual((b.tx_buf_ctl[1].ctl_byte.nr, b.tx_buf_ctl[1].ctl_byte.pf), (0, False))
        self.assertEqual((b.vs, b.vr, b.tx_buf_unACK, b.n2, b.REJ_is_set), (0, 0, {}, 0, False), state)
        self.assertEqual(b.t1, 0, state)
        self.assertEqual(list(b._tx_buf_l3), [(0xF0, b'one')], state)
        self.assertEqual(b.l3_state_id, 8 if busy else 5, state)

    def test_every_connected_state(self):
        for state in range(5, 17):
            with self.subTest(state=state), Sim() as sim:
                b = self._link(sim)
                busy = state in SELF_BUSY
                b.is_RNR = busy
                b.REJ_is_set = state in (6, 14, 15, 16)
                b.change_l3_state(state)
                b.handle_rx(_rx(sim))
                self._check(b, state, busy)

    def test_repeated_sabm_one_ua(self):
        for state in (7, 8, 9, 10):
            with self.subTest(state=state), Sim() as sim:
                b = self._link(sim)
                busy = state in SELF_BUSY
                b.is_RNR = busy
                b.change_l3_state(state)
                for _ in range(3):
                    b.handle_rx(_rx(sim))
                    sim.clock.now += 0.4
                self._check(b, state, busy)

    def test_data_goes_out_again_from_ns_0(self):
        with Sim() as sim:
            b = self._link(sim)
            b.change_l3_state(9)                    # peer was busy
            b.handle_rx(_rx(sim))
            b.exec_cron()
            self.assertEqual([(f.ctl_byte.flag, f.ctl_byte.ns, bytes(f.payload)) for f in b.tx_buf_2send],
                             [('I', 0, b'one')])

    def test_sabme_on_modulo_8_link(self):
        with Sim() as sim:
            b = self._link(sim)
            b.eax_mode = lambda: 'accept'
            b.handle_rx(_rx(sim, 'SABME'))
            self.assertEqual(b.modulo, 128)
            self._check(b, 5, False)                # requeued, not dropped by the modulus change

    def test_sabme_on_modulo_128_link_drops_old_link_state(self):
        """ review DEV-Plan-Protokoll SOLL 1: a frame kept out of order on the old link must not be delivered
        as new data once V(R) of the new link reaches its N(S); the XID window of the old link is gone too """
        with Sim() as sim:
            b = self._link(sim)
            b.eax_mode = lambda: 'accept'
            b.handle_rx(_rx(sim, 'SABME'))                     # now modulo 128
            b._reseq = {3: (0xF0, b'OLD-DATA')}
            b._k_peer = 2
            b.handle_rx(_rx(sim, 'SABME'))                     # reset, same modulus
            self.assertNotIn('_reseq', b.__dict__)
            self.assertNotIn('_k_peer', b.__dict__)
            got = []
            b._process_recv_data = lambda data: got.append(bytes(data))
            for ns in range(4):                                 # the new link delivers 0..3
                b.vr, b._ns = ns, ns
                b._reseq_drain()
            self.assertEqual(got, [])

    def test_sabm_on_modulo_128_link(self):
        with Sim() as sim:
            b = self._link(sim)
            b.eax_mode = lambda: 'accept'
            b.handle_rx(_rx(sim, 'SABME'))
            b.tx_buf_ctl = []
            b.handle_rx(_rx(sim))
            self.assertEqual(b.modulo, 8)
            self.assertEqual([f.ctl_byte.flag for f in b.tx_buf_ctl], ['UA'])

    def test_sabme_ignored_when_eax_off(self):
        with Sim() as sim:
            b = self._link(sim)
            b.eax_mode = lambda: 'off'
            b.handle_rx(_rx(sim, 'SABME'))
            self.assertEqual((b.modulo, b.vr, list(b.tx_buf_unACK)), (8, 3, [0]))

    def test_whole_link_after_reset_in_busy_state(self):
        """ B is busy (S8) and gets a SABM: after the reset both sides go on and the data arrives once """
        with Sim() as sim:
            self.assertTrue(sim.run_until(lambda: sim.b is not None and sim.a.l3_state_id == 5
                                          and sim.b.l3_state_id == 5))
            sim.b.set_RNR()
            sim.b.handle_rx(_rx(sim))
            self.assertEqual(sim.b.l3_state_id, 8)
            sim.b.unset_RNR()
            sim.a.tx_raw += bytes(range(200))
            sim.b.tx_raw += bytes(range(100))
            self.assertTrue(sim.run_until(lambda: len(sim.b.rx_data) >= 200 and len(sim.a.rx_data) >= 100))
            self.assertEqual((bytes(sim.b.rx_data), bytes(sim.a.rx_data)), (bytes(range(200)), bytes(range(100))))


if __name__ == '__main__':
    unittest.main()
