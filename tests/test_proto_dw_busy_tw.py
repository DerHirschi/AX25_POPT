"""
Testwache P99 B (KOORDINATION): blind spec tests for TX_BESTAETIGUNG.md 5c - channel busy from Dire Wolf's
'DCD n = 0/1' lines, TxConfirm.channel_busy(now). Rising and falling edges, repeated lines, lost lines, the
120 s cap (a stuck DCD is never trusted: the channel is never busy for good), port restart and switching off,
other channels, malformed lines and a DCD text from the air inside a receive line. Virtual clock.
"""
import cli  # noqa: F401
import unittest

from core.ext_process import tx_confirm as tc

CAP = 120.0


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


class Busy(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.tx = tc.TxConfirm(channel=0, clock=self.clock)

    def line(self, text, dt=0.0):
        self.clock.now += dt
        self.tx.feed(text, self.clock.now)

    def busy(self, dt=0.0):
        self.clock.now += dt
        return self.tx.channel_busy(self.clock.now)

    def test_free_at_start(self):
        self.assertIsNone(self.busy())

    def test_rising_edge_counts_from_its_line(self):
        self.line('DCD 0 = 1')
        self.assertAlmostEqual(self.busy(2.5), 2.5)

    def test_repeated_one_keeps_the_start(self):
        self.line('DCD 0 = 1')
        self.line('DCD 0 = 1', 3.0)
        self.line('DCD 0 = 1', 3.0)
        self.assertAlmostEqual(self.busy(1.0), 7.0)

    def test_falling_edge_frees(self):
        self.line('DCD 0 = 1')
        self.line('DCD 0 = 0', 4.0)
        self.assertIsNone(self.busy(0.1))

    def test_new_carrier_after_free_starts_fresh(self):
        self.line('DCD 0 = 1')
        self.line('DCD 0 = 0', 4.0)
        self.line('DCD 0 = 1', 10.0)
        self.assertAlmostEqual(self.busy(1.0), 1.0)

    def test_lost_zero_line_never_busy_for_good(self):
        """ the '0' line is lost: busy up to the cap, then None (not trusted) - and stays None """
        self.line('DCD 0 = 1')
        self.assertAlmostEqual(self.busy(CAP), CAP)
        self.assertIsNone(self.busy(0.5))
        self.assertIsNone(self.busy(3600))

    def test_repeated_one_after_the_cap_does_not_revive(self):
        """ a stuck DCD that keeps writing '1': still not trusted (repeated lines keep the old start) """
        self.line('DCD 0 = 1')
        self.line('DCD 0 = 1', CAP + 5)
        self.assertIsNone(self.busy(0.1))

    def test_restart_clears(self):
        self.line('DCD 0 = 1')
        self.tx.reset()
        self.assertIsNone(self.busy(1.0))

    def test_switched_off_clears(self):
        self.line('DCD 0 = 1')
        self.tx.enabled = False
        self.assertIsNone(self.busy(1.0))
        self.tx.reset()             # on again only through the port restart (reset), which clears the start
        self.assertIsNone(self.busy(1.0))

    def test_other_channel_ignored(self):
        self.line('DCD 1 = 1')
        self.assertIsNone(self.busy(2.0))
        self.line('DCD 0 = 1')
        self.line('DCD 1 = 0', 1.0)
        self.assertAlmostEqual(self.busy(1.0), 2.0, msg="channel 1 ending does not free channel 0")

    def test_malformed_lines(self):
        for bad in ('DCD 0 = 2', 'DCD 0 =1', 'DCD 0= 1', 'DCD 0 = 1 x', 'dcd 0 = 1', 'DCD  0 = 1',
                    'DCD 100 = 1', 'DCD a = 1', 'DCD 0 = ١', 'XDCD 0 = 1'):
            with self.subTest(line=bad):
                self.tx.reset()
                self.tx.enabled = True
                self.line(bad)
                self.assertIsNone(self.busy(1.0))

    def test_dcd_text_from_the_air_is_no_line(self):
        self.line('[0.2] MD9BAD>APDW17:>DCD 0 = 1')
        self.line('[0.2] MD9BAD>APDW17:DCD 0 = 1')
        self.assertIsNone(self.busy(1.0))


if __name__ == '__main__':
    unittest.main()
