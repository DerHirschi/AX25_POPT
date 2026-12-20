""" F-A (FBB test, TESTBBS>BBS-8): a forwarded mail has exactly one blank line between the
header lines and the text, like FBB; the R: line uses an upper case 'Z'. Calls are invented. """
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import unittest

from bbs.bbs_fnc import join_fwd_header_text, build_msg_header, split_fwd_message

CRLF = b'\r\n'
HEAD = b'R:261219/2144Z @:MD4BBS.#TST.DEU.EU #:000001 $:000001MD4BBS\r\n\r\n' \
       b'From: MD4SYS@MD4BBS.#TST.DEU.EU\r\nTo  : MD1TA@MD1BBS.#TST.DEU.EU\r\n'
TEXT = b'Erster Absatz.\r\n\r\nZweiter Absatz.\r\n'


class TestBlankLine(unittest.TestCase):

    def test_one_blank_line_after_header_with_crlf(self):
        out = join_fwd_header_text(HEAD, TEXT)
        self.assertIn(b'MD1BBS.#TST.DEU.EU\r\n\r\nErster', out)
        self.assertNotIn(b'\r\n\r\n\r\nErster', out)

    def test_header_without_trailing_eol(self):
        self.assertEqual(join_fwd_header_text(HEAD, TEXT), join_fwd_header_text(HEAD.rstrip(CRLF), TEXT))

    def test_paragraphs_in_text_kept(self):
        self.assertTrue(join_fwd_header_text(HEAD, TEXT).endswith(TEXT))

    def test_popt_reads_it_back(self):
        parts = split_fwd_message(b'Titel\r\n' + join_fwd_header_text(HEAD, TEXT), CRLF)
        self.assertEqual(2, len(parts['head_lines']))
        self.assertEqual(TEXT, parts['body'])

    def test_built_header_then_one_blank_line(self):
        msg = dict(bid_mid='000001MD4BBS', mid=1, subject='Titel', header=b'', path='',
                   sender='MD4SYS', sender_bbs='MD4BBS.#TST.DEU.EU',
                   receiver='MD1TA', recipient_bbs='MD1BBS.#TST.DEU.EU')
        header = build_msg_header(msg, 'MD4BBS.#TST.DEU.EU')['header']
        out = join_fwd_header_text(header, TEXT)
        self.assertIn(b'To  : MD1TA@MD1BBS.#TST.DEU.EU\r\n\r\nErster', out)
        stamp = [line for line in header.split(CRLF) if line.startswith(b'R:')][0]
        self.assertEqual(b'Z', stamp[13:14])


if __name__ == '__main__':
    unittest.main()
