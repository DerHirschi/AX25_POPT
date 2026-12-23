"""
NETROM-106 (1) (KOORDINATION, operation 2.127.63): node and box in one PoPT instance on one AXIP port. A station
connects 'C BOX via NODE' as it did when they were separate instances. The digi of NODE sent the link on, nobody
heard it (our own transmission), the L3 digi found the caller's link on its own port and both sides disconnected,
again every few seconds. Now the digi delivers it to the station of this instance: the link ends at BOX, BOX's
frames go out via NODE with the H bit set.
Real port, connection manager and AX25Conn of D (tests/node_e2e_sim.py). Calls are free inventions.
"""
import unittest

from cfg.constant import CLI_TYP_NODE
from cfg.default_config import getNew_station_cfg
from tests import node_e2e_sim as nsim
from test_ax25_l2_two_station_sim import SimConn

BOX = 'MD2BOX'


class TestDigiToOwnBox(unittest.TestCase):

    def _sim(self, mode, target=BOX):
        sim = nsim.NodeSim(mode=mode)
        self.addCleanup(sim.close)
        for port_cfg in sim.cfg['port_cfgs'].values():
            port_cfg['parm_StationCalls'] = list(port_cfg['parm_StationCalls']) + [BOX]
        sim.cfg['stat_cfgs'][BOX] = dict(getNew_station_cfg(), stat_parm_Call=BOX, stat_parm_cli=CLI_TYP_NODE)
        sim.a = SimConn(nsim.CALL_A, target, incoming=False, **sim.conn_kw)
        sim.a.via_calls = [nsim.STATION]
        return sim

    def _box_conns(self, sim):
        return [c for c in sim.d_conns() if c.my_call_str == BOX]

    def _check(self, mode):
        sim = self._sim(mode)
        self.assertTrue(sim.run_until(sim.a_up, max_s=120), f'{mode}: A not connected to the box via the node')
        conns = self._box_conns(sim)
        self.assertEqual(len(conns), 1)
        self.assertEqual(conns[0].digi_call, nsim.STATION)
        self.assertEqual(sim.digi_entries(), 0)             # no onward link of the digi
        sim.run_for(30)
        self.assertTrue(sim.a_up())                         # stays up (no 'both sides disconnect')
        self.assertFalse([line for line in sim.errors.lines if 'both sides disconnect' in line])
        frames = sim.ports[0].__dict__.get('_digi_frames', {})
        self.assertGreaterEqual(frames.get('local', 0), 1)

    def test_l3_digi_delivers_to_own_box(self):
        self._check('l3')

    def test_l2_digi_delivers_to_own_box(self):
        self._check('l2')

    def test_counter_check_foreign_target_still_digipeated(self):
        # a target that is no station of ours goes on as before (C answers through the digi)
        sim = nsim.NodeSim(mode='l3')
        self.addCleanup(sim.close)
        self.assertTrue(sim.run_until(lambda: sim.a_up() and sim.c_up(), max_s=120))
        self.assertEqual(sim.ports[0].__dict__.get('_digi_frames', {}).get('local', 0), 0)


if __name__ == '__main__':
    unittest.main()
