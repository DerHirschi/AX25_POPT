"""
Testwache R75 hunt: the weekly status report and the size guard of POPT-STATUS/1 against bbs_netx.md 2.4 and
popt_status_block.txt (PRIO 129 b/e, A3): the ISO week at the turn of the year (BID PW<ISO year><week><call>, 12
characters), the week Monday 00:00 to Monday 00:00, due from Monday 03:00 and caught up later in the week, the
120-line limit on its own (not only the 4 KB), the footer naming the distributor (N5). Calls MD<n>xxx.
"""
import unittest
from datetime import datetime

import cli  # noqa: F401
from core.notify import status_block as sb
from core.notify import status_report as sr
from test_core_notify_status_weekly_r75 import NOW, worst


class IsoWeekAtTheTurnOfTheYear(unittest.TestCase):
    def test_week_53_reported_in_january(self):
        """ Monday 2027-01-04 03:00: the week before is 2026-W53 (28.12.2026 - 03.01.2027) """
        period = sr.prev_period(datetime(2027, 1, 4, 3, 0), weekly=True)
        self.assertEqual(period, (2026, 53, sr.WEEK))
        self.assertEqual(sr.period_text(period), '2026-W53')
        self.assertEqual(sr.bid('MD1BBS-7', period), 'PW2653MD1BBS')
        start, end = sr.period_range(period)
        self.assertEqual(datetime.fromtimestamp(start), datetime(2026, 12, 28))
        self.assertEqual(datetime.fromtimestamp(end), datetime(2027, 1, 4))

    def test_first_week_starts_in_the_old_year(self):
        """ 2026-W01 is 29.12.2025 - 04.01.2026: ISO year 26 in the BID, not the calendar year of its Monday """
        period = sr.prev_period(datetime(2026, 1, 5, 9, 0), weekly=True)
        self.assertEqual(period, (2026, 1, sr.WEEK))
        self.assertEqual(sr.bid('MD1BBS', period), 'PW2601MD1BBS')
        self.assertEqual(datetime.fromtimestamp(sr.period_range(period)[0]), datetime(2025, 12, 29))

    def test_bid_at_most_12_and_monthly_unchanged(self):
        for call in ('MD1ABC', 'MD1ABC-15', 'md1ab'):
            with self.subTest(call=call):
                self.assertLessEqual(len(sr.bid(call, (2026, 52, sr.WEEK))), 12)
        self.assertEqual(sr.bid('MD1BBS', (2026, 11)), 'PS2611MD1BBS')

    def test_due_from_monday_three_and_caught_up(self):
        self.assertFalse(sr.is_due_time(datetime(2026, 12, 28, 2, 59), weekly=True))
        self.assertTrue(sr.is_due_time(datetime(2026, 12, 28, 3, 0), weekly=True))
        tuesday = datetime(2026, 12, 29, 10, 0)            # PoPT was off on Monday
        self.assertTrue(sr.is_due_time(tuesday, weekly=True))
        self.assertEqual(sr.prev_period(tuesday, weekly=True), (2026, 52, sr.WEEK))


class LineLimitAlone(unittest.TestCase):
    def test_line_limit_drops_fr_first(self):
        """ the 120 lines count on their own (old readers: 'line count'), fr rows go first """
        orig = sb.BLOCK_LINES_MAX
        try:
            full = sb.build_block(worst(), NOW).split('\n')
            sb.BLOCK_LINES_MAX = len(full) - 2 - 3          # three body lines too many
            text = sb.build_block(worst(), NOW)
            body = text.split('\n')[1:-1]
            self.assertLessEqual(len(body), sb.BLOCK_LINES_MAX)
            keys = [ln.split('=')[0] for ln in body]
            self.assertIn('fr.13', keys)
            self.assertNotIn('fr.14', keys)
            self.assertIn('nr.rt.20', keys)
            self.assertEqual(sb.parse_block(text)[0], 'ok')
        finally:
            sb.BLOCK_LINES_MAX = orig

    def test_every_line_whole(self):
        """ no fr row cut at 64 characters: a region of 30 characters with a via call stays whole """
        data = worst(fwd_routes=[('#ABCDEFGHIJKLMNO.DEU.EU.WWWWWW', 'R', 'MD3BBS', 99, 99999)])
        text = sb.build_block(data, NOW)
        _status, values = sb.parse_block(text)
        self.assertEqual(values['fr.1'], '#ABCDEFGHIJKLMNO.DEU.EU.WWWWWW,R,MD3BBS,99,99999')


class FooterNamesTheDistributor(unittest.TestCase):
    def test_footer(self):
        """ N5: with a distributor the footer says where the bulletin goes, without one: local """
        _s, local = sr.render(worst(), 'EN', now=NOW)
        self.assertIn('Local bulletin, not forwarded.', local)
        _s, net = sr.render(worst(dist='DEU'), 'EN', now=NOW)
        self.assertIn('DEU', net.split(sb.BEGIN)[0].rsplit('-' * 10, 1)[-1])
        self.assertNotIn('not forwarded', net)


if __name__ == '__main__':
    unittest.main()
