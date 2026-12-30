"""Statistics > Routing (user find 31.12., KOORDINATION): a pseudo line 'routes' in the link list. The 'clear'
event 'routes via <call> dropped' (routing_db) was counted under its first word; the same pattern gave 'MD1AAA,'
for an AXIP lock of several calls and 'ip:port' for a release by address. Now link_of takes the call after
' via ' for 'clear' and gives '' for a text that does not start with one call; the readers (merge_hours,
links_in) leave such keys of older hour files out (the files are not rewritten). Synthetic calls only."""
import unittest

from core.routing import history as H
from core.routing import history_stats as HS


class TestLinkOf(unittest.TestCase):
    def test_clear_counts_at_its_link(self):
        self.assertEqual(H.link_of('clear', 'routes via MD1AAA dropped'), 'MD1AAA')
        self.assertEqual(H.link_of('clear', 'routes via MD1AAA-2 dropped'), 'MD1AAA-2')
        self.assertEqual(H.link_of('clear', 'routes dropped'), '')

    def test_other_link_kinds(self):
        self.assertEqual(H.link_of('link', 'MD1AAA port 1 up (in)'), 'MD1AAA')
        self.assertEqual(H.link_of('link', 'MD1AAA: N- link on demand'), 'MD1AAA')
        self.assertEqual(H.link_of('type', 'MD3CCC: TheNet -> FlexNet'), 'MD3CCC')
        self.assertEqual(H.link_of('route+', 'MD9DST via MD1AAA'), 'MD1AAA')

    def test_no_single_call_is_no_link(self):
        self.assertEqual(H.link_of('link', 'MD1AAA, MD2BBB port 1: locked, same AXIP address'), '')
        self.assertEqual(H.link_of('link', '192.0.2.1:10093 port 1: released by sysop'), '')

    def test_hour_counts_clear_at_the_link(self):
        hour = H.HourStats(0.0)
        kind, text = 'clear', 'routes via MD1AAA dropped'
        hour.count(kind, H.link_of(kind, text))
        self.assertEqual(hour.links, {'MD1AAA': {'clear': 1}})


class TestOldFiles(unittest.TestCase):
    OLD = [{'t': 3600.0, 'hour': '1970-01-01 01', 'counts': {'clear': 3, 'link': 2},
            'links': {'routes': {'clear': 3}, 'MD1AAA,': {'link': 1}, 'MD1AAA': {'link': 1}},
            'link_min': {'MD1AAA': [60, 60]}, 'rtt': {'MD1AAA': [100, 2, 60, 40]}},
           {'t': 3700.0, 'hour': '1970-01-01 01', 'counts': {'clear': 1},
            'links': {'routes': {'clear': 1}}}]

    def test_no_pseudo_line(self):
        merged = HS.merge_hours(self.OLD)
        self.assertEqual(len(merged), 1)
        self.assertEqual(merged[0]['links'], {'MD1AAA': {'link': 1}})
        self.assertEqual(merged[0]['counts']['clear'], 4)       # the counter of all links stays
        self.assertEqual(HS.links_in(self.OLD), ['MD1AAA'])
        self.assertEqual(HS.links_in(merged), ['MD1AAA'])
        self.assertEqual([r['link'] for r in HS.link_availability(merged)], ['MD1AAA'])

    def test_files_untouched(self):
        before = repr(self.OLD)
        HS.merge_hours(self.OLD)
        self.assertEqual(repr(self.OLD), before)


if __name__ == '__main__':
    unittest.main()
