"""
R83-1 C1 (user, live 31.12.): a mail with two BIDs in its R: lines - a box on the way gave it a BID of its own, so
the same mail went round under two BIDs ('Two BIDs found in MSG Header', 'Unsure BID'). Rebuilt anonymised: the
mail starts at MD4BBB as 7_MD4BBB, MD5BBB passes it on as 11_MD5BBB, partner MD3AAA offers it to PoPT.
Rules: the BID of the proposal counts; the other explicit '$:' BIDs mark the mail as known - no second copy
(PoPT has it by the old BID), no forward circle (a later offer by the other BID gets '-'). A BID built from a
hop's own number (R: line without '$:', R63) is no second BID. Invented calls, harness of test_bbs_fwd_no_fromto.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import unittest

from bbs.bbs_path import parse_path_line
from test_bbs_fwd_no_fromto import SID_FBB_B, SessionBase, parse, proposals
from test_bbs_fwd_w0rli_flow import Box, take

CR = b'\r'
OLD, NEW = '7_MD4BBB', '11_MD5BBB'
LINES = (b'R:261231/1210Z @:MD3AAA.#TS3.DEU.EU #:20 $:' + NEW.encode(),
         b'R:261231/1205Z @:MD5BBB.#TS5.DEU.EU #:11 $:' + NEW.encode(),
         b'R:261231/1200Z @:MD4BBB.#TS4.DEU.EU #:7 $:' + OLD.encode())


def text(bid_lines=LINES, body=b'Hello'):
    return CR.join([b'Info', *bid_lines, b'', b'From: MD6USR@MD4BBB.#TS4.DEU.EU', b'To  : ALL@EU', b'', body, b''])


class TestParse(unittest.TestCase):

    def test_other_bid_of_the_r_lines(self):
        m = parse('FB B MD6USR EU ALL ' + NEW + ' 40', text())
        self.assertEqual((m['bid'], m['other_bids']), (NEW, [OLD]))

    def test_one_bid_no_other(self):
        m = parse('FB B MD6USR EU ALL ' + NEW + ' 40', text(LINES[:2]))
        self.assertEqual(m['other_bids'], [])

    def test_hop_numbers_without_dollar_are_no_bid(self):
        lines = (b'R:261231/1210Z @:MD3AAA.#TS3.DEU.EU #:20', b'R:261231/1200Z 7@MD4BBB.#TS4.DEU.EU')
        m = parse('FB B MD6USR EU ALL ' + NEW + ' 40', text(lines))
        self.assertEqual(m['other_bids'], [])
        self.assertEqual(parse_path_line(lines[0])['flagged_bid'], '')

    def test_case_and_once(self):
        from bbs.bbs_fwd_connection import other_bids
        data = [{'flagged_bid': 'x_md4bbb'}, {'flagged_bid': 'X_MD4BBB'}, {'flagged_bid': NEW.lower()}, {}]
        self.assertEqual(other_bids(NEW, data), ['X_MD4BBB'])

    def test_known_other_bid(self):
        from bbs.bbs_fwd_connection import known_other_bid
        class Bbs:
            @staticmethod
            def is_bid_in_db(bid):
                return '-' if bid == OLD else '+'
        self.assertEqual(known_other_bid(Bbs, {'other_bids': ['9_MD7BBB', OLD]}), OLD)
        self.assertEqual(known_other_bid(Bbs, {'other_bids': ['9_MD7BBB']}), '')
        self.assertEqual(known_other_bid(Bbs, {}), '')


class TestSession(SessionBase):
    """ PoPT is called by MD3AAA (text forward) """

    def box(self, have=()):
        box = Box('MD3AAA', have=have)
        box.bbs.note_rx_bid = lambda bid, ref=None: box.have.add(str(bid))
        box.bbs.passive_held_copy.return_value = 0
        return box

    def session(self, box, *props, mails=()):
        fwd, conn = self.called(box)
        self.feed(fwd, SID_FBB_B)
        take(conn)
        self.feed(fwd, proposals(*props))
        answer = take(conn)
        for mail in mails:
            self.feed(fwd, mail + b'\x1a\r')
        return answer

    def test_known_by_the_old_bid_not_stored_twice(self):
        box = self.box(have={OLD})
        self.assertEqual(b'FS +\r', self.session(box, b'FB B MD6USR EU ALL ' + NEW.encode() + b' 40', mails=[text()]))
        self.assertEqual(box.stored, [])
        self.assertIn(NEW, box.have)                                   # the next offer by NEW gets '-'
        self.assertTrue(self.session(box, b'FB B MD6USR EU ALL ' + NEW.encode() + b' 40').startswith(b'FS -\r'))

    def test_new_mail_stored_once_other_bid_known(self):
        box = self.box()
        self.session(box, b'FB B MD6USR EU ALL ' + NEW.encode() + b' 40', mails=[text()])
        self.assertEqual([m['bid'] for m in box.stored], [NEW])       # the proposal's BID counts
        self.assertEqual(box.stored[0]['other_bids'], [OLD])
        # no forward circle: the same mail offered back by its old BID (from another partner) gets '-'
        self.assertTrue(self.session(box, b'FB B MD6USR EU ALL ' + OLD.encode() + b' 40').startswith(b'FS -\r'))

    def test_both_bids_in_one_block(self):
        box = self.box()
        old_lines = (b'R:261231/1202Z @:MD2BBB.#TS2.DEU.EU #:3 $:' + OLD.encode(), LINES[2])
        answer = self.session(box, b'FB B MD6USR EU ALL ' + NEW.encode() + b' 40',
                              b'FB B MD6USR EU ALL ' + OLD.encode() + b' 40', mails=[text(), text(old_lines)])
        self.assertEqual(answer, b'FS ++\r')
        self.assertEqual([m['bid'] for m in box.stored], [NEW])

    def test_no_warning_for_the_handled_case(self):
        """ KOORDINATION>CORE-358: PoPT handles it - the lines of this case are INFO, WARNING only for faults """
        from unittest import mock
        box = self.box(have={OLD})
        old_lines = (b'R:261231/1202Z @:MD2BBB.#TS2.DEU.EU #:3 $:' + OLD.encode(), LINES[2])
        with mock.patch('bbs.bbs_fwd_connection.BBS_LOG') as log:
            self.session(box, b'FB B MD6USR EU ALL ' + NEW.encode() + b' 40',
                         b'FB B MD6USR EU ALL 12_MD5BBB 40', mails=[text(), text(old_lines + LINES[:1])])
        infos = ' '.join(str(c.args[0]) for c in log.info.call_args_list)
        self.assertIn('same mail as the known BID', infos)
        warnings = ' '.join(str(c.args[0]) for c in log.warning.call_args_list)
        for part in ('Two BIDs', 'Unsure BID', 'BID parsing', 'same mail'):
            self.assertNotIn(part, warnings)


if __name__ == '__main__':
    unittest.main()
