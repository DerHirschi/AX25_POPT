"""
KOORDINATION>BBS-249: side A sends its own path (NEG PATH) in the offer - the digis of the partner config, reversed
(how B reaches A), calls only, at most 8; the switch fwdneg_send_path off sends none. Counter-check: before the fix
the offer never had a PATH line. Calls invented (MD<n>xxx).
"""
import logging
import unittest

import cli  # noqa: F401  (import order)
from bbs import bbs_fwdneg as fwdneg
from tests.test_bbs_fwdneg_main import box


def lines(b, peer='MD1BBS', send_path=True):
    return fwdneg.encode_offer(b.fwdneg_caps(peer), send_path=send_path)


class TestOfferPath(unittest.TestCase):

    def setUp(self):
        logging.disable(logging.CRITICAL)
        self.addCleanup(logging.disable, logging.NOTSET)

    def _box(self, via, key='MD1BBS'):
        b = box()
        b._fwd_cfg = {key: {'via_calls': via}}
        return b

    def test_path_reversed_in_the_offer(self):
        out = lines(self._box(['md7nod', 'MD8DIG-2']))
        self.assertIn('NEG PATH MD8DIG-2,MD7NOD', out)

    def test_b_reads_what_a_sends(self):
        rx = fwdneg.OfferBlock()
        for line in lines(self._box(['MD7NOD'])):
            key, _sp, value = line[4:].partition(' ')
            rx.add(key, value)
        self.assertEqual(rx.offer()['path'], ['MD7NOD'])

    def test_switch_off_no_path(self):
        self.assertFalse([x for x in lines(self._box(['MD7NOD']), send_path=False) if x.startswith('NEG PATH')])

    def test_no_partner_or_no_digis(self):
        for b, peer in ((self._box(['MD7NOD']), 'MD3BBS'), (self._box([]), 'MD1BBS'), (box(), 'MD1BBS'),
                        (self._box('MD7NOD'), 'MD1BBS'), (self._box(['MD7NOD']), '')):
            self.assertFalse([x for x in lines(b, peer) if x.startswith('NEG PATH')], peer)

    def test_partner_key_with_ssid_and_bad_entries(self):
        b = self._box(['10.0.0.1', 'MD7NOD', 7, 'x' * 20, 'MD8DIG'], key='md1bbs-3')
        self.assertEqual(b.fwdneg_caps('MD1BBS')['path'], ['MD8DIG', 'MD7NOD'])

    def test_at_most_eight(self):
        b = self._box([f'MD{n}DIG' for n in range(1, 10)])
        self.assertEqual(b.fwdneg_caps('MD1BBS')['path'], [f'MD{n}DIG' for n in range(9, 1, -1)])

    def test_side_b_caps_without_peer_has_no_path(self):
        self.assertEqual(self._box(['MD7NOD']).fwdneg_env()['caps']['path'], [])


if __name__ == '__main__':
    unittest.main()
