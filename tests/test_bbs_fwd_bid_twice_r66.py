"""R66 BBS hunt (c), BID duplicates in the forward:
- the BIDs being received (insert/delete_incoming_fwd_bid) were compared as sent: two partners offering
  '12_MD2BBS' and '12_md2bbs' at the same time both got '+' and the mail was stored twice. Now upper case, as the
  BID table.
- the store did not look again: a mail accepted ('+') minutes before and known by now (another session, the
  passive forward) was stored a second time. Now it is checked before the insert, the copy is dropped.
Real BBSConnection (test_bbs_fwd_w0rli_flow). Invented calls only (MD<n>xxx)."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import unittest

from bbs.bbs_main import BBS
from test_bbs_fwd_w0rli_flow import Box, FlowEnv, mail_text, take

GREETING = b'[FBB-7.0.10-FHM$]\rMD2BBS BBS>\r'
BID = '12_MD2BBS'
FB = f'FB P MD4ABC MD2BBS MD3USR {BID} 120\r'.encode()


class TestIncomingCase(unittest.TestCase):
    def box(self):
        box = BBS.__new__(BBS)
        box._incoming_fwd_bids = []
        return box

    def test_other_case_is_the_same_bid(self):
        box = self.box()
        self.assertTrue(box.insert_incoming_fwd_bid('12_MD2BBS'))
        self.assertFalse(box.insert_incoming_fwd_bid('12_md2bbs'))      # was True: both '+', stored twice
        self.assertFalse(box.insert_incoming_fwd_bid(' 12_MD2BBS '))
        self.assertTrue(box.is_incoming_fwd_bid('12_Md2Bbs'))
        self.assertTrue(box.delete_incoming_fwd_bid('12_md2bbs'))
        self.assertEqual(box.get_incoming_fwd_bids(), [])
        self.assertFalse(box.delete_incoming_fwd_bid('12_MD2BBS'))
        self.assertFalse(box.insert_incoming_fwd_bid(''))


class TestKnownMeanwhile(FlowEnv):
    def session(self):
        box = Box('MD2BBS')
        fwd, conn = self.master(box)
        self.feed(fwd, GREETING)
        take(conn)
        self.feed(fwd, FB + b'F> 00\r')
        self.assertTrue(take(conn).startswith(b'FS +'))
        return box, fwd, conn

    def test_known_by_the_time_the_mail_is_complete(self):
        box, fwd, conn = self.session()
        box.have.add(BID)                       # another partner / the passive forward was faster
        self.feed(fwd, mail_text('Test', BID, 'MD4ABC', 'MD2BBS'))
        self.assertEqual(box.stored, [])        # was stored a second time
        box.bbs.delete_incoming_fwd_bid.assert_called_with(BID)
        self.assertFalse(fwd.is_closed() and box.errors())
        box.bbs.set_bbs_statistic.assert_any_call('MD2BBS', 'mail_rx_rej', 1)

    def test_still_unknown_is_stored(self):
        box, fwd, conn = self.session()
        self.feed(fwd, mail_text('Test', BID, 'MD4ABC', 'MD2BBS'))
        self.assertEqual([m['bid_mid'] for m in box.stored], [BID])


if __name__ == '__main__':
    unittest.main()
