"""R31 V6: the end of an FBB forward session when both sides have nothing left.

FBB rule (in our words): a station that gets FF and has nothing to send answers FQ, and the station that
sends FQ disconnects. Before, PoPT answered such an FF with its own FF and waited for an FQ in state 11:
one answer more, and one lost frame left the session hanging until the dead link timeout (case 20.12.).
Invented calls only (MD1BBS, MD2BBS, users MD3../MD4..).
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import unittest

from test_bbs_fwd_w0rli_flow import Box, FlowEnv, take

SID_FBB = '[FBB-7.0.10-AB1FHMRX$]'
GREETING = f'{SID_FBB}\rMD2BBS BBS>\r'.encode()


class BothSidesEmpty(FlowEnv):
    def test_we_call_nobody_has_mail(self):
        box = Box('MD2BBS')
        fwd, conn = self.master(box)
        self.feed(fwd, GREETING)
        self.assertTrue(take(conn).endswith(b'FF\r'), 'nothing to send: FF')
        self.feed(fwd, b'FF\r')
        self.assertEqual(take(conn), b'FQ\r')
        self.assertTrue(fwd.is_closed())
        self.assertEqual(conn.disco, [True], 'the FQ sender disconnects')
        self.assertNotEqual(fwd._state, 11)
        self.assertEqual(box.errors(), 0)

    def test_case_20_12_mail_out_then_both_empty(self):
        """ We offer one mail, FBB takes it, then FBB has nothing: FQ at once, no wait in state 11. """
        box = Box('MD2BBS', mails=[('P', 'MD3USR', 'MD2BBS', 'MD4ABC', '1454_MD1BBS')])
        fwd, conn = self.master(box)
        self.feed(fwd, GREETING)
        self.assertIn(b'1454_MD1BBS', take(conn))
        self.feed(fwd, b'FS +\r')
        self.assertIn(b'Test 1454_MD1BBS', take(conn))
        self.feed(fwd, b'FF\r')
        self.assertEqual(take(conn), b'FQ\r')
        self.assertTrue(fwd.is_closed() and conn.disco)
        self.assertEqual(box.acks, {'1454_MD1BBS': 'S+'})
        self.assertEqual(box.errors(), 0)

    def test_partner_ends_with_fq(self):
        """ Unchanged: when the partner answers our FF with FQ, we end without '**'. """
        box = Box('MD2BBS')
        fwd, conn = self.master(box)
        self.feed(fwd, GREETING)
        take(conn)
        self.feed(fwd, b'FQ\r')
        self.assertTrue(fwd.is_closed())
        self.assertNotIn(b'**', take(conn))
        self.assertEqual(box.errors(), 0)

    def test_partner_ff_while_we_still_have_mail(self):
        """ Unchanged: FF from the partner and new mail here: we offer it (F>), no FQ. """
        box = Box('MD2BBS')
        fwd, conn = self.master(box)
        self.feed(fwd, GREETING)
        take(conn)
        box.queue['7_MD1BBS'] = dict(typ='P', to_call='MD3USR', to_bbs='MD2BBS', to_bbs_call='MD2BBS',
                                     from_call='MD4ABC', bid='7_MD1BBS', text_msg=b'')
        box.next_q.append('7_MD1BBS')
        self.feed(fwd, b'FF\r')
        out = take(conn)
        self.assertIn(b'7_MD1BBS', out)
        self.assertNotIn(b'FQ', out)
        self.assertFalse(fwd.is_closed())


if __name__ == '__main__':
    unittest.main()
