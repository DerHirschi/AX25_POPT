"""IGate dupe cache: bounded by time (W1), decisions unchanged."""
import unittest
from unittest import mock

from aprs_fakes import CfgStore, FakeHandler, aprs_cfg_patch, digi_cfg, igate_cfg, make_aprs_main


class TestIGateDupeCache(unittest.TestCase):

    def setUp(self):
        self._p = aprs_cfg_patch(CfgStore(digi=digi_cfg(digi_ports=[]), igate=igate_cfg(igate_dup_time=30)))
        self._p.__enter__()
        self.main, _ = make_aprs_main(FakeHandler())
        self.ig = self.main._i_gate

    def tearDown(self):
        self._p.__exit__(None, None, None)

    def dup(self, raw, t):
        with mock.patch('ax25aprs.aprs_igate.time.time', return_value=t):
            return self.ig._is_duplicate(raw)

    def test_cache_stays_bounded(self):
        for n in range(5000):
            self.dup(f'P{n}', 1000 + n * 0.1)      # 10 packets/s for 500 s
        self.assertLessEqual(len(self.ig._dupe_cache), 2 * 30 * 10 + 1)

    def test_decisions_unchanged(self):
        self.assertFalse(self.dup('A', 1000))
        self.assertTrue(self.dup('A', 1029))       # within dup time; a hit does not restart the timer
        self.assertFalse(self.dup('A', 1058))      # 58 s after the first one -> new entry
        self.assertTrue(self.dup('A', 1080))
        self.assertFalse(self.dup('A', 1100))
        for n in range(100):
            self.dup(f'X{n}', 1100 + n)            # purges run meanwhile
        self.assertFalse(self.dup('A', 1200))
        self.assertTrue(self.dup('A', 1201))


if __name__ == '__main__':
    unittest.main()
