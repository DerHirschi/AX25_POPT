"""
KOORDINATION>BBS-267 2: an H-routing entry with a dot ('#ABC.SAA', as default_config shows it) matches as one
unbroken run of the address hierarchy, in the right order - in pass 1 (block), pass 2 (forward) and in route_why
(refuses) alike. '#' does not matter. Before, such an entry never matched. Counter test: the parts in the wrong
order or apart do not match. Invented calls only.
"""
import cli  # noqa: F401  (import order)
import unittest
from unittest import mock

from bbs import bbs_route_why as rw
from bbs.bbs_fnc import h_match, spilt_regio
from tests.test_bbs_pn_route import box, part

ADDR = 'MD2XXX.#ABC.SAA.DEU.EU'


def lookup(b, recipient_bbs, receiver='MD3USR'):
    msg = {'mid': 7, 'receiver': receiver, 'recipient_bbs': recipient_bbs,
           'recipient_bbs_call': recipient_bbs.split('.')[0], 'bid_mid': 'X7_MD4BBS'}
    with mock.patch.object(b, '_path_and_heard', return_value=[]):
        return b._pn_lookup(msg)


class Match(unittest.TestCase):
    def test_runs(self):
        parts = spilt_regio(ADDR)                               # ['ABC', 'SAA', 'DEU', 'EU']
        for entries, want in ((['#ABC.SAA'], 'ABC.SAA'), (['ABC.SAA'], 'ABC.SAA'), (['#ABC.#SAA'], 'ABC.SAA'),
                              (['SAA.DEU'], 'SAA.DEU'), (['SAA.DEU.EU'], 'SAA.DEU.EU'), (['#ABC'], 'ABC'),
                              (['DEU'], 'DEU'), (['#ABC.SAA', 'DEU'], 'ABC.SAA')):
            with self.subTest(entries=entries):
                self.assertEqual(h_match(parts, entries), want)

    def test_counter_wrong_order_or_apart(self):
        parts = spilt_regio(ADDR)
        for entries in (['#SAA.ABC'], ['ABC.DEU'], ['#ABC.SAA.EU'], ['SAA.DEU.EU.X'], ['#XYZ'], [], ['.'],
                        ['#']):
            with self.subTest(entries=entries):
                self.assertIsNone(h_match(parts, entries))
        self.assertIsNone(h_match([], ['DEU']))

    def test_lowest_level_first_as_before(self):
        self.assertEqual(h_match(['ABC', 'SAA', 'DEU', 'EU'], ['DEU', '#ABC']), 'ABC')


class Lookup(unittest.TestCase):
    def test_pass2_forward_dotted(self):
        b = box({'MD2HUB': part(pn_fwd_h_out=['#XYZ']), 'MD3HUB': part(pn_fwd_h_out=['#ABC.SAA'])},
                pms={'pn_auto_path': 0})
        self.assertEqual(lookup(b, ADDR), 'MD3HUB')
        self.assertEqual(lookup(b, 'MD2XXX.#SAA.ABC.DEU.EU'), '')            # counter: wrong order

    def test_pass1_block_dotted(self):
        b = box({'MD2HUB': part(pn_fwd_h_out=['DEU'], pn_fwd_not_h_out=['#ABC.SAA']),
                 'MD3HUB': part(pn_fwd_h_out=['EU'])}, pms={'pn_auto_path': 0})
        self.assertEqual(lookup(b, ADDR), 'MD3HUB')                          # blocked at MD2HUB
        self.assertEqual(lookup(b, 'MD2XXX.#ABC.DEU.EU'), 'MD2HUB')          # counter: no SAA, no block

    def test_route_why_refuses_the_same(self):
        msg = {'message_type': 'P', 'receiver': 'MD3USR', 'recipient_bbs': ADDR, 'recipient_bbs_call': 'MD2XXX'}
        self.assertEqual(rw.refuses('MD2HUB', {'pn_fwd_not_h_out': ['#ABC.SAA']}, msg, ()), (rw.H_BLOCK, 'ABC.SAA'))
        self.assertEqual(rw.refuses('MD2HUB', {'pn_fwd_not_h_out': ['#SAA.ABC']}, msg, ()), ('', ''))

    def test_single_parts_unchanged(self):
        b = box({'MD2HUB': part(pn_fwd_h_out=['#SAA']), 'MD3HUB': part(pn_fwd_h_out=['DEU'])},
                pms={'pn_auto_path': 0})
        self.assertEqual(lookup(b, ADDR), 'MD2HUB')


if __name__ == '__main__':
    unittest.main()
