"""R42 BBS hunt: FBB keywords (F> FF FQ FS **) count only as a whole line at its start.

Before, `b'FF' in rx_buff` matched anywhere: a proposal block that came in two frames, with 'FF' in a hierarchical
address (#FFM), a call or a BID in its first frame, was taken as the partner's FF. PoPT then sent its own proposals
or FQ and ended the session; the partner offered the same block again next time, so the forward with it was stuck.
Invented calls only (MD1BBS, MD2BBS, users MD3../MD4..).
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import unittest

from test_bbs_fwd_w0rli_flow import Box, FlowEnv, take

GREETING = b'[FBB-7.0.10-AB1FHMRX$]\rMD2BBS BBS>\r'
FB1 = b'FB P MD4ABC MD2BBS MD3USR@MD1BBS.#FFM.DEU.EU 12_MD2BBS 120\r'
FB2 = b'FB P MD4AFF MD2BBS MD3USR 13_MD2BFF 140\r'


class KeywordLines(FlowEnv):

    def start(self):
        box = Box('MD2BBS')
        fwd, conn = self.master(box)
        self.feed(fwd, GREETING)
        self.assertTrue(take(conn).endswith(b'FF\r'))
        return box, fwd, conn

    def test_block_in_two_frames_with_ff_inside(self):
        box, fwd, conn = self.start()
        self.feed(fwd, FB1 + FB2)                                   # first frame: no F> yet, 'FF' inside
        self.assertEqual(take(conn), b'')                           # wait for the rest, no FQ
        self.assertFalse(fwd.is_closed())
        self.feed(fwd, b'F> 00\r')
        out = take(conn)
        self.assertTrue(out.startswith(b'FS '), out)
        self.assertEqual(len(out.strip().split()[1]), 2, out)      # one answer per proposal
        self.assertFalse(fwd.is_closed())
        self.assertEqual(box.errors(), 0)

    def test_keyword_needs_its_line_end(self):
        box, fwd, conn = self.start()
        self.feed(fwd, b'F')
        self.feed(fwd, b'F')                                        # 'FF' without CR: not yet
        self.assertEqual(take(conn), b'')
        self.assertFalse(fwd.is_closed())
        self.feed(fwd, b'\r')
        self.assertEqual(take(conn), b'FQ\r')
        self.assertTrue(fwd.is_closed())

    def test_crlf_peer(self):
        """ a peer that ends lines with CR LF: the proposals still count (leading LF dropped) """
        box, fwd, conn = self.start()
        self.feed(fwd, FB1.replace(b'\r', b'\r\n') + b'F> 00\r\n')
        out = take(conn)
        self.assertTrue(out.startswith(b'FS '), out)
        self.assertEqual(len(out.strip().split()[1]), 1, out)
        self.assertFalse(fwd.is_closed())

    def test_ff_inside_a_line_is_no_ff(self):
        box, fwd, conn = self.start()
        self.feed(fwd, b'Info: OFF line\r')                         # some text, not a keyword line
        self.assertEqual(take(conn), b'')
        self.assertFalse(fwd.is_closed())


if __name__ == '__main__':
    unittest.main()
