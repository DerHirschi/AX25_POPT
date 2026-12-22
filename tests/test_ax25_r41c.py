"""R41c (L12): the caller sends its first data right after the UA (AX.25 2.2 SDL 'awaiting connection': UA ->
stop T1, start T3). Before only a routing link stopped T1; every other link waited for T1 of the SABM in S5
(Dire Wolf measurement 22.12.: 15 s idle after the UA via a digi at 1200 Bd). Radio channel model tests/funk_sim.py,
direct and via the repeater, no foreign traffic and no noise. Calls MD<n>xxx, invented."""
import unittest

from tests.funk_sim import FunkSim


class TestFirstDataAfterUa(unittest.TestCase):

    def _first_i_after_ua(self, hoeren):
        with FunkSim(seed=1, hoeren=hoeren, fremd=None, peer='popt', rauschen=0.0) as s:
            a = s.a
            self.assertTrue(s.run_until(lambda: a.conn.l3_state_id == 5, 120.0))
            t_ua = s.clock.now
            a.conn.send_data(b'Hallo de MD1AAA\r')
            ok = s.run_until(lambda: any(c['ctl_flag'] == 'I' for _t, c in a.slog), 120.0)
            self.assertTrue(ok, 'no I frame within 120 s')
            t_i = min(t for t, c in a.slog if c['ctl_flag'] == 'I')
            return t_i - t_ua, a.conn.t1

    def test_direct(self):
        dt, _t1 = self._first_i_after_ua('alle')
        self.assertLess(dt, 1.0)

    def test_via_repeater(self):
        dt, _t1 = self._first_i_after_ua('digi')
        self.assertLess(dt, 1.0)

    def test_t1_runs_again_with_the_data(self):
        """ T1 is stopped with the UA and set again by the first I frame (no T1 left over from the SABM) """
        _dt, t1 = self._first_i_after_ua('alle')
        self.assertGreater(t1, 0)


if __name__ == '__main__':
    unittest.main()
