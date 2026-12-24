"""KOORDINATION>BBS-80 (R49, DEV-GUI E8): bbs_fnc.parse_path_line must not log ERROR for short or odd R: lines of
foreign boxes; each part is found by its marker. Invented calls (MD<n>xxx)."""
import unittest

from bbs.bbs_fnc import parse_path_line
from tests.log_assert import assert_no_logs

FULL = b'R:231004/1739Z @:MD2BBS.#SAW.SAA.DEU.EU #:18122 [Ort] $:2620_MD5BBS'


class TestShortLines(unittest.TestCase):
    def test_short_or_broken_lines_no_error(self):
        for line in (b'R:231004/1739Z', b'R:231004/1739Z @:MD2BBS.#SAW.DEU.EU', b'R:', b'R: ', b'R:231004/1739Z x',
                     b'R:231004/1739Z #:12 $:1_MD5BBS', b'R:\xff\xfe @:'):
            with self.subTest(line=line), assert_no_logs(self, 'PoPT', 'ERROR'):
                parse_path_line(line)

    def test_without_host_skipped(self):
        with assert_no_logs(self, 'PoPT', 'ERROR'):
            self.assertEqual(parse_path_line(b'R:231004/1739Z'), {})
            self.assertEqual(parse_path_line(b'R:231004/1739Z #:12 $:1_MD5BBS'), {})

    def test_two_parts_taken_partly(self):
        with assert_no_logs(self, 'PoPT', 'ERROR'):
            got = parse_path_line(b'R:231004/1739Z @:MD2BBS.#SAW.DEU.EU')
        self.assertEqual((got['bbs_call'], got['bbs_address'], got['mid'], got['bid']),
                         ('MD2BBS', 'MD2BBS.#SAW.DEU.EU', '', ''))
        self.assertTrue(got['time_stamp'].endswith('-10-04 17:39:00'))


class TestBpqHostBid(unittest.TestCase):
    """ KOORDINATION>BBS-81: the BPQ form carries the BID in the host part and has no '$:' - an empty '$:' BID
        never replaces it """
    def test_host_bid_kept(self):
        for line in (b'R:231004/1112Z 2620@MD5BBS.#KEH.BAY.DEU.EU BPQK6.0.23',
                     b'R:231004/1112Z 2620@MD5BBS.#KEH.BAY.DEU.EU',
                     b'R:231004/1112Z   2620@MD5BBS.#KEH.BAY.DEU.EU   BPQK6.0.23  '):
            with self.subTest(line=line), assert_no_logs(self, 'PoPT', 'ERROR'):
                got = parse_path_line(line)
                self.assertEqual((got['bid'], got['bbs_call']), ('2620_MD5BBS', 'MD5BBS'))

    def test_flagged_bid_still_wins(self):
        got = parse_path_line(b'R:231004/1112Z 2620@MD5BBS.#KEH.BAY.DEU.EU $:777_MD7BBS')
        self.assertEqual(got['bid'], '777_MD7BBS')


class TestUnchanged(unittest.TestCase):
    def test_full_line(self):
        got = parse_path_line(FULL)
        self.assertEqual((got['bbs_call'], got['mid'], got['bid']), ('MD2BBS', '18122', '2620_MD5BBS'))

    def test_aligned_with_several_blanks(self):
        """ aligned R: lines (several blanks between the parts) keep their number and BID """
        got = parse_path_line(b'R:230303/1415Z @:MD2BBS.#SAW.SAA.DEU.EU #:12174 [Ort]         $:14786_MD6SAL')
        self.assertEqual((got['bbs_call'], got['mid'], got['bid']), ('MD2BBS', '12174', '14786_MD6SAL'))

    def test_not_a_stamp(self):
        self.assertEqual(parse_path_line(b'X:231004/1739Z @:MD2BBS'), {})


if __name__ == '__main__':
    unittest.main()
