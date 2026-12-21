"""
GUI>AX25-11 (R37 user report): the digi counters of a port (digi_snapshot()['frames'] tx/ui) also counted the own
DM answers that go out through send_digi_frame (routing digi: SABM via a node call without station config, R3;
managed digi: DM to the caller when the onward link fails, S10). The system schema then showed DIGI 'aktiv 2/min'
with all digis off. Now only frames repeated for others count as tx/ui; own answers count as 'answer'.

Real AX25Port objects of node D (tests/node_e2e_sim.py): the frames go through the real rx_handler, digi buffer and
_tx_digi_buf onto the simulated channel.
"""
import unittest
from unittest import mock

from node_e2e_sim import NodeSim

from cfg import log_helpers


def _frames(sim):
    """ digi counters of all ports of D added up """
    res = {}
    for port in sim.ports.values():
        for key, value in port.digi_snapshot()['frames'].items():
            res[key] = res.get(key, 0) + value
    return res


class TestDigiCountAnswer(unittest.TestCase):
    def setUp(self):
        # own log throttle: the R3 path logs a throttled WARNING per caller; with the shared one the test of R3 in
        # test_ax25_node_e2e_sim (same calls, later in the suite) would not see its WARNING
        patcher = mock.patch.object(log_helpers, '_THROTTLE', log_helpers.Throttle())
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_dm_of_the_routing_digi_is_no_digi_traffic(self):
        """ R3 path: SABM via the node call without station config -> DM; no digi is on """
        with NodeSim(mode='route', station=False) as sim:
            self.assertTrue(sim.run_until(lambda: sim.a.closed, max_s=60))
            frames = _frames(sim)
            self.assertEqual((frames.get('tx'), frames.get('ui')), (0, 0))
            self.assertGreaterEqual(frames.get('answer', 0), 1)

    def test_dm_of_the_managed_digi_is_no_digi_traffic(self):
        """ S10 path: the managed digi cannot reach C and answers the caller with DM """
        with NodeSim(mode='l3', c_present=False) as sim:
            self.assertTrue(sim.run_until(lambda: sim.a.closed, max_s=600))
            frames = _frames(sim)
            self.assertEqual((frames.get('tx'), frames.get('ui')), (0, 0))
            self.assertGreaterEqual(frames.get('answer', 0), 1)

    def test_repeated_frames_still_count(self):
        """ plain digi (L2): what it repeats for A and C is digi traffic, no answers """
        with NodeSim(mode='l2') as sim:
            self.assertTrue(sim.run_until(lambda: sim.a.l3_state_id == 5, max_s=120))
            frames = _frames(sim)
            self.assertGreaterEqual(frames.get('tx', 0), 2)        # SABM and UA repeated
            self.assertEqual(frames.get('answer', 0), 0)


if __name__ == '__main__':
    unittest.main()
