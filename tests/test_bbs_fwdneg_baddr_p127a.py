"""PRIO 127 a F5 (R75, spec bbs_netx.md 3.1, bbs_fwdneg.md 2.3/3.2/3.3): after NEG ACCEPT side B names its H address
(NEG BADDR <haddr>) before its summary. A new A checks it (at most 64 characters, an H address, first label = the
call of B) and puts it only into the draft; an A of R74 skips the unknown keyword and ends as before.
Invented calls MD<n>xxx."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import unittest
from unittest import mock

from bbs import bbs_fwdneg as fn
from tests.test_bbs_fwdneg import B, Pair, caps_b, env_b

HADDR_B = 'MD2BBS.#AB.DEU.EU'


def b_lines(pair):
    return [line for side, line in pair.wire if side == 'B']


class TestBaddr(unittest.TestCase):
    def test_b_names_its_address_after_accept(self):
        p = Pair().run()
        lines = b_lines(p)
        i = lines.index('NEG ACCEPT')
        self.assertEqual(lines[i + 1], f'NEG BADDR {HADDR_B}')
        self.assertTrue(lines[i + 2].startswith('NEG SUMMARY '))
        self.assertEqual((p.a.state, p.b.state), (fn.S_DONE, fn.S_DONE))
        self.assertEqual(p.a.draft['haddr'], HADDR_B)
        self.assertTrue(fn.line_ok(lines[i + 1]))

    def test_no_baddr_after_a_counter_offer(self):
        p = Pair(env=env_b(caps=caps_b(pn=False))).run()
        self.assertFalse([x for x in b_lines(p) if x.startswith('NEG BADDR')])
        self.assertIn('NEG COUNTER', b_lines(p))
        self.assertEqual(p.a.draft['haddr'], HADDR_B)           # from the counter offer, as before

    def test_b_without_a_valid_address_sends_none(self):
        for haddr in ('', 'MD2BBS.' + 'X' * 70, 'NO CALL'):
            with self.subTest(haddr=haddr):
                p = Pair(env=env_b(caps=caps_b(haddr=haddr))).run()
                self.assertFalse([x for x in b_lines(p) if x.startswith('NEG BADDR')])
                self.assertEqual((p.a.state, p.a.draft['haddr']), (fn.S_DONE, ''))

    def test_r74_a_skips_the_line(self):
        """ an A of R74: BADDR is no known keyword, the line is skipped like any unknown one (key not in _KNOWN) """
        self.assertNotIn('BADDR', fn._KNOWN)
        with mock.patch.object(fn.NegA, '_baddr_line', lambda self, value: []):
            p = Pair().run()
        self.assertEqual((p.a.state, p.b.state), (fn.S_DONE, fn.S_DONE))
        self.assertEqual(p.a.draft['haddr'], '')                # the sysop of A fills it in, as before

    def test_a_checks_the_address(self):
        cases = {HADDR_B: HADDR_B, HADDR_B.lower(): HADDR_B, 'MD3BBS.#AB.DEU.EU': '', 'MD2BBS': 'MD2BBS',
                 'MD2BBS.' + 'A' * 60: '', 'MD2BBS.#AB DEU': '', '': '', 'MD2BBS-3.#AB.DEU.EU': ''}
        for value, want in cases.items():
            with self.subTest(value=value):
                self.assertEqual(fn.baddr_of(value, B), want)
        self.assertEqual(fn.baddr_of(HADDR_B, B + '-2'), HADDR_B)

    def test_a_takes_only_the_first_and_only_before_the_summary(self):
        a = self._a_at_summary()
        a.feed('NEG BADDR MD3BBS.#AB.DEU.EU', 0)                 # not B's: refused, the draft stays empty
        a.feed(f'NEG BADDR {HADDR_B}', 0)                        # a second one is skipped
        self.assertEqual(a._baddr, '')
        a = self._a_at_summary()
        a.feed(f'NEG BADDR {HADDR_B}', 0)
        a.feed('NEG BADDR MD2BBS.#XY.DEU.EU', 0)
        self.assertEqual(a._baddr, HADDR_B)
        self.assertEqual(a.state, fn.S_SUMMARY)

    def test_never_in_the_partner_config(self):
        """ SECURITY SOLL 7: the address goes only into the draft; NegA has no config, the draft is no partner """
        p = Pair().run()
        self.assertEqual(p.a.draft['source'], 'fwdneg')
        self.assertIn('H address of the partner: ' + HADDR_B, ' '.join(p.a.log_lines))

    @staticmethod
    def _a_at_summary():
        a = fn.NegA(B, fn.new_offer(haddr='MD1BBS.#AB.DEU.EU', bin_caps=['B']), ('AUTH', 'x'), now=0)
        a.state = fn.S_SUMMARY
        a._agreed = fn.agreement(a._offer, None)
        return a


if __name__ == '__main__':
    unittest.main()
