""" Channel busy from Dire Wolf's DCD lines (TX_BESTAETIGUNG.md section 5c, P99 part B without GPIO). """
import unittest

from core.ext_process.tx_confirm import MAX_HOLD_S, TxConfirm


class ChannelBusy(unittest.TestCase):
    def setUp(self):
        self.now = 100.0
        self.tc = TxConfirm(channel=0, name='t', clock=lambda: self.now)

    def test_free_busy_free(self):
        self.assertIsNone(self.tc.channel_busy())
        self.tc.feed('DCD 0 = 1', 100.0)
        self.now = 102.5
        self.assertAlmostEqual(self.tc.channel_busy(), 2.5)
        self.tc.feed('DCD 0 = 0', 103.0)
        self.now = 104.0
        self.assertIsNone(self.tc.channel_busy())

    def test_start_kept_over_repeated_on_lines_and_holds(self):
        self.tc.feed('DCD 0 = 1', 100.0)
        self.tc.pop_confirms(101.0)                 # _hold() moves its own mark, not the start
        self.tc.feed('DCD 0 = 1', 102.0)
        self.assertAlmostEqual(self.tc.channel_busy(105.0), 5.0)

    def test_other_channel_and_ptt_lines_do_not_count(self):
        self.tc.feed('DCD 1 = 1', 100.0)
        self.tc.feed('PTT 0 = 1', 100.0)
        self.assertIsNone(self.tc.channel_busy(101.0))

    def test_stuck_dcd_not_trusted(self):
        self.tc.feed('DCD 0 = 1', 100.0)
        self.assertIsNotNone(self.tc.channel_busy(100.0 + MAX_HOLD_S))
        self.assertIsNone(self.tc.channel_busy(100.0 + MAX_HOLD_S + 0.1))

    def test_reset_and_switched_off(self):
        self.tc.feed('DCD 0 = 1', 100.0)
        self.tc.reset()
        self.assertIsNone(self.tc.channel_busy(101.0))
        self.tc.feed('DCD 0 = 1', 101.0)
        self.tc.enabled = False
        self.assertIsNone(self.tc.channel_busy(102.0))

    def test_text_from_the_air_is_no_dcd_line(self):
        self.tc.feed('[0.2] MD1ABC>MD1DEF:DCD 0 = 1', 100.0)
        self.tc.feed(' DCD 0 = 1 x', 100.0)
        self.assertIsNone(self.tc.channel_busy(101.0))


if __name__ == '__main__':
    unittest.main()
