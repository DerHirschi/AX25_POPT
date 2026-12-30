"""
KOORDINATION>BBS-284/285, the findings of TestBBS's R: line corpus (tests/test_bbs_rlines_korpus_r82.py):
K1  a Latin-1 sign in an R: line (in the BID, 2 real mails) was lost: parse_path_line decoded ASCII with ignore, so
    the stored way and the forwarded line were changed. Now the line goes on byte for byte; the BID is read as before.
K2  'To: @BBS ... != proposal ..., using the proposal' is the specified way (3.4) - INFO, no WARNING.
K3  'r:' in lower case (spec 3.15.1: R: in any case) is an R: line in the receive parser too: not a title extra
    line, a hop of the way, the own R: line on top in the forward; a mail with only r: lines keeps its way and
    From: / To: stay out of the text.
Calls MD<n>xxx only.
"""
import cli  # noqa: F401  (import order)
import copy
import unittest

from bbs.bbs_fnc import build_msg_header, split_fwd_message
from bbs.bbs_fwd_connection import proposal_bbs
from bbs.bbs_path import is_stamp, parse_path_line
from test_bbs_rlines_korpus_r82 import OWN_ADDR, OWN_STAMP_RX, check_forward, mail, receive

LATIN = 'R:261227/1739Z @:MD2AAA.#TS1.DEU.EU #:18122 $:18122_MD2A\xd7A'
WAY = 'R:261227/1700Z @:MD2BBB.#TS1.DEU.EU #:5 $:5_MD2BBB'


class K1Latin1(unittest.TestCase):
    def test_path_line_kept(self):
        data = parse_path_line(LATIN.encode('latin-1'))
        self.assertEqual(data['path_str'], LATIN)
        self.assertEqual(data['bid'], '18122_MD2A\xd7A')                # BBS-287: latin-1 like a proposal's BID
        self.assertEqual(data['bbs_call'], 'MD2AAA')

    def test_received_and_forwarded_unchanged(self):
        got = receive(mail([LATIN, WAY]))
        self.assertEqual(got['path'], [LATIN, WAY])
        self.assertEqual(check_forward(got, 43), [])
        out = build_msg_header(copy.deepcopy(dict(got, mid=43)), OWN_ADDR, lambda _m: '')
        self.assertIn(LATIN.encode('latin-1') + b'\r\n', out['header'])

    def test_without_header_the_way_is_written_as_received(self):
        struc = dict(mid=44, bid_mid='44_MD9OWN', subject='Qtitel', header=b'', path=[LATIN, WAY],
                     sender='MD1SND', sender_bbs='MD2AAA', receiver='MD1RCV', recipient_bbs='MD7DST')
        out = build_msg_header(struc, OWN_ADDR, lambda _m: '')
        self.assertIn(LATIN.encode('latin-1') + b'\r\n', out['header'])

    def test_title_extra_line_with_an_old_ascii_way(self):
        """ a way stored before K1 (ASCII) still matches its header line: the own R: line under the extra line """
        got = receive(mail([LATIN, WAY], extra='Zweite Titelzeile'))
        got = dict(got, path=[p.encode('latin-1').decode('ascii', 'ignore') for p in got['path']])
        out = build_msg_header(copy.deepcopy(dict(got, mid=45)), OWN_ADDR, lambda _m: '')
        lines = out['header'].split(b'\r\n')
        self.assertEqual(lines[1], b'Zweite Titelzeile')
        self.assertTrue(OWN_STAMP_RX.match(lines[2].decode('latin-1')), lines[:3])


class BidLatin1(unittest.TestCase):
    """ KOORDINATION>BBS-287: the '$:' BID with a latin-1 sign is read as the BID - the same as the proposal's
        (prop_bid_ok takes printable latin-1), so the mail is recognized by it; a control sign still goes """
    FBB_FORMS = ('R:261227/1739Z @:MD2AAA.#TS1.DEU.EU #:18122 $:18122_MD2A\xd7A',
                 'R:261227/1739Z @:MD2AAA.#TS1.DEU.EU $:18122_MD2A\xd7A')

    def test_both_fbb_forms(self):
        for line in self.FBB_FORMS:
            with self.subTest(line=line):
                self.assertEqual(parse_path_line(line.encode('latin-1'))['bid'], '18122_MD2A\xd7A')

    def test_matches_the_proposal(self):
        from bbs.bbs_fwd_connection import parse_rx_mail
        from test_bbs_rlines_korpus_r82 import proposal, raw_mail
        for line in self.FBB_FORMS:
            with self.subTest(line=line):
                m = mail([line, WAY], bid='18122_MD2A\xd7A')
                headers = proposal(m)
                bid, path_data, _f, _b = parse_rx_mail(headers, raw_mail(m['header'], m['msg']), 'T ')
                self.assertEqual(bid, '18122_MD2A\xd7A')
                self.assertEqual(path_data[0]['bid'], bid)

    def test_counter_control_sign_never_in_a_bid(self):
        self.assertEqual(parse_path_line(b'R:261227/1739Z @:MD2AAA.#TS1.DEU.EU $:18122_MD2\x1aAA')['bid'],
                         '18122_MD2AA')


class K2Level(unittest.TestCase):
    def test_info_not_warning(self):
        with self.assertLogs('BBS', 'DEBUG') as logs:
            self.assertEqual(proposal_bbs('MD2XXX.#TS1.DEU.EU', 'MD7DST', 'T '), 'MD7DST')
        self.assertEqual([r.levelname for r in logs.records], ['INFO'])
        self.assertIn('using the proposal', logs.output[0])


class K3LowerCase(unittest.TestCase):
    LOW = WAY.replace('R:', 'r:')

    def test_is_stamp(self):
        for line in (b'R:2612', b'r:2612', 'r:2612', 'R:'):
            self.assertTrue(is_stamp(line), line)
        for line in (b'Re: x', b' R:', b'', 'From:'):
            self.assertFalse(is_stamp(line), line)

    def test_split_reads_r_lines(self):
        raw = b'Titel\r\nr:261227/1739Z @:MD2AAA.#TS1.DEU.EU #:1\r\n\r\nFrom: MD1SND@MD2AAA\r\nTo  : MD1RCV@MD7DST\r\n\r\nText'
        parts = split_fwd_message(raw, b'\r\n')
        self.assertEqual(parts['stamps'], [b'r:261227/1739Z @:MD2AAA.#TS1.DEU.EU #:1'])
        self.assertEqual(parts['body'], b'Text')
        self.assertNotIn(b'From:', parts['body'])

    def test_only_lower_case_lines_keep_the_way(self):
        got = receive(mail([self.LOW, self.LOW.replace('MD2BBB', 'MD2CCC').replace('1700Z', '1600Z')]))
        self.assertEqual(len(got['path']), 2)
        self.assertEqual([a.split('.')[0] for a, _ts in got['fwd_path']], ['MD2BBB', 'MD2CCC'])
        self.assertTrue(got['sender'] and got['receiver'])

    def test_counter_upper_case_as_before(self):
        got = receive(mail([WAY]))
        self.assertEqual(got['path'], [WAY])
        self.assertEqual(parse_path_line(WAY.encode())['bid'], '5_MD2BBB')


if __name__ == '__main__':
    unittest.main()
