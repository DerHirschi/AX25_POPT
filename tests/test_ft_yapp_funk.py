"""
FT-F2 (TESTWACHE 22.12.): YAPP through the digi on the channel model funk_cb_2212 (tests/funk_sim.py).

Since R41b L2 polls first after T1 and repeats only after the final; over the lossy digi path the receiver then
gets no I frame for up to ~120 s while the sender's L2 polls and repeats (frames of the peer at least every
~26 s). The YAPP receiver counted only its own packets and aborted on Tc (120 s), a partial file stayed.
Now L2 frames of the peer (ax25Connection.rx_frame_count) and our unacknowledged frames hold Tc.

Seeds of the long run (12 seeds each, zeitplan and Poisson foreign traffic) that broke off without the fix:
zeitplan 10 (1000 of 6000 byte), Poisson 4 (375 of 6000 byte). Both seeds arrive complete with the fix.
"""
import unittest

from tests.test_proto_funk_cb import run_ft


class TestYappOverTheDigi(unittest.TestCase):
    def test_long_run_seeds_arrive_without_error(self):
        for fremd, seed in (('zeitplan', 10), ('poisson', 4)):
            with self.subTest(fremd=fremd, seed=seed):
                res = run_ft('Yapp', 'digi', fremd, seed, n=6000)
                self.assertEqual({k: d for k, (ok, d) in res.ok.items() if not ok}, {})


class TestDidaditOverTheDigi(unittest.TestCase):
    """ the same gap for DIDADIT (long run r41 50cfae9d, 36 runs): digi 8/10/11 and versteckt/Poisson 7 broke off in
        RECV in the 3rd block, 4096 of 6000 byte; L2 frames of the peer now hold the DIDADIT timer too """
    def test_long_run_seeds_arrive(self):
        for hoeren, fremd, seed in (('digi', 'zeitplan', 8), ('digi', 'zeitplan', 11), ('versteckt', 'poisson', 7)):
            with self.subTest(hoeren=hoeren, fremd=fremd, seed=seed):
                res = run_ft('DIDADIT', hoeren, fremd, seed, n=6000)
                self.assertEqual({k: d for k, (ok, d) in res.ok.items() if not ok}, {})


if __name__ == '__main__':
    unittest.main()
