"""
Hunt R48 (Testwache, H48-CORE): NETROM-106 'C BOX via NODE' delivered to a station of this instance
(ax25Port._digi_local_delivery). Node and box in one PoPT instance, one port (tests/node_e2e_sim.py: real port,
connection manager, AX25Conn of D).

H48-CORE-1: 'we are the last via' compared only the call of the LAST via with ours. A path that has our call again
at its end ('C BOX via NODE,MD3XYZ,NODE', loop test over another digi and back) was delivered at the FIRST hop:
MD3XYZ was skipped, the link ran with a path whose later digis never repeated.

H48-CORE-2: a refused connect (block list 'reject', allowlist, TNC busy, global reject) to the box via our digi got
its DM without the H bit of our digi call ('MD2BOX>MD1AAA,MD2DIG'). Nobody repeats it (we are the digi, our own
transmission is not heard), the caller drops it and retries until N2: the refusal never arrives.
Calls are free inventions (MD<n>xxx).
"""
import unittest

from cfg.constant import CLI_TYP_NODE
from cfg.default_config import getNew_station_cfg
from tests import node_e2e_sim as nsim
from portgroup_sim import decode
from test_ax25_l2_two_station_sim import SimConn

BOX = 'MD2BOX'
FAR = 'MD3XYZ'


def _sim(test, mode, vias, target=BOX):
    sim = nsim.NodeSim(mode=mode)
    test.addCleanup(sim.close)
    for port_cfg in sim.cfg['port_cfgs'].values():
        port_cfg['parm_StationCalls'] = list(port_cfg['parm_StationCalls']) + [BOX]
    sim.cfg['stat_cfgs'][BOX] = dict(getNew_station_cfg(), stat_parm_Call=BOX, stat_parm_cli=CLI_TYP_NODE)
    sim.a = SimConn(nsim.CALL_A, target, incoming=False, **sim.conn_kw)
    sim.a.via_calls = list(vias)
    sim.sent = []
    for port in sim.ports.values():
        orig = port.tx_out

        def tx_out(fr, ch=0, orig=orig):
            sim.sent.append(decode(bytes(fr.data_bytes)))
            return orig(fr, ch)
        port.tx_out = tx_out
    return sim


def _box_conns(sim):
    return [c for c in sim.d_conns() if c.my_call_str == BOX]


def _local(sim):
    return sim.ports[0].__dict__.get('_digi_frames', {}).get('local', 0)


class TestLoopPath(unittest.TestCase):
    """ H48-CORE-1 """

    def test_loop_over_other_digi_not_delivered_at_first_hop(self):
        sim = _sim(self, 'l2', [nsim.STATION, FAR, nsim.STATION])
        sim.run_for(3)
        self.assertEqual(_local(sim), 0, 'delivered locally although MD3XYZ and our call follow')
        self.assertEqual(_box_conns(sim), [])
        onward = [f for f in sim.sent if f.from_call.call_str == nsim.CALL_A and f.to_call.call_str == BOX]
        self.assertTrue(onward, 'the SABM was not digipeated towards MD3XYZ')
        self.assertEqual([(c.call_str, bool(c.c_bit)) for c in onward[0].via_calls],
                         [(nsim.STATION, True), (FAR, False), (nsim.STATION, False)])

    def test_counter_check_last_via_still_local(self):
        # our call only at the end: still delivered (NETROM-106)
        sim = _sim(self, 'l2', [nsim.STATION])
        self.assertTrue(sim.run_until(sim.a_up, max_s=60))
        self.assertGreaterEqual(_local(sim), 1)

    def test_counter_check_tnn_double_call_still_local(self):
        # 'NODE,NODE' (TNN puts its call twice): still the end of the path
        sim = _sim(self, 'l2', [nsim.STATION, nsim.STATION])
        self.assertTrue(sim.run_until(sim.a_up, max_s=60))
        self.assertGreaterEqual(_local(sim), 1)


class TestRefusedLocalDelivery(unittest.TestCase):
    """ H48-CORE-2 """

    def _dms(self, sim):
        return [f for f in sim.sent if f.ctl_byte.flag == 'DM' and f.to_call.call_str == nsim.CALL_A]

    def _blocked(self, mode, vias):
        sim = _sim(self, mode, vias)
        sim.cfg['block_list'] = {0: {nsim.CALL_A: 2}}       # reject
        sim.run_for(5)
        return sim

    def test_dm_via_our_digi_has_h_bit_l3(self):
        sim = self._blocked('l3', [nsim.STATION])
        dms = self._dms(sim)
        self.assertTrue(dms, 'no DM to the refused caller')
        self.assertTrue(all(f.is_digipeated for f in dms),
                        [[(c.call_str, bool(c.c_bit)) for c in f.via_calls] for f in dms])
        self.assertTrue(sim.a.closed, 'the caller never got the refusal')

    def test_dm_via_our_digi_has_h_bit_l2(self):
        sim = self._blocked('l2', [nsim.STATION])
        self.assertTrue(self._dms(sim))
        self.assertTrue(sim.a.closed, 'the caller never got the refusal')

    def test_counter_check_direct_connect_refused(self):
        # without via: the DM reaches the caller (the model and the block list work)
        sim = self._blocked('l3', [])
        self.assertTrue(sim.a.closed)


if __name__ == '__main__':
    unittest.main()
