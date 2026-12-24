"""
PRP appendix C on the radio channel model: directed transfers with loss and foreign traffic (T2, T3, T4);
split from test_proto_funk_prp_obj.py by run time.
"""
import math
import unittest

from tests.funk_prp import FunkPrp
from tests.prp_funk_obj_util import of, data_of, pieces_of, _Base, PSIZE, MODE_LIMITS


class TestDirectedLossOnAir(_Base):
    """ C.5, C.7: one sender, one receiver, signed """

    def test_t2_ten_percent_loss(self):
        for seed in (1, 2, 3):
            with self.subTest(seed=seed), FunkPrp(['A', 'B'], loss=0.10, seed=seed) as net:
                self.done = []
                net.key('A', 'B')
                data = data_of(10 * 1024, seed)
                self.send(net, data)
                self.assertTrue(net.run_until(lambda: self.done, 3 * 3600))
                self.assertTrue(self.done[0][0], self.done)
                self.assertEqual([h[3] for h in self.handed_to(net, 'B')], [data])
                pieces = pieces_of(net, 'A')
                n = math.ceil(len(data) / PSIZE)
                self.assertLessEqual(max(p.round for p in pieces), 3)
                self.assertLessEqual(len(pieces), 1.3 * n, len(pieces))

    def test_t3_thirty_percent_loss_ends(self):
        for seed in (1, 2, 3):
            with self.subTest(seed=seed), FunkPrp(['A', 'B'], loss=0.30, seed=seed) as net:
                self.done = []
                net.key('A', 'B')
                data = data_of(10 * 1024, seed)
                self.send(net, data)
                self.assertTrue(net.run_until(lambda: self.done, 6 * 3600), 'the sender ends')
                got = [h[3] for h in self.handed_to(net, 'B')]
                if self.done[0][0]:
                    self.assertEqual(got, [data])
                else:
                    self.assertEqual(got, [])
                pieces = pieces_of(net, 'A')
                self.assertLessEqual(max(p.round for p in pieces), 6, 'rounds_max')
                before = len(net.frames('A'))
                net.run_for(1800)
                after = net.frames('A')[before:]
                self.assertFalse([1 for _t, _s, f in after
                                  if of.frame_opt(bytes(f.payload)) == of.OPT_PIECE], 'no endless traffic')

    def test_t4_quiet_rule_with_foreign_traffic(self):
        with FunkPrp(['A', 'B'], loss=0.02, fremd='zeitplan', seed=4) as net:
            net.key('A', 'B')
            data = data_of(10 * 1024, 4)
            self.send(net, data)
            self.assertTrue(net.run_until(lambda: self.done, 6 * 3600))
            quiet, _burst = MODE_LIMITS['normal']
            # the result the sender reports is checked in T1 (PRP-C1)
            # no own frame is released while quiet_for < quiet time (B.6), except within its own burst
            starts = {}
            for t, st, _to, _v, _info, q in net.released:
                starts.setdefault((st, round(t, 2)), q)
            bad = [(st, t, q) for (st, t), q in starts.items() if st == 'A' and q < quiet]
            self.assertEqual(bad, [], 'released while the channel was not quiet')
            self.assertGreater(net.medium.stats['kollision'] + net.medium.stats['rauschen'], 0)
            self.assertEqual([h[3] for h in self.handed_to(net, 'B')], [data])


if __name__ == '__main__':
    unittest.main()
