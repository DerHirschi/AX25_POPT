""" PRIO 185 SWAP, the tests SECURITY>BBS-144 c) asks for: bad new values never apply (also written by hand into the
config), reject and hold see the swapped address on the real proposal way, two boxes with opposite rules do not
loop (the BID duplicate stops it), a passive copy is never swapped, the log names BID / rule / addresses only. """
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)

import logging
import unittest
from unittest.mock import MagicMock

from bbs import bbs_swap as sw
from bbs.bbs_fwd_connection import BBSConnection
from bbs.bbs_main import BBS
from bbs.bbs_passive_fwd import PassiveForward

SUBJECT = 'Geheimer Betreff 4711'


def rule(**kw):
    r = sw.getNew_BBS_SWAP_cfg()
    r.update(kw)
    return r


def make_bbs(tab, user='MD2BBS', reject=()):
    bbs = BBS.__new__(BBS)
    bbs._logTag = 'T '
    bbs._pms_cfg = {'swap_tab': tab, 'user': user, 'reject_tab': list(reject)}
    return bbs


def make_conn(bbs, seen=None):
    """ the real proposal check of one box; its DB is the set seen (BIDs it has) """
    seen = set() if seen is None else seen
    c = object.__new__(BBSConnection)
    c._logTag = 'T '
    c._dest_bbs_call = 'MD7BOX'
    c._rx_msg_header = {}
    c._bbs = MagicMock()
    c._bbs.swap_msg.side_effect = bbs.swap_msg
    c._bbs.check_reject_tab.side_effect = bbs.check_reject_tab
    c._bbs.reject_rule_index.side_effect = bbs.reject_rule_index
    c._bbs.is_bid_in_db.side_effect = lambda bid: '-' if bid in seen else '+'
    c._bbs.insert_incoming_fwd_bid.side_effect = lambda bid: seen.add(bid) or True
    c._bbs.passive_held_copy.return_value = 0
    return c, seen


class Quiet(unittest.TestCase):
    def setUp(self):
        logging.disable(logging.CRITICAL)
        self.addCleanup(logging.disable, logging.NOTSET)


class TestBadValues(Quiet):
    BAD = ('MD6\rAAA', 'MD6\nAAA', 'MD6 AAA', 'MD6@AAA', 'TO X', 'MD6AAA\r\n', '\x1b[2J')

    def test_refused_by_the_check(self):
        for bad in self.BAD:
            with self.subTest(bad=bad):
                self.assertNotEqual(sw.check_swap_rule(rule(to_call='MD5XYZ', new_to=bad)), '')
                self.assertNotEqual(sw.check_swap_rule(rule(to_call='MD5XYZ', new_via=bad)), '')

    def test_written_by_hand_never_applies(self):
        msg = dict(message_type='P', receiver='MD5XYZ', recipient_bbs='MD4BBS', bid_mid='1_MD3BB')
        for bad in self.BAD:
            for field in ('new_to', 'new_via'):
                tab = [rule(to_call='MD5XYZ', **{field: bad})]
                with self.subTest(bad=bad, field=field):
                    self.assertEqual(sw.find_swap_rule(msg, tab), (None, None))
                    m = dict(msg)
                    self.assertFalse(make_bbs(tab).swap_msg(m))
                    self.assertEqual(m, msg)


class TestRejectAndHoldSeeTheSwap(Quiet):
    def test_on_the_real_proposal_way(self):
        tab = [rule(to_call='SELL', new_to='SPAM'), rule(to_call='ALLE', via='DL', new_via='DEU')]
        reject = [dict(msg_typ='B', to_call='SPAM', r_h='R', from_call='', via='', bid='', msg_len=0),
                  dict(msg_typ='B', to_call='', via='DEU', r_h='H', from_call='', bid='', msg_len=0)]
        c, _seen = make_conn(make_bbs(tab, reject=reject))
        spam = dict(message_type='B', bid_mid='1_MD5BB', receiver='SELL', recipient_bbs='WW', sender='MD5XYZ')
        self.assertEqual(c._check_rx_proposal(spam, 'T '), 'R')
        held = dict(message_type='B', bid_mid='2_MD5BB', receiver='ALLE', recipient_bbs='DL', sender='MD5XYZ')
        self.assertEqual(c._check_rx_proposal(held, 'T '), 'H')
        self.assertEqual(c._rx_msg_header['2_MD5BB']['recipient_bbs'], 'DEU')
        self.assertTrue(c._rx_msg_header['2_MD5BB']['hold'])
        # counter test: without the swap neither rule would have matched
        c2, _seen = make_conn(make_bbs([], reject=reject))
        fresh = dict(message_type='B', bid_mid='3_MD5BB', receiver='ALLE', recipient_bbs='DL', sender='MD5XYZ')
        self.assertEqual(c2._check_rx_proposal(fresh, 'T '), '+')


class TestOppositeRules(Quiet):
    def test_no_loop_between_two_boxes(self):
        # box A sends MD5XYZ to @MD4BBS, box B sends it back to @MD2BBS: the mail goes A -> B -> A once,
        # then A has the BID and refuses it ('-')
        box_a = make_bbs([rule(to_call='MD5XYZ', via='MD9BBS', new_via='MD4BBS')], user='MD2BBS')
        box_b = make_bbs([rule(to_call='MD5XYZ', via='MD4BBS', new_via='MD2BBS')], user='MD4BBS')
        conn_a, seen_a = make_conn(box_a)
        conn_b, _seen_b = make_conn(box_b)
        prop = dict(message_type='P', bid_mid='9_MD3BB', receiver='MD5XYZ', recipient_bbs='MD9BBS', sender='MD3ABC')
        self.assertEqual(conn_a._check_rx_proposal(dict(prop), 'T '), '+')
        at_a = conn_a._rx_msg_header['9_MD3BB']
        self.assertEqual(at_a['recipient_bbs'], 'MD4BBS')
        onward = {k: at_a[k] for k in prop}                      # what A proposes to B (no 'swapped' on the air)
        self.assertEqual(conn_b._check_rx_proposal(onward, 'T '), '+')
        at_b = conn_b._rx_msg_header['9_MD3BB']
        self.assertEqual(at_b['recipient_bbs'], 'MD2BBS')
        back = {k: at_b[k] for k in prop}
        self.assertIn('9_MD3BB', seen_a)
        self.assertEqual(conn_a._check_rx_proposal(back, 'T '), '-')        # the BID duplicate ends it


class TestPassiveCopy(Quiet):
    def test_never_swapped(self):
        bbs = MagicMock()
        bbs._pms_cfg = {'user': 'MD2BBS', 'swap_tab': [rule(to_call='MD5XYZ', new_to='MD6AAA')]}
        bbs.is_bid_in_db.return_value = '+'
        bbs.check_reject_tab.return_value = ''
        pf = PassiveForward.__new__(PassiveForward)
        pf._bbs = bbs
        prop = dict(message_type='B', bid_mid='5_MD3BB', receiver='MD5XYZ', recipient_bbs='WW', message_size='10')
        before = dict(prop)
        self.assertEqual(pf._wanted(prop), (True, False))
        bbs.swap_msg.assert_not_called()
        self.assertEqual(prop, before)


class TestLog(unittest.TestCase):
    def test_names_bid_rule_and_addresses_only(self):
        bbs = make_bbs([rule(to_call='ALLE', via='DL', new_via='DEU')])
        msg = dict(message_type='B', receiver='ALLE', recipient_bbs='DL', bid_mid='7_MD5BB', subject=SUBJECT,
                   msg=b'Text der Mail 0815')
        with self.assertLogs('BBS', level='DEBUG') as got:
            self.assertTrue(bbs.swap_msg(msg))
        text = '\n'.join(got.output)
        for want in ('7_MD5BB', 'rule 1', 'ALLE@DL', 'ALLE@DEU'):
            self.assertIn(want, text)
        for never in (SUBJECT, '4711', 'Text der Mail', '0815'):
            self.assertNotIn(never, text)


if __name__ == '__main__':
    unittest.main()
