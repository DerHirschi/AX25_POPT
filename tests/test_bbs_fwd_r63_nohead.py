"""
R63 (KOORDINATION, live log 2.127.71, 25.12. 03:40, anonymised): a mail by forward whose text has no From:/To:
and R: lines of several hops without '$:'. The log showed twice 'Stamp BID != Last Stamp BID: <bid> != <bid>'
(the same value: the new stamp BID was printed against itself) and 'ValueError: from_address split @' /
'to_address split @' (empty addresses). The mail itself was stored with the proposal's fields (BBS-106); the
lines were noise. Now: the BID found is logged against the stamp BID (debug, a hop's own number differs by
design), no From:/To: means 'using the proposal' (info), a BID loses control characters. Replay with invented
calls MD<n>xxx; the session test checks the mail is stored, never lost.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import logging
import unittest
from unittest import mock

from bbs.bbs_path import parse_path_bid, parse_path_line
from test_bbs_fwd_no_fromto import CR, SID_FBB_B, SessionBase, parse, proposals, take

PROP = 'FB P MD4BBB MD7BOX MD5ABC 4711_MD3AAA 245'
# two hops without '$:': each R: line's BID is built from that hop's own number (nr@BBS, #:nr)
R_HOP2 = b'R:261225/0338z 3301@MD3AAA.#TST.DEU.EU [Test] LT:007'
R_HOP1 = b'R:261225/0330z @:MD6CCC.#XYZ.DEU.EU #:812 [Box]'
TEXT = CR.join([b'Treffen', R_HOP2, R_HOP1, b'', b'Hallo, bis Samstag.', b''])


class TestParse(unittest.TestCase):
    def test_no_head_lines_proposal_used_no_warning(self):
        with mock.patch('bbs.bbs_fwd_connection.BBS_LOG') as log:
            m = parse(PROP, TEXT)
        self.assertEqual(('MD4BBB', 'MD5ABC', 'MD7BOX'), (m['sender'], m['receiver'], m['recipient_bbs']))
        self.assertEqual('MD6CCC.#XYZ.DEU.EU', m['sender_bbs'])            # the lowest R: line
        self.assertEqual('4711_MD3AAA', m['bid'])                          # the proposal's
        self.assertIn('Hallo, bis Samstag.', m['msg'].decode())
        self.assertEqual([], log.warning.call_args_list)
        self.assertEqual([], log.error.call_args_list)
        self.assertTrue(any('using the proposal' in c[0][0] for c in log.info.call_args_list))

    def test_bid_log_shows_both_values(self):
        with mock.patch('bbs.bbs_fwd_connection.BBS_LOG') as log:
            parse('FB P MD4BBB MD7BOX MD5ABC 3301_MD3AAA 245', TEXT)
        lines = [c[0][0] for c in log.debug.call_args_list if 'differs' in c[0][0]]
        self.assertEqual(1, len(lines), lines)
        self.assertIn("'812_MD6CCC'", lines[0])
        self.assertIn("'3301_MD3AAA'", lines[0])

    def test_two_at_signs_split_once(self):
        logging.disable(logging.CRITICAL)
        self.addCleanup(logging.disable, logging.NOTSET)
        m = parse(PROP, CR.join([b'T', R_HOP2, b'From: MD4BBB@MD3AAA.#TST.DEU.EU',
                                 b'To  : MD5ABC@MD7BOX@X', b'', b'x']))
        self.assertEqual(('MD4BBB', 'MD5ABC'), (m['sender'], m['receiver']))

    def test_bid_without_control_characters(self):
        self.assertEqual('4711_MD3AAA', parse_path_bid(b'$:4711_MD3AAA\x07'))
        line = parse_path_line(b'R:261225/0338z @:MD3AAA.#TST.DEU.EU $:4711_MD3AAA\x00')
        self.assertEqual('4711_MD3AAA', line['bid'])


class TestSessionStored(SessionBase):
    def test_mail_without_head_lines_is_stored(self):
        from test_bbs_fwd_w0rli_flow import Box, link
        from bbs.bbs_fwd_connection import BBSConnection
        box = Box('MD3AAA', fwd_cfg={'bin_mode': False})
        box.bbs.get_pms_cfg.return_value = {'bin_mode': False}
        conn = link(box.partner)
        fwd = BBSConnection(box.bbs, conn, tx=False)
        conn.bbs_connection = fwd
        self.feed(fwd, SID_FBB_B)
        take(conn)
        self.feed(fwd, proposals(PROP.encode()))
        self.assertEqual(b'FS +\r', take(conn))
        self.feed(fwd, TEXT + b'\x1a\r')
        self.assertEqual([('4711_MD3AAA', 'MD5ABC', 'MD7BOX')],
                         [(m['bid'], m['receiver'], m['recipient_bbs']) for m in box.stored])
        self.assertEqual(0, box.errors())


if __name__ == '__main__':
    unittest.main()
