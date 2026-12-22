"""Protocol tests: DM from the peer on an established link (DEV-AX25 7bb187a8, AX.25 2.2 SDL: DM in Connected and
Timer Recovery -> disconnected, no DISC of our own). Two-station simulation (tests/test_ax25_l2_two_station_sim),
the peer B is replaced by a station that has lost its link and answers with DM, like the TNN neighbour of the
capture 22.12. Calls MD<n>xxx.
"""
import unittest
from types import SimpleNamespace
from unittest import mock

from tests.test_ax25_l2_two_station_sim import Sim, SimConn, _data


def _connected(sim):
    return sim.run_until(lambda: sim.b is not None and sim.a.l3_state_id == 5 and sim.b.l3_state_id == 5)


def _b_loses_link(sim, pf=False):
    """ from now on B answers every frame with DM (its link is gone), and sends one DM at once """
    orig = SimConn.handle_rx

    def lost(conn, frame):
        if conn.is_incoming_conn:
            conn.send_DM()
            return
        orig(conn, frame)
    patch = mock.patch.object(SimConn, 'handle_rx', lost)
    patch.start()
    sim.b._l3_state_exec = SimpleNamespace(cron=lambda: None, stat_index=1)
    sim.b.send_DM()
    return patch


def _after(sim, mark):
    """ monitor strings of A after the log position mark """
    return [m for _t, s, m, _d in sim.chan.log[mark:] if s == 'A']


class TestDmOnEstablishedLink(unittest.TestCase):

    def _run(self, recovery=False, with_data=True):
        drop_b = {'on': False}
        with Sim(drop=lambda src, conf, n: drop_b['on'] and src == 'B') as sim:
            self.assertTrue(_connected(sim))
            if with_data:
                sim.a.tx_raw += _data(3000, 3)
                self.assertTrue(sim.run_until(lambda: len(sim.b.rx_data) >= 500))
            if recovery:
                # B's acks get lost: A runs into T1 and timer recovery (S... with RR/poll), then the DM comes
                drop_b['on'] = True
                start = sim.a.l3_state_id
                self.assertTrue(sim.run_until(lambda: sim.a.l3_state_id != start or 'RR+' in ' '.join(sim.chan.mon('A')),
                                              max_ticks=5000))
                drop_b['on'] = False
            state = sim.a.l3_state_id
            mark = len(sim.chan.log)
            patch = _b_loses_link(sim)
            try:
                ended = sim.run_until(lambda: sim.a.closed or sim.a.l3_state_id in (0, 1), max_ticks=3000)
                for _ in range(400):            # some more time: nothing must follow
                    sim.step()
            finally:
                patch.stop()
            return sim, state, ended, _after(sim, mark)

    def test_dm_during_transfer_ends_without_disc(self):
        sim, state, ended, after = self._run()
        self.assertGreaterEqual(state, 5)
        self.assertTrue(ended)
        self.assertNotIn('DISC+', after)
        self.assertNotIn('DISC-', after)
        self.assertFalse(any(m.startswith('I') for m in after[2:]), after)      # at most what was on the way

    def test_dm_in_idle_link(self):
        sim, state, ended, after = self._run(with_data=False)
        self.assertEqual(state, 5)
        self.assertTrue(ended)
        self.assertEqual([m for m in after if 'DISC' in m or m.startswith('I')], [])

    def test_dm_in_timer_recovery(self):
        sim, state, ended, after = self._run(recovery=True)
        self.assertTrue(ended)
        self.assertNotIn('DISC+', after)
        self.assertLessEqual(len(after), 3, after)      # no repeats, no polls after the DM

    def test_no_dm_ping_pong(self):
        """ the old way: DISC answered with one more DM; now B's DM gets no answer at all """
        sim, _state, _ended, after = self._run()
        self.assertLessEqual(sum(1 for m in sim.chan.mon('B') if m.startswith('DM')), 1)


if __name__ == '__main__':
    unittest.main()
