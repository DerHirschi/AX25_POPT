"""
PLAN_PROTOKOLL P7a: DAMA slave - which master is ours (DEV-AX25 8.11.1/2, N14/N21). Model only, no port yet.
"""
import unittest

from ax25.ax25_ports.dama_slave import DamaSlave, normalize_dama_slave_cfg

OWN = ('MD1AAA', 'MD1AAA-2')


def conf(src, dst='MD7XYZ', flag='UI', cmd=True, pf=False, dama=True):
    out = dict(from_call_str=src, to_call_str=dst, ctl_flag=flag, ctl_cmd=cmd, ctl_pf=pf)
    if dama:
        out['dama'] = True
    return out


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


class TestCfg(unittest.TestCase):
    def test_normalize(self):
        cfg = normalize_dama_slave_cfg(dict(dama_slave_mode='AUTO', dama_masters='md9dig, MD8NOD-1 md9dig',
                                            dama_min_frames=0, dama_lost_s='x', dama_back_s=True))
        self.assertEqual((cfg['dama_slave_mode'], cfg['dama_masters'], cfg['dama_min_frames'], cfg['dama_lost_s'],
                          cfg['dama_back_s']), ('auto', ['MD9DIG', 'MD8NOD-1'], 1, 120.0, 300.0))
        self.assertEqual(normalize_dama_slave_cfg(None)['dama_slave_mode'], 'off')
        self.assertEqual(normalize_dama_slave_cfg(dict(dama_slave_mode='always'))['dama_slave_mode'], 'off')


class TestMasterChoice(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()

    def slave(self, mode='fixed', masters=('MD9DIG',), **kw):
        cfg = dict(dama_slave_mode=mode, dama_masters=list(masters))
        cfg.update(kw)
        return DamaSlave(cfg, own_calls=OWN, clock=self.clock)

    def feed(self, slave, *confs, step=5.0):
        res = []
        for c in confs:
            self.clock.now += step
            res.append(slave.rx_frame(c))
        return res

    def test_off_by_default(self):
        slave = DamaSlave(None, own_calls=OWN, clock=self.clock)
        self.feed(slave, conf('MD9DIG', 'MD1AAA', 'RR', pf=True), *[conf('MD9DIG')] * 5)
        self.assertIsNone(slave.master())

    def test_listening_alone_never_counts(self):
        """ over-reach: many DAMA frames of a master that never addressed us """
        slave = self.slave()
        self.feed(slave, *[conf('MD9DIG')] * 10)
        self.assertIsNone(slave.master())
        self.assertEqual(slave.snapshot()['heard'][0]['reason'], 'no answer to us')

    def test_taken_with_proof_and_activity(self):
        slave = self.slave()
        self.feed(slave, conf('MD9DIG', 'MD1AAA-2', 'UA', cmd=False, pf=True))      # answers our SABM
        self.assertIsNone(slave.master())                                           # 1 frame only
        self.feed(slave, conf('MD9DIG'), conf('MD9DIG'))
        self.assertEqual(slave.master(), 'MD9DIG')
        self.assertTrue(slave.active())

    def test_poll(self):
        slave = self.slave()
        self.feed(slave, conf('MD9DIG', 'MD1AAA', 'RR', pf=True), conf('MD9DIG'), conf('MD9DIG'))
        self.assertEqual(slave.master(), 'MD9DIG')
        self.assertEqual(self.feed(slave, conf('MD9DIG', 'MD1AAA', 'RR', cmd=True, pf=True),
                                   conf('MD9DIG', 'MD1AAA', 'RR', cmd=False, pf=True),
                                   conf('MD9DIG', 'MD7XYZ', 'RR', cmd=True, pf=True)), [True, False, False])
        self.assertEqual(slave.snapshot()['polls_rx'], 1)

    def test_without_dama_bit_nothing(self):
        slave = self.slave()
        self.feed(slave, *[conf('MD9DIG', 'MD1AAA', 'RR', pf=True, dama=False)] * 5)
        self.assertEqual(slave.snapshot()['heard'], [])

    def test_fixed_rejects_unknown_auto_takes(self):
        frames = [conf('MD5FAR', 'MD1AAA', 'I'), conf('MD5FAR'), conf('MD5FAR')]
        fixed = self.slave()
        self.feed(fixed, *frames)
        self.assertIsNone(fixed.master())
        self.assertEqual(fixed.snapshot()['heard'][0]['reason'], 'not in the master list')
        auto = self.slave('auto')
        self.feed(auto, *frames)
        self.assertEqual(auto.master(), 'MD5FAR')

    def test_loss_and_next_master(self):
        slave = self.slave(masters=('MD9DIG', 'MD8NOD'))
        self.feed(slave, conf('MD9DIG', 'MD1AAA', 'RR'), conf('MD9DIG'), conf('MD9DIG'),
                  conf('MD8NOD', 'MD1AAA', 'RR'), conf('MD8NOD'), conf('MD8NOD'))
        self.assertEqual(slave.master(), 'MD9DIG')
        for _ in range(30):                                     # MD9DIG silent for 150 s, MD8NOD goes on
            self.feed(slave, conf('MD8NOD', 'MD1AAA', 'RR'))
        self.assertEqual(slave.master(), 'MD8NOD')
        self.clock.now += 200                                   # all silent -> CSMA
        self.assertIsNone(slave.master())

    def test_hysteresis_back_to_preferred(self):
        slave = self.slave(masters=('MD9DIG', 'MD8NOD'), dama_back_s=60)
        for _ in range(3):
            self.feed(slave, conf('MD8NOD', 'MD1AAA', 'RR'))
        self.assertEqual(slave.master(), 'MD8NOD')
        for i in range(20):                                     # the preferred one comes (back)
            self.feed(slave, conf('MD9DIG', 'MD1AAA', 'RR'), conf('MD8NOD', 'MD1AAA', 'RR'), step=2.5)
            if i < 10:
                self.assertEqual(slave.master(), 'MD8NOD', i)   # < 60 s met: stay
        self.assertEqual(slave.master(), 'MD9DIG')
        self.assertEqual([e[2] for e in slave.events], ['MD8NOD', 'MD9DIG'])

    def test_candidates_bounded(self):
        slave = self.slave('auto')
        self.feed(slave, *[conf(f'MD{i % 10}X{i:02d}') for i in range(80)], step=0.1)
        self.assertLessEqual(len(slave.snapshot()['heard']), 50)


if __name__ == '__main__':
    unittest.main()
