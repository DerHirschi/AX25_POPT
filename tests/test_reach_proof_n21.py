"""
P181 (N21/27, PRP-122/123): the shared reach proof block ax25/reach_proof.py - hearing alone never counts, a
proof runs out after lost_s; the DAMA slave takes its proof rule from it (one rule for DAMA and NET/ROM).
Invented calls only.
"""
import unittest

from ax25 import reach_proof as R
from ax25.ax25_ports import dama_slave


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


class TestReachProof(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.rp = R.ReachProof(lost_s=600, clock=self.clock)

    def test_never_heard(self):
        self.assertEqual(self.rp.state('MD1AAA', 1), (False, R.R_NEVER))

    def test_heard_alone_never_counts(self):
        for _ in range(50):
            self.rp.seen('MD1AAA', 1)
        self.assertEqual(self.rp.state('MD1AAA', 1), (False, R.R_NO_ANSWER))

    def test_each_kind_proves(self):
        for n, kind in enumerate(R.KINDS):
            self.rp.proof(f'MD{n}BBB', 1, kind)
            self.assertEqual(self.rp.state(f'MD{n}BBB', 1), (True, ''), kind)

    def test_unknown_kind_refused(self):
        with self.assertRaises(ValueError):
            self.rp.proof('MD1AAA', 1, 'heard')

    def test_runs_out_after_lost_s(self):
        self.rp.proof('MD1AAA', 1, 'nodes')
        self.clock.t += 600
        self.assertTrue(self.rp.state('MD1AAA', 1)[0])
        self.clock.t += 1
        self.assertEqual(self.rp.state('MD1AAA', 1), (False, R.R_EXPIRED))
        self.rp.proof('MD1AAA', 1, 'l2')
        self.assertTrue(self.rp.state('MD1AAA', 1)[0])

    def test_per_port_and_case(self):
        self.rp.proof('md1aaa', 1, 'l2')
        self.assertTrue(self.rp.state('MD1AAA', 1)[0])
        self.assertFalse(self.rp.state('MD1AAA', 2)[0])

    def test_lost_s_changeable(self):
        self.rp.proof('MD1AAA', 1, 'l2')
        self.clock.t += 120
        self.rp.lost_s = 60
        self.assertEqual(self.rp.state('MD1AAA', 1), (False, R.R_EXPIRED))

    def test_entries_bounded(self):
        rp = R.ReachProof(clock=self.clock, entries_max=10)
        rp.proof('MD9KEP', 1, 'l2')
        for n in range(30):
            self.clock.t += 1
            rp.seen(f'MD{n}STR', 1)
        self.assertLessEqual(len(rp.snapshot()), 10)

    def test_snapshot(self):
        self.rp.proof('MD1AAA', 1, 'nodes')
        self.rp.seen('MD2BBB', 3)
        snap = {s['call']: s for s in self.rp.snapshot()}
        self.assertTrue(snap['MD1AAA']['ok'])
        self.assertEqual(snap['MD1AAA']['kind'], 'nodes')
        self.assertEqual(snap['MD2BBB']['reason'], R.R_NO_ANSWER)

    def test_forget(self):
        self.rp.proof('MD1AAA', 1, 'l2')
        self.rp.forget('MD1AAA', 1)
        self.assertEqual(self.rp.state('MD1AAA', 1), (False, R.R_NEVER))


class TestFrames(unittest.TestCase):
    def test_proof_frames_only_to_us(self):
        for flag in R.PROOF_FLAGS:
            self.assertTrue(R.is_proof_frame(flag, True), flag)
            self.assertFalse(R.is_proof_frame(flag, False), flag)
        for flag in ('UI', 'SABM', 'DISC', 'FRMR', 'XID', 'TEST'):
            self.assertFalse(R.is_proof_frame(flag, True), flag)

    def test_path(self):
        self.assertTrue(R.path_ok((), []))
        self.assertFalse(R.path_ok((), [('MD1DIG', True)]), 'repeated by a digi: not the direct link')
        self.assertTrue(R.path_ok(('MD1DIG', 'MD2DIG'), [('MD2DIG', True), ('MD1DIG', True)]))
        self.assertFalse(R.path_ok(('MD1DIG', 'MD2DIG'), [('MD2DIG', True), ('MD1DIG', False)]))
        self.assertFalse(R.path_ok(('MD1DIG',), []))

    def test_dama_slave_shares_the_rule(self):
        self.assertIs(dama_slave.PROOF_FLAGS, R.PROOF_FLAGS)
        self.assertIs(dama_slave.is_proof_frame, R.is_proof_frame)



class TestDistance(unittest.TestCase):
    """ PRIO 46 (KOORDINATION>PRP-126): one distance rule for the autorouting and the DAMA slave """
    def test_reason(self):
        self.assertEqual(R.distance_reason(None, 0, True), '')
        self.assertEqual(R.distance_reason(None, 100, False), 'distance unknown')
        self.assertEqual(R.distance_reason(400.0, 0, False), '')            # 0 = no limit
        self.assertEqual(R.distance_reason(400.0, 100, True), 'too far')
        self.assertEqual(R.distance_reason(80.0, 100, False), '')

    def test_km(self):
        self.assertIsNone(R.distance_km('', 'JO40'))
        self.assertIsNone(R.distance_km('JO62', ''))
        self.assertGreater(R.distance_km('JO62QM', 'JO40HC'), 100)

    def test_autorouting_uses_the_block(self):
        from core.routing import auto_route
        self.assertIs(auto_route.distance_km, R.distance_km)
        self.assertIs(auto_route._default_locate, R.default_locate)


class TestDamaDistance(unittest.TestCase):
    """ criterion 3 of the DAMA slave: off by default (no lookup at all), else the rule of the block """
    def setUp(self):
        self.clock = Clock()
        self.asked = []

    def slave(self, km_loc=('JO62QM', 'JO40HC'), **cfg):
        def locate(call):
            self.asked.append(call)
            return km_loc
        cfg = dict(dict(dama_slave_mode='fixed', dama_masters=['MD9DIG']), **cfg)
        slave = dama_slave.DamaSlave(cfg, own_calls=('MD1AAA',), clock=self.clock, locate=locate)
        frames = [dict(from_call_str='MD9DIG', to_call_str='MD1AAA', ctl_flag='UA', ctl_cmd=False, dama=True)]
        frames += [dict(from_call_str='MD9DIG', to_call_str='MD7XYZ', ctl_flag='UI', ctl_cmd=True, dama=True)] * 3
        for frame in frames:
            self.clock.t += 5
            slave.rx_frame(frame)
        return slave

    def reason(self, slave):
        return slave.snapshot()['heard'][0]['reason']

    def test_default_no_rule_no_lookup(self):
        slave = self.slave()
        self.assertEqual(slave.master(), 'MD9DIG')
        self.assertEqual(self.asked, [])
        cfg = dama_slave.normalize_dama_slave_cfg({})
        self.assertEqual((cfg['dama_max_km'], cfg['dama_unknown_ok']), (0, True))

    def test_too_far(self):
        slave = self.slave(dama_max_km=100)
        self.assertIsNone(slave.master())
        self.assertEqual(self.reason(slave), 'too far')
        self.assertEqual(self.asked, ['MD9DIG'])        # looked up once per master

    def test_near_enough(self):
        self.assertEqual(self.slave(dama_max_km=5000).master(), 'MD9DIG')

    def test_unknown(self):
        self.assertEqual(self.slave(km_loc=('', ''), dama_max_km=100).master(), 'MD9DIG')
        slave = self.slave(km_loc=('', ''), dama_unknown_ok=False)
        self.assertIsNone(slave.master())
        self.assertEqual(self.reason(slave), 'distance unknown')

    def test_bad_values(self):
        cfg = dama_slave.normalize_dama_slave_cfg(dict(dama_max_km=-5, dama_unknown_ok='no'))
        self.assertEqual((cfg['dama_max_km'], cfg['dama_unknown_ok']), (0, True))
        self.assertEqual(dama_slave.normalize_dama_slave_cfg(dict(dama_max_km=99999))['dama_max_km'], 20000)

    def test_from_port_keys(self):
        cfg = dama_slave.dama_cfg_from_port(dict(parm_dama_max_km=50, parm_dama_unknown_ok=False))
        self.assertEqual((cfg['dama_max_km'], cfg['dama_unknown_ok']), (50, False))
        self.assertEqual(dama_slave.dama_cfg_from_port({})['dama_max_km'], 0)       # an old port config


if __name__ == '__main__':
    unittest.main()
