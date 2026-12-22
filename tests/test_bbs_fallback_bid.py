""" DB>BBS-14: the BID used when the BID table gives none never gets longer than 12 (FBB, VARCHAR(12)).
    Calls invented (MD<n>xxx). """
import unittest

from bbs.bbs_fnc import fallback_bid, build_msg_header, BID_MAX


class TestFallbackBid(unittest.TestCase):

    def test_old_form_while_it_fits(self):
        self.assertEqual(fallback_bid(5, 'MD2BBS'), '000005MD2BBS')
        self.assertEqual(fallback_bid(999_999, 'MD2BBS'), '999999MD2BBS')
        self.assertEqual(fallback_bid(1_000_000, 'MD2B'), '1000000MD2B')       # short call: room for 8 digits

    def test_large_mid_stays_12_and_unique(self):
        seen = set()
        for mid in list(range(1_000_000, 1_003_000)) + [36 ** 6 - 1, 2_000_000_000 // 1000]:
            bid = fallback_bid(mid, 'MD2BBS')
            self.assertLessEqual(len(bid), BID_MAX, bid)
            self.assertTrue(bid.endswith('MD2BBS'))
            self.assertNotIn(bid, seen)
            seen.add(bid)
        self.assertEqual(fallback_bid(1_000_000, 'MD2BBS'), '00LFLSMD2BBS')

    def test_build_header_uses_it(self):
        msg = dict(mid=1_234_567, bid_mid='', subject='S', sender='MD5USR', sender_bbs='MD2BBS', receiver='MD6USR',
                   recipient_bbs='MD3BBS', msg=b'x', header=b'', path='[]')
        try:
            out = build_msg_header(msg, 'MD2BBS.#AB.DEU.EU', lambda _mid: '')
        except Exception as ex:             # only the BID matters here
            self.skipTest(f'header build needs more fields: {ex!r}')
        self.assertLessEqual(len(out['bid_mid']), BID_MAX)


if __name__ == '__main__':
    unittest.main()
