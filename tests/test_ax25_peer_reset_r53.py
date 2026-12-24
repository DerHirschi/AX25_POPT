"""
R53 peer reset (doc/protokolle/AX25_PEER_RESET.md). Live case (1200 Bd radio port): a peer sent SABM on an
established link in bundles of three, 2.4 s apart, every 2 minutes, for 100 minutes; PoPT answered each with UA
and its full window of 7 I frames (~13 s on air), nothing was ever acknowledged.
- careful restart: after a peer reset one I frame with P until the first acknowledgement (spec 2)
- SABMs less than PEER_RESET_BUNDLE_S apart are one bundle; DISC at the fourth bundle without progress (spec 3)
Calls are made up (MD<n>xxx).
"""
import logging
import unittest
from types import SimpleNamespace

import cli  # noqa: F401  (import order)
from ax25.ax25_l2.ax25dec_enc import AX25Frame
from ax25.ax25_l3 import ax25Connection
from ax25.ax25_l3.ax25Connection import (PEER_RESET_BUNDLE_MAX_S, PEER_RESET_BUNDLE_S, PEER_RESET_BUNDLES_MAX,
                                         PEER_SABM_REPEAT_S)
from log_assert import assert_no_logs
from test_ax25_l2_two_station_sim import Sim, SimConn, _data

PEER_T1 = 2.4           # live: 3 SABM 2.4 s apart
BUNDLE_EVERY = 120.0    # live: a bundle every 2 minutes


def _frame(kind, nr=0, pf=False, cmd=False):
    f = AX25Frame(dict(from_call_str='MD5XXX', to_call_str='MD1ABC', via_calls=[]))
    if kind == 'SABM':
        f.ctl_byte.SABMcByte()
        f.ctl_byte.pf = True
    else:
        f.ctl_byte.RRcByte()
        f.ctl_byte.pf, f.ctl_byte.nr = pf, nr
        f.ctl_byte.cmd = cmd
    f.encode_ax25frame()
    back = AX25Frame()
    back.decode_ax25frame(bytes(f.data_bytes))
    return back


class TestPeerReset(unittest.TestCase):

    def _established(self, sim):
        """ state 5, k = 7, all 7 frames out and unacknowledged, more data waiting """
        conn = SimConn('MD1ABC', 'MD5XXX', incoming=False, paclen=256, maxframe=7)
        conn.change_l3_state(5)
        conn.tx_raw += _data(256 * 12)
        conn.build_I_fm_raw_buf()
        conn.tx_buf_2send = []
        self.assertEqual(len(conn.tx_buf_unACK), 7)
        conn.t1 = sim.clock.now + 100       # T1 running for the open frames
        return conn

    @staticmethod
    def _burst(conn):
        """ what goes out in the port's next round: the state's tx (I frames), then ctl + 2send """
        conn._l3_state_exec.tx()
        out = [(f.ctl_byte.flag, bool(f.ctl_byte.pf)) for f in conn.tx_buf_ctl + conn.tx_buf_2send]
        conn.tx_buf_ctl, conn.tx_buf_2send = [], []
        for frame in conn.tx_buf_unACK.values():
            frame._never_sent = False
        return out

    def _sabm(self, sim, conn, gap):
        sim.clock.now += gap
        conn.handle_rx(_frame('SABM'))

    def test_burst_after_sabm_is_ua_and_one_poll(self):
        """ before R53: UA + 7 I frames in one round. Now UA, then one I frame with P """
        with Sim(with_b=False) as sim:
            conn = self._established(sim)
            self._sabm(sim, conn, 1.0)
            self.assertEqual(self._burst(conn), [('UA', True), ('I', True)])
            self.assertEqual(conn.l3_state_id, 5)
            self.assertEqual(len(conn.tx_buf_unACK), 1)
            self.assertEqual(self._burst(conn), [])         # nothing more until it is acknowledged

    def test_normal_window_after_the_first_ack(self):
        with Sim(with_b=False) as sim:
            conn = self._established(sim)
            self._sabm(sim, conn, 1.0)
            self._burst(conn)
            conn.handle_rx(_frame('RR', nr=1, pf=True))     # F to our poll, acknowledges frame 0
            self.assertEqual(conn.tx_buf_unACK, {})
            self.assertFalse(conn._peer_reset_slow)
            self.assertEqual(conn.k_max(), 7)
            out = self._burst(conn)
            self.assertEqual(out, [('I', False)] * 7)

    def test_one_bundle_counts_once(self):
        """ three SABM 2.4 s apart (the peer's own T1 repeats): one bundle, three UA, no DISC """
        with Sim(with_b=False) as sim:
            conn = self._established(sim)
            for i in range(3):
                self._sabm(sim, conn, PEER_T1 if i else 1.0)
                self.assertEqual(self._burst(conn)[0], ('UA', True))
            self.assertEqual(conn._peer_reset_bundles, 1)
            self.assertEqual(conn.l3_state_id, 5)

    def test_disc_at_the_fourth_bundle(self):
        """ the live pattern: bundles of 3 SABM every 2 min, never an acknowledgement. Before R53 every SABM got
            a UA for 100 minutes; now 3 bundles get UA, the first SABM of the fourth gets DISC """
        with Sim(with_b=False) as sim:
            logging.disable(logging.NOTSET)                 # Sim mutes WARNING
            conn = self._established(sim)
            with assert_no_logs(self, ax25Connection.logger, 'WARNING'):
                for b in range(PEER_RESET_BUNDLES_MAX):
                    for i in range(3):
                        self._sabm(sim, conn, PEER_T1 if i else BUNDLE_EVERY)
                        self.assertEqual(self._burst(conn)[0], ('UA', True), (b, i))
            self.assertEqual(conn.l3_state_id, 5)
            sim.clock.now += BUNDLE_EVERY
            with self.assertLogs(ax25Connection.logger, 'WARNING') as cm:
                conn.handle_rx(_frame('SABM'))
            self.assertIn('peer resets without progress', cm.output[0])
            self.assertEqual([f.ctl_byte.flag for f in conn.tx_buf_ctl + conn.tx_buf_2send], ['DISC'])
            self.assertEqual(conn.l3_state_id, 4)
            self.assertEqual((conn.l2_end_reason, conn.l2_end_cause), ('failed', 'peer resets without progress'))

    def test_progress_clears_the_count(self):
        with Sim(with_b=False) as sim:
            conn = self._established(sim)
            for _b in range(PEER_RESET_BUNDLES_MAX):
                self._sabm(sim, conn, BUNDLE_EVERY)
                self._burst(conn)
            conn.handle_rx(_frame('RR', nr=1, pf=True))     # our frame 0 acknowledged
            self.assertEqual(conn._peer_reset_bundles, 0)
            self._sabm(sim, conn, BUNDLE_EVERY)
            self.assertEqual(self._burst(conn)[0], ('UA', True))
            self.assertEqual(conn.l3_state_id, 5)

    def test_idle_link_not_counted(self):
        """ nothing of ours waits: a reset costs nothing, no count, never DISC """
        with Sim(with_b=False) as sim:
            conn = SimConn('MD1ABC', 'MD5XXX', incoming=False, paclen=256, maxframe=7)
            conn.change_l3_state(5)
            for _b in range(PEER_RESET_BUNDLES_MAX + 3):
                self._sabm(sim, conn, BUNDLE_EVERY)
                self.assertEqual(self._burst(conn), [('UA', True)])
            self.assertEqual(conn.__dict__.get('_peer_reset_bundles', 0), 0)
            self.assertEqual(conn.l3_state_id, 5)

    def test_bundle_window(self):
        """ a SABM just under PEER_RESET_BUNDLE_S after the last belongs to the bundle, just over starts one """
        with Sim(with_b=False) as sim:
            conn = self._established(sim)
            self._sabm(sim, conn, 1.0)
            self._sabm(sim, conn, PEER_RESET_BUNDLE_S - 0.5)
            self.assertEqual(conn._peer_reset_bundles, 1)
            self._sabm(sim, conn, PEER_RESET_BUNDLE_S + 0.5)
            self.assertEqual(conn._peer_reset_bundles, 2)

    def test_sabm_every_25_s_is_disconnected(self):
        """ Koordination decision 1: a bundle ends 60 s after its first SABM. A SABM every 25 s (under the 30 s
            gap) makes a new bundle each 75 s; the fourth bundle gets DISC """
        self.assertLess(25.0, PEER_RESET_BUNDLE_S)
        with Sim(with_b=False) as sim:
            logging.disable(logging.NOTSET)                 # Sim mutes WARNING
            conn = self._established(sim)
            with self.assertLogs(ax25Connection.logger, 'WARNING') as cm:
                for n in range(40):
                    self._sabm(sim, conn, 25.0)
                    out = self._burst(conn)
                    if conn.l3_state_id == 4:
                        break
                    self.assertEqual(out[0], ('UA', True), n)
            self.assertIn('peer resets without progress', cm.output[-1])
            self.assertEqual(out, [('DISC', True)])
            # bundles start at SABM 0, 3, 6, 9 (each 75 s): DISC at the 10th SABM
            self.assertEqual(n, 3 * PEER_RESET_BUNDLES_MAX)
            self.assertEqual(3 * 25.0, 75.0)
            self.assertGreaterEqual(3 * 25.0, PEER_RESET_BUNDLE_MAX_S)

    def test_bundle_max_duration(self):
        with Sim(with_b=False) as sim:
            conn = self._established(sim)
            self._sabm(sim, conn, 1.0)
            self._sabm(sim, conn, 20.0)
            self._sabm(sim, conn, 20.0)                     # 40 s after the first: same bundle
            self.assertEqual(conn._peer_reset_bundles, 1)
            self._sabm(sim, conn, 20.0)                     # 60 s after the first: a new one
            self.assertEqual(conn._peer_reset_bundles, 2)

    def test_dama_slave_no_poll(self):
        """ Koordination decision 4: as DAMA slave no P; one I frame, then the master's poll """
        with Sim(with_b=False) as sim:
            conn = self._established(sim)
            conn.own_port = SimpleNamespace(port_id=0, _dama_master=lambda: 'MD9DAM')
            self._sabm(sim, conn, 1.0)
            self.assertEqual(self._burst(conn), [('UA', True), ('I', False)])
            self.assertEqual(self._burst(conn), [])         # the rest waits for the acknowledgement

    def test_crossing_with_own_reset(self):
        """ Koordination decision 3: the peer's SABM while our own reset waits in state 2: reset by the peer,
            careful restart; not counted (states 5-16 only) """
        with Sim(with_b=False) as sim:
            logging.disable(logging.NOTSET)
            conn = self._established(sim)
            with self.assertLogs(ax25Connection.logger, 'WARNING'):
                conn.link_reset_own(why='test')
            conn.change_l3_state(2)
            conn.tx_buf_ctl, conn.tx_buf_2send = [], []
            self._sabm(sim, conn, 1.0)
            self.assertEqual(conn.l3_state_id, 5)
            self.assertEqual(self._burst(conn), [('UA', True), ('I', True)])
            self.assertEqual(conn.__dict__.get('_peer_reset_bundles', 0), 0)


class TestSabmCopy(unittest.TestCase):
    """ R53 fix (spec 2a; mcast soak seeds 17/19, DEV-Koordination): a late copy of the peer's SABM on the
        established link. Before the fix the called side reset a second time, its careful restart (k = 1) made
        the peer's N(R) invalid, the link reset itself and part of the stream came twice """

    def test_late_sabm_copy_data_exact(self):
        for delay in (2, 4, 6, 10, 15, 19):                 # ticks of 0.1 s: up to 1.9 s as in the soak
            with self.subTest(delay=delay), Sim() as sim:
                seen = []

                def hook(dst, frame, raw, sim=sim, seen=seen, delay=delay):
                    if dst == 'B' and frame.ctl_byte.flag == 'SABM' and not seen:
                        seen.append(raw)
                        sim.chan.queue.append((sim.tick + delay, 'B', raw))     # the copy, late
                    return True
                sim.rx_hook = hook
                self.assertTrue(sim.run_until(lambda: sim.b is not None and sim.b.l3_state_id == 5
                                              and sim.a.l3_state_id == 5))
                data_a, data_b = _data(3000, 3), _data(3000, 4)
                sim.a.tx_raw += data_a
                sim.b.tx_raw += data_b
                done = lambda: (len(sim.b.rx_data) >= len(data_a) and len(sim.a.rx_data) >= len(data_b)
                                and not sim.a.tx_buf_unACK and not sim.b.tx_buf_unACK)
                self.assertTrue(sim.run_until(done, max_ticks=30000))
                self.assertEqual(bytes(sim.b.rx_data), data_a)
                self.assertEqual(bytes(sim.a.rx_data), data_b)
                self.assertEqual(len(seen), 1)
                self.assertEqual(sim.chan.mon('B').count('UA+'), 2)     # the copy got its UA as well
                self.assertNotIn('SABM+', sim.chan.mon('B'))            # no reset of B's own followed

    def test_copy_changes_nothing(self):
        """ unit: within PEER_SABM_REPEAT_S a second SABM gets a UA, numbers and open frames stay """
        with Sim(with_b=False) as sim:
            conn = TestPeerReset._established(TestPeerReset(), sim)
            sim.clock.now += 1.0
            conn.handle_rx(_frame('SABM'))
            TestPeerReset._burst(conn)
            conn.tx_raw += _data(256, 5)
            state = (conn.vs, conn.vr, sorted(conn.tx_buf_unACK))
            sim.clock.now += PEER_SABM_REPEAT_S - 0.5
            conn.handle_rx(_frame('SABM'))
            self.assertEqual([(f.ctl_byte.flag, bool(f.ctl_byte.pf)) for f in conn.tx_buf_ctl], [('UA', True)])
            self.assertEqual((conn.vs, conn.vr, sorted(conn.tx_buf_unACK)), state)
            sim.clock.now += PEER_SABM_REPEAT_S + 0.5         # later: a reset again
            conn.tx_buf_ctl = []
            conn.handle_rx(_frame('SABM'))
            self.assertEqual((conn.vs, conn.tx_buf_unACK), (0, {}))


if __name__ == '__main__':
    unittest.main()
