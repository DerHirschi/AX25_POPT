"""
KOORDINATION>BBS-267 1: the hint under each routing list (routing_model.LIST_HINT) says what an empty list does in
the lookup - each list checked against the code: a block list blocks nothing; an empty PN forward list (BBS behind
it, H, calls) is no rule - the partner gets no PN by it ('empty = all' would send every PN over every partner); an
empty BL forward list means all only while no partner has a distributor or topic (the tooltip). bbs_warn_route_both
has all 11 languages. Invented calls only.
"""
import cli  # noqa: F401  (import order)
import unittest
from unittest import mock

from cfg.string_tab import STR_TABLE
from gui.bbs_gui.bbs_settings import routing_model as rm
from tests.test_bbs_pn_route import box, part


def pn(b, recipient_bbs, receiver='MD3USR'):
    msg = {'mid': 7, 'receiver': receiver, 'recipient_bbs': recipient_bbs,
           'recipient_bbs_call': recipient_bbs.split('.')[0], 'bid_mid': 'X7_MD4BBS'}
    with mock.patch.object(b, '_path_and_heard', return_value=[]):
        return b._pn_lookup(msg)


def bl(b, topic='ALL', dist='EU'):
    msg = {'mid': 8, 'receiver': topic, 'recipient_bbs': dist, 'bid_mid': 'X8_MD4BBS', 'message_type': 'B'}
    with mock.patch.object(b, '_path_and_heard', return_value=[]):
        return sorted(b._get_fwd_bbs_bl(msg))


class Hints(unittest.TestCase):
    def test_each_list_has_its_hint(self):
        self.assertEqual(set(rm.LIST_HINT), set(rm.LIST_FIELDS))
        for field, key in rm.LIST_HINT.items():
            with self.subTest(field=field):
                want = ('bbs_hint_route_block' if '_not_' in field else
                        'bbs_hint_route_bl_all' if field.startswith('bl_') else 'bbs_hint_route_none')
                self.assertEqual(key, want)
        self.assertNotIn('bbs_hint_route_all', STR_TABLE)                  # 'empty = all' is gone for PN

    def test_texts_in_11_languages(self):
        for key in set(rm.LIST_HINT.values()) | set(rm.LIST_TIP.values()) | {'bbs_warn_route_both'}:
            with self.subTest(key=key):
                texts = STR_TABLE[key]
                self.assertEqual(len(texts), 11)
                self.assertEqual(len(set(texts[2:])), 9, texts)            # no EN copied over the others
        self.assertEqual(rm.LIST_TIP, {'bbs_hint_route_bl_all': 'bbs_tip_route_bl_all'})


class EmptyListsInTheCode(unittest.TestCase):
    def test_pn_empty_forward_lists_are_no_rule(self):
        b = box({'MD2HUB': part(), 'MD3HUB': part(pn_fwd_h_out=['DEU'])}, pms={'pn_auto_path': 0})
        self.assertEqual(pn(b, 'MD6BBS.#AB.DEU.EU'), 'MD3HUB')            # not MD2HUB: empty is not 'all'
        self.assertEqual(pn(box({'MD2HUB': part()}, pms={'pn_auto_path': 0}), 'MD6BBS.#AB.DEU.EU'), '')

    def test_pn_empty_block_lists_block_nothing(self):
        b = box({'MD2HUB': part(pn_fwd_h_out=['DEU'], pn_fwd_not_h_out=[], pn_fwd_not_call_out=[],
                                pn_fwd_not_bbs_out=[])}, pms={'pn_auto_path': 0})
        self.assertEqual(pn(b, 'MD6BBS.#AB.DEU.EU'), 'MD2HUB')

    def test_bl_empty_is_all_only_while_no_partner_has_an_entry(self):
        self.assertEqual(bl(box({'MD2HUB': part(), 'MD3HUB': part()})), ['MD2HUB', 'MD3HUB'])
        b = box({'MD2HUB': part(), 'MD3HUB': part(bl_dist_out=['DL'])})
        self.assertEqual(bl(b), [])                                         # MD2HUB empty: now nothing
        self.assertEqual(bl(b, dist='DL'), ['MD3HUB'])
        b = box({'MD2HUB': part(), 'MD3HUB': part(bl_top_out=['KW'])})
        self.assertEqual(bl(b), [])                                         # a topic counts too

    def test_bl_empty_block_lists_block_nothing(self):
        self.assertEqual(bl(box({'MD2HUB': part(bl_dist_not_out=[], bl_top_not_out=[])})), ['MD2HUB'])


if __name__ == '__main__':
    unittest.main()
