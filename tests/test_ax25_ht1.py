"""AX-HT1 (R42): two stations that do not hear each other (hidden behind a digi) and start sending in the same
moment stayed in step: both answered the same repeat of the digi at once and collided there, polls included (node
e2e model, PoPT digi in L2 mode: 5 of 8 seeds hung 600 s). The T1 of retries (n2 >= 1) now gets a random addition
(port parameter parm_T1_jitter, percent, factory 25; decision DEV-Plan-Protokoll R42: the first T1 stays). Calls
MD<n>xxx, invented."""
import random
import unittest

from node_e2e_sim import NodeSim
from test_ax25_node_e2e_sim import DATA_A, DATA_C

from ax25.ax25_l3.ax25Connection import t1_jitter, T1_JITTER_PCT_DEFAULT


def _both_at_once(seed, jitter=None):
    with NodeSim(mode='l2', seed=seed) as sim:
        assert sim.run_until(lambda: sim.a_up() and sim.c_up(), max_s=60)
        if jitter is not None:
            for c in (sim.a, sim.c):
                c._parm_T1_jitter = jitter
        sim.a.tx_raw += DATA_A
        sim.c.tx_raw += DATA_C
        t0 = sim.clock.now
        ok = sim.run_until(lambda: len(sim.c.rx_data) >= len(DATA_A) and len(sim.a.rx_data) >= len(DATA_C),
                           max_s=600)
        return ok, sim.clock.now - t0, bytes(sim.c.rx_data) == DATA_A and bytes(sim.a.rx_data) == DATA_C


class TestHiddenStationsLeaveStep(unittest.TestCase):
    def test_all_seeds_get_through(self):
        for seed in range(1, 9):
            with self.subTest(seed=seed):
                ok, took, same = _both_at_once(seed)
                self.assertTrue(ok, f'seed {seed}: hung {took:.0f} s')
                self.assertTrue(same)

    def test_without_jitter_the_old_lock_step(self):
        """ counter-check: parm_T1_jitter 0 is today's behaviour, the hidden stations hang """
        hung = [seed for seed in range(1, 9) if not _both_at_once(seed, jitter=0.0)[0]]
        self.assertGreaterEqual(len(hung), 3)


class TestParameter(unittest.TestCase):
    def test_limits_and_default(self):
        self.assertEqual(t1_jitter({}), T1_JITTER_PCT_DEFAULT / 100)
        self.assertEqual(t1_jitter({'parm_T1_jitter': 0}), 0.0)
        self.assertEqual(t1_jitter({'parm_T1_jitter': 80}), 0.8)
        self.assertEqual(t1_jitter({'parm_T1_jitter': 180}), 1.0)
        self.assertEqual(t1_jitter({'parm_T1_jitter': -3}), 0.0)
        self.assertEqual(t1_jitter({'parm_T1_jitter': 'x'}), T1_JITTER_PCT_DEFAULT / 100)

    def test_draw_within_limit_and_repeatable(self):
        from ax25.ax25_l3.ax25Connection import AX25Conn

        def draws(my, to):
            c = AX25Conn.__new__(AX25Conn)
            c.__dict__.update(my_call_str=my, to_call_str=to, _parm_T1_jitter=0.3)
            return [c._t1_jitter_draw() for _ in range(50)]
        a, a2, b = draws('MD1AAA', 'MD3CCC'), draws('MD1AAA', 'MD3CCC'), draws('MD3CCC', 'MD1AAA')
        self.assertEqual(a, a2)                         # the same link draws the same (simulations repeat)
        self.assertNotEqual(a, b)                       # the two ends of a link differ
        self.assertTrue(all(0.0 <= v <= 0.3 for v in a + b))
        self.assertGreater(max(a), 0.15)
        random.seed(1)                                  # the global generator is not used


class TestOnlyRetries(unittest.TestCase):
    """ Plan-Protokoll R42 a/c: the first T1 (n2 0) is unchanged; on retries T1 x (1 + U(0, J)); floor and EAX block
        still hold """

    def _conn(self, jitter=1.0, srtt_ms=1000, floor_s=3.0):
        from types import SimpleNamespace
        from ax25.ax25_l3.ax25Connection import AX25Conn
        c = AX25Conn.__new__(AX25Conn)
        c.__dict__.update(my_call_str='MD1AAA', to_call_str='MD3CCC', _parm_T1_jitter=jitter, _parm_T1_min=floor_s,
                          n2=0, IRTT=srtt_ms, tx_buf_unACK={}, tx_buf_ctl=[], tx_buf_2send=[], diag=None)
        c._get_rtt = lambda: srtt_ms
        c._eax_on_air = lambda: False
        c.own_port = SimpleNamespace(port_id=0)
        return c

    def _t1(self, c, n2):
        import ax25.ax25_l3.ax25Connection as mod
        c.n2 = n2
        now = mod.time.time()
        c.set_T1()
        return c.t1 - now

    def test_first_t1_unchanged(self):
        c = self._conn(srtt_ms=2000)
        self.assertEqual({round(self._t1(c, 0), 2) for _ in range(20)}, {6.0})

    def test_retries_get_the_random_part(self):
        c = self._conn(srtt_ms=2000)
        values = [self._t1(c, 1) for _ in range(40)]
        self.assertTrue(all(6.0 - 0.01 <= v <= 12.0 + 0.01 for v in values))
        self.assertGreater(max(values) - min(values), 2.0)

    def test_floor_holds(self):
        c = self._conn(srtt_ms=100, floor_s=3.0)       # 3 x SRTT 0.3 s, floor 3 s
        values = [self._t1(c, 1) for _ in range(40)]
        self.assertGreaterEqual(min(values), 3.0 - 0.01)

    def test_eax_block_holds(self):
        c = self._conn(srtt_ms=100, floor_s=0.5)
        c.tx_buf_unACK = {0: object()}
        c._eax_on_air = lambda: True
        c._t1_block_s = lambda: 20.0
        values = [self._t1(c, 1) for _ in range(10)]
        self.assertGreaterEqual(min(values), 20.0 - 0.01)

    def test_zero_is_off(self):
        c = self._conn(jitter=0.0, srtt_ms=2000)
        self.assertEqual({round(self._t1(c, 2), 2) for _ in range(10)}, {6.0})


if __name__ == '__main__':
    unittest.main()
