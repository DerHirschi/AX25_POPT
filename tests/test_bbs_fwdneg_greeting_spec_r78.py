"""Gap audit R78 C7 (doc/protokolle/bbs_fwdneg.md 3.1): side A keeps at most the last 4096 bytes of B's greeting for
the SID check (GREETING_MAX): a long C-text before the PoPT SID still finds it, a long greeting without one never
grows the buffer and sends nothing. Calls and passwords invented (MD<n>xxx)."""
import time
import unittest

import cli  # noqa: F401
from bbs import bbs_fwdneg as fn
from bbs import bbs_fwdneg_link as fl
from tests.test_bbs_fwdneg import B, PW, offer_a
from tests.test_bbs_fwdneg_link import Bbs, Conn

SID = b'[PoPTBOX-2.127.58-BFMH$]\r'


class Greeting(unittest.TestCase):
    def link(self):
        self.conn = Conn()
        neg = fn.NegA(B, offer_a(), ('AUTH', PW), now=time.time())
        return fl.FwdNegLink(Bbs(), self.conn, neg, log=lambda _t: None)

    def test_value(self):
        self.assertEqual(fl.GREETING_MAX, 4096)

    def test_long_c_text_then_sid_starts(self):
        link = self.link()
        for _ in range(12):                                 # 12 KiB of C-text in frames of 1 KiB
            link.connection_rx(b'Willkommen bei MD2BBS, viele Zeilen Text.\r' * 24)
            self.assertLessEqual(len(link._greeting), fl.GREETING_MAX)
        self.assertEqual(self.conn.take(), [])
        link.connection_rx(SID + b'MD2BBS> ')
        self.assertTrue(any(line.startswith('FWDNEG') for line in self.conn.take()))

    def test_sid_pushed_out_of_the_window_is_not_used(self):
        """ the check reads only the kept 4096 bytes: a SID split by a long run in between is not glued together """
        link = self.link()
        link.connection_rx(SID[:10])
        link.connection_rx(b'x' * (fl.GREETING_MAX + 10))
        link.connection_rx(SID[10:])
        self.assertEqual(len(link._greeting), fl.GREETING_MAX)
        self.assertNotIn(SID[:10], link._greeting)
        self.assertEqual(self.conn.take(), [])
        self.assertEqual(link.neg.state, fn.S_CONNECT)


if __name__ == '__main__':
    unittest.main()
