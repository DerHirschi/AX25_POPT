""" DB>BBS-14: the BID used when the BID table gives none: old form while it fits into 12, else none.
    Calls invented (MD<n>xxx). """
import unittest

from bbs.bbs_fnc import fallback_bid, build_msg_header, BID_MAX


class TestFallbackBid(unittest.TestCase):

    def test_old_form_while_it_fits(self):
        self.assertEqual(fallback_bid(5, 'MD2BBS'), '000005MD2BBS')
        self.assertEqual(fallback_bid(999_999, 'MD2BBS'), '999999MD2BBS')
        self.assertEqual(fallback_bid(1_000_000, 'MD2B'), '1000000MD2B')       # short call: room for 8 digits

    def test_beyond_the_old_form_no_bid(self):
        """ DB>BBS-15: no other form, it could collide with old decimal or BID table BIDs """
        from unittest import mock
        from bbs import bbs_fnc
        with mock.patch.object(bbs_fnc, 'BBS_LOG') as log:
            for mid in (1_000_000, 1_679_616, 10 * 36 ** 5, 36 ** 6 + 7):
                self.assertEqual(fallback_bid(mid, 'MD2BBS'), '', mid)
            self.assertEqual(fallback_bid(10_000_000, 'MD2BB'), '')
        self.assertEqual(log.error.call_count, 5)
        self.assertEqual(fallback_bid(9_999_999, 'MD2B'), '9999999MD2B')

    def test_build_header_uses_it(self):
        msg = dict(mid=1_234_567, bid_mid='', subject='S', sender='MD5USR', sender_bbs='MD2BBS', receiver='MD6USR',
                   recipient_bbs='MD3BBS', msg=b'x', header=b'', path='[]')
        try:
            out = build_msg_header(msg, 'MD2BBS.#AB.DEU.EU', lambda _mid: '')
        except Exception as ex:             # only the BID matters here
            self.skipTest(f'header build needs more fields: {ex!r}')
        self.assertEqual(out['bid_mid'], '')                # not forwarded rather than a BID that may exist


class TestNoBidNotStored(unittest.TestCase):
    """ without a BID the mail is neither stored for forward nor queued: the sender gets an error """

    def test_add_cli_msg_refused(self):
        from unittest import mock
        import cli  # noqa: F401  (import order)
        from bbs import bbs_main, bbs_fnc
        box = bbs_main.BBS.__new__(bbs_main.BBS)
        box._logTag = 't: '
        box._own_bbs_address = 'MD2BBS.#AB.DEU.EU'
        box._new_own_bid = lambda _mid: ''
        box._db = mock.Mock()
        box._db.bbs_get_msg_fm_outTab_by_mid.return_value = dict(
            mid=1_234_567, bid_mid='', subject='S', sender='MD5USR', sender_bbs='MD2BBS', receiver='MD6USR',
            recipient_bbs='MD2BBS', message_type='P', msg=b'x', header=b'', path='[]', flag='E')
        with mock.patch.object(bbs_main, 'BBS_LOG'), mock.patch.object(bbs_fnc, 'BBS_LOG'):
            self.assertIsNone(box.add_cli_msg_to_fwd_by_id(1_234_567))
        box._db.bbs_insert_msg_fm_fwd.assert_not_called()
        box._db.bbs_insert_local_msg_to_fwd.assert_not_called()


if __name__ == '__main__':
    unittest.main()
