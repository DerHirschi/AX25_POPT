"""R42 BBS hunt (Weiterleitung nach Neustart mitten im Forward): a mail that was being sent when PoPT stopped
('SW', released to 'S=' at the start) or that the partner answered with '=' must go again on the next call. With
'PN before bulletins' (pn_prio) switched off the next queue took only flag 'F': such a mail stayed for good."""
import cli  # noqa: F401  (import order)
import unittest

from tests import test_bbs_fwd_window as fwt     # module import: its Box tests are not collected twice

ts = fwt.ts


class LaterAgain(unittest.TestCase):
    at, run_at = fwt.Box.at, fwt.Box.run_at

    def setUp(self):
        fwt.Box.setUp(self)
        self.q = self.bbs._fwd_BBS_q['MD2BBS']
        self.q['bbs_fwd_q']['P1']['flag'] = 'S='
        self.q['bbs_fwd_q']['B1']['flag'] = 'S='

    def test_without_pn_prio(self):
        self.cfg['pn_prio'] = False
        nq = self.run_at(ts(21, 12), self.bbs._process_bbs_next_fwd_q, 'MD2BBS')
        self.assertEqual(sorted(nq), ['B1', 'P1'])
        self.assertEqual({m['flag'] for m in self.q['bbs_fwd_q'].values()}, {'$'})

    def test_with_pn_prio(self):
        self.cfg['pn_prio'] = True
        self.assertEqual(self.run_at(ts(21, 12), self.bbs._process_bbs_next_fwd_q, 'MD2BBS'), ['P1', 'B1'])

    def test_sent_or_waiting_not_again(self):
        self.cfg['pn_prio'] = False
        for flag in ('SW', 'S+', 'S-', 'H', '$'):
            with self.subTest(flag=flag):
                self.q['bbs_fwd_next_q'] = []
                for m in self.q['bbs_fwd_q'].values():
                    m['flag'] = flag
                self.assertEqual(self.run_at(ts(21, 12), self.bbs._process_bbs_next_fwd_q, 'MD2BBS'), [])


if __name__ == '__main__':
    unittest.main()
