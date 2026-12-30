""" PRIO 185 / plan BBS B, S2: SWAP is hooked in - a received proposal is rewritten before the reject table (reject
and hold see the new address), the To: line of the mail does not undo it, a local mail is rewritten before its
header is built. BBS.swap_msg: X-Info note, transit = a PN for another BBS, a fault never stops a forward. """
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)

import logging
import unittest
from unittest import mock
from unittest.mock import MagicMock

from bbs.bbs_fnc import parse_forward_header
from bbs.bbs_fwd_connection import BBSConnection, parse_rx_mail
from bbs.bbs_main import BBS
from bbs.bbs_swap import getNew_BBS_SWAP_cfg

CR = b'\r'


def rule(**kw):
    r = getNew_BBS_SWAP_cfg()
    r.update(kw)
    return r


def make_bbs(tab, user='MD2BBS'):
    bbs = BBS.__new__(BBS)
    bbs._logTag = 'T '
    bbs._pms_cfg = {'swap_tab': tab, 'user': user, 'reject_tab': []}
    return bbs


class Quiet(unittest.TestCase):
    def setUp(self):
        logging.disable(logging.CRITICAL)
        self.addCleanup(logging.disable, logging.NOTSET)


class TestSwapMsg(Quiet):
    def test_rewrites_in_place_with_a_note(self):
        bbs = make_bbs([rule(via='MD4BBS', new_via='MD4BBS.#SAA.DEU.EU')])
        msg = dict(message_type='P', receiver='MD5XYZ', recipient_bbs='MD4BBS', bid_mid='1_MD3BB', x_info='')
        self.assertTrue(bbs.swap_msg(msg))
        self.assertEqual(msg['recipient_bbs'], 'MD4BBS.#SAA.DEU.EU')
        self.assertEqual(msg['x_info'], 'swapped by MD2BBS')
        self.assertEqual(msg['bid_mid'], '1_MD3BB')
        self.assertFalse(bbs.swap_msg(msg))                     # once per mail

    def test_note_is_added_to_an_old_info(self):
        bbs = make_bbs([rule(to_call='SYSOP', new_to='MD2ABC')])
        msg = dict(message_type='P', receiver='SYSOP', recipient_bbs='MD2BBS', x_info='*** PoPT-Box Mail Import ***')
        bbs.swap_msg(msg)
        self.assertEqual(msg['x_info'], '*** PoPT-Box Mail Import *** / swapped by MD2BBS')

    def test_transit_is_a_pn_for_another_bbs(self):
        tab = [rule(to_call='MD5XYZ', new_to='MD6AAA', transit=False)]
        for via, typ, swapped in (('MD2BBS', 'P', True), ('MD2BBS.#SAA.DEU.EU', 'P', True),
                                  ('MD4BBS', 'P', False), ('MD4BBS', 'B', True)):
            msg = dict(message_type=typ, receiver='MD5XYZ', recipient_bbs=via)
            with self.subTest(via=via, typ=typ):
                self.assertEqual(make_bbs(tab).swap_msg(msg), swapped)
        msg = dict(message_type='P', receiver='MD5XYZ', recipient_bbs='MD4BBS')
        self.assertTrue(make_bbs(tab).swap_msg(msg, transit=False))     # a local mail

    def test_no_tab_bad_tab_bad_msg(self):
        msg = dict(message_type='P', receiver='MD5XYZ', recipient_bbs='MD4BBS')
        self.assertFalse(make_bbs([]).swap_msg(dict(msg)))
        self.assertFalse(make_bbs('x').swap_msg(dict(msg)))
        self.assertFalse(make_bbs([rule(to_call='*', new_to='A')]).swap_msg(dict(msg)))
        self.assertFalse(make_bbs([rule(to_call='MD5XYZ', new_to='A')]).swap_msg(None))
        bbs = make_bbs([rule(to_call='MD5XYZ', new_to='A')])
        bbs._pms_cfg = None                                     # anything odd: no swap, no exception
        self.assertFalse(bbs.swap_msg(dict(msg)))


class TestReceive(Quiet):
    def conn(self, bbs):
        c = object.__new__(BBSConnection)
        c._logTag = 'T '
        c._dest_bbs_call = 'MD7BOX'
        c._rx_msg_header = {}
        c._bbs = MagicMock()
        c._bbs.swap_msg.side_effect = bbs.swap_msg
        seen = []
        c._bbs.check_reject_tab.side_effect = lambda m: seen.append((m['receiver'], m['recipient_bbs'])) or (
            'R' if m['receiver'] == 'SPAM' else '')
        c._bbs.is_bid_in_db.return_value = '+'
        c._bbs.insert_incoming_fwd_bid.return_value = True
        return c, seen

    def test_reject_sees_the_new_address(self):
        bbs = make_bbs([rule(to_call='ALLE', via='DL', new_via='DEU'), rule(to_call='SELL', new_to='SPAM')])
        c, seen = self.conn(bbs)
        msg = dict(message_type='B', bid_mid='7_MD5BB', receiver='ALLE', recipient_bbs='DL', sender='MD5XYZ')
        self.assertEqual(c._check_rx_proposal(msg, 'T '), '+')
        self.assertEqual(seen[-1], ('ALLE', 'DEU'))
        self.assertEqual(c._rx_msg_header['7_MD5BB']['recipient_bbs'], 'DEU')
        msg = dict(message_type='B', bid_mid='8_MD5BB', receiver='SELL', recipient_bbs='DL', sender='MD5XYZ')
        self.assertEqual(c._check_rx_proposal(msg, 'T '), 'R')     # rewritten to SPAM, then rejected

    def test_to_line_does_not_undo_the_swap(self):
        # From:/To: win over a proposal that is their prefix (OpenBCM cuts it, B0.13): without the guard the
        # To: line would undo a swap SYSOPS -> SYSOP and DEU -> DEU.EU... back to the old address
        text = (b'R:261230/0412z @:MD5BB.#TST.DEU.EU [Test] $:9_MD5BB' + CR + CR
                + b'From: MD5XYZ@MD5BB.#TST.DEU.EU' + CR + b'To  : SYSOPS@DEU.EU' + CR + CR + b'hello' + CR)
        for swapped, want in ((True, ('SYSOP', 'DEU')), (False, ('SYSOPS', 'DEU.EU'))):
            hdr = parse_forward_header('FB B MD5XYZ DEU SYSOPS 9_MD5BB 40')
            hdr.update(hold=False, bin_mode=False)
            if swapped:
                hdr.update(receiver='SYSOP', swapped=True)
            headers = {hdr['bid_mid']: hdr}
            parse_rx_mail(headers, text, 'T ')
            with self.subTest(swapped=swapped):
                self.assertEqual((headers['9_MD5BB']['receiver'], headers['9_MD5BB']['recipient_bbs']), want)


class TestLocal(Quiet):
    def test_local_mail_is_swapped_before_its_header(self):
        bbs = make_bbs([rule(to_call='SYSOP', new_to='MD2ABC')])
        bbs._own_bbs_address = 'MD2BBS.#SAA.DEU.EU'
        bbs._new_own_bid = lambda _mid: '1_MD2BBS'
        bbs._db = MagicMock()
        bbs._db.bbs_get_msg_fm_outTab_by_mid.return_value = dict(
            message_type='', receiver='SYSOP', recipient_bbs='MD2BBS', sender='MD2ABC', sender_bbs='MD2BBS')
        built = []
        with mock.patch('bbs.bbs_main.build_msg_header', lambda m, *_a: built.append(dict(m)) or m):
            self.assertFalse(bbs.add_local_msg_to_fwd_by_id(5))     # no type: stops after the header
        self.assertEqual(built[0]['receiver'], 'MD2ABC')
        self.assertEqual(built[0]['x_info'], 'swapped by MD2BBS')


if __name__ == '__main__':
    unittest.main()
