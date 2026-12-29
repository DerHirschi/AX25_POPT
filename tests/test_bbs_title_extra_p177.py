""" PRIO 177 F1 (KOORDINATION>BBS-231, bbs_forward.md 3.4): a received mail with one title extra line before its
R: lines (a title on two lines) keeps its way: today's parser read path [] and no sender box for it (replay of a
real box: 3 mails each in old and new). At most one extra line, only when the next line is a readable R: line;
the extra line stays in the header, and on forward the own R: line comes after it. Calls are invented. """
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import unittest

from bbs.bbs_fnc import build_msg_header, r_hops, split_fwd_message, title_extra_at
from bbs.bbs_fwd_connection import parse_rx_mail
from bbs.bbs_fnc import parse_forward_header

CR = b'\r'
R1 = b'R:261228/2019z @:MD3BBS.#AB.DEU.EU $:MD2ACB'
R2 = b'R:261228/2019z @:MD7BBS.#CD.DEU.EU [Q3] obcm2.0.3'
HEAD = [b'From: MD9OP @ MD7BBS.#CD.DEU.EU', b'To:   MD7US @ MD1BBS.#EF.DEU.EU']


def mail(*top):
    return CR.join(list(top) + [R1, R2] + HEAD + [b'', b'Text.', b''])


class TestSplit(unittest.TestCase):
    def test_one_extra_line_keeps_the_r_lines(self):
        parts = split_fwd_message(mail(b'Re: Re: Treffen', b'jw: jw: Treffen'), CR)
        self.assertEqual(parts['subject'], b'Re: Re: Treffen')
        self.assertEqual(parts['title_extra'], b'jw: jw: Treffen')
        self.assertEqual(parts['stamps'], [R1, R2])
        self.assertEqual(parts['head_lines'], HEAD)
        self.assertEqual(parts['body'], b'Text.' + CR)
        self.assertTrue(parts['header'].startswith(b'Re: Re: Treffen\rjw: jw: Treffen\r' + R1))

    def test_without_extra_line_as_before(self):
        parts = split_fwd_message(mail(b'Treffen'), CR)
        self.assertEqual((parts['title_extra'], parts['stamps']), (b'', [R1, R2]))

    def test_two_extra_lines_no_r_block(self):
        parts = split_fwd_message(mail(b'Treffen', b'eins', b'zwei'), CR)
        self.assertEqual((parts['title_extra'], parts['stamps']), (b'', []))

    def test_a_text_line_starting_with_r_is_no_stamp(self):
        msg = CR.join([b'Treffen', b'Hallo', b'R: bitte zurueck', b'', b'Text.'])
        parts = split_fwd_message(msg, CR)
        self.assertEqual((parts['title_extra'], parts['stamps']), (b'', []))
        self.assertFalse(title_extra_at([b'T', b'Hallo', b'R: bitte zurueck']))

    def test_blank_or_stamp_line_1_is_no_extra_line(self):
        self.assertFalse(title_extra_at([b'T', b'', R1]))
        self.assertFalse(title_extra_at([b'T', R2, R1]))
        self.assertTrue(title_extra_at(['T', 'x', R1.decode()]))


class TestReceive(unittest.TestCase):
    def test_way_and_sender_box_read(self):
        hdr = parse_forward_header('FB P MD9OP MD1BBS MD7US MD2ACB 100')
        hdr.update(hold=False, bin_mode=False)
        headers = {'MD2ACB': hdr}
        parse_rx_mail(headers, mail(b'Treffen', b'Fortsetzung'), 'T ')
        got = headers['MD2ACB']
        self.assertEqual([c for c, _a, _t in r_hops(got['path'])], ['MD3BBS', 'MD7BBS'])
        self.assertEqual(got['sender_bbs'], 'MD7BBS.#CD.DEU.EU')


class TestForwardHeader(unittest.TestCase):
    def test_own_r_line_after_the_extra_line(self):
        stored = b'\n'.join([b'Treffen', b'Fortsetzung', R1, R2] + HEAD)
        msg = dict(bid_mid='MD2ACB', mid=7, subject='Treffen', header=stored, path=[R1.decode(), R2.decode()],
                   sender='MD9OP', sender_bbs='MD7BBS.#CD.DEU.EU', receiver='MD7US', recipient_bbs='MD1BBS.#EF.DEU.EU')
        lines = build_msg_header(msg, 'MD5BBS.#GH.DEU.EU')['header'].split(b'\r\n')
        self.assertEqual(lines[:2], [b'Treffen', b'Fortsetzung'])
        self.assertTrue(lines[2].startswith(b'R:') and b'@:MD5BBS.#GH.DEU.EU' in lines[2], lines[2])
        self.assertEqual(lines[3:5], [R1, R2])
        # the next box reads the whole way again
        again = split_fwd_message(b'\r'.join(lines + [b'', b'Text.']), b'\r')
        self.assertEqual([c for c, _a, _t in r_hops(again['stamps'])], ['MD5BBS', 'MD3BBS', 'MD7BBS'])

    def test_local_mail_quoted_r_line_not_a_way(self):
        """ SECURITY>BBS-113 SOLL: a header of a mail written here never moves the own R: line - a text line and
            a quoted R: line in it (stored way empty) keep the own R: line right under the title """
        stored = b'\n'.join([b'Antwort', b'Du schriebst:', R1] + HEAD)
        msg = dict(bid_mid='MD2ACB', mid=7, subject='Antwort', header=stored, path=[],
                   sender='MD9OP', sender_bbs='MD5BBS.#GH.DEU.EU', receiver='MD7US', recipient_bbs='MD1BBS.#EF.DEU.EU')
        lines = build_msg_header(msg, 'MD5BBS.#GH.DEU.EU')['header'].split(b'\r\n')
        self.assertEqual(lines[0], b'Antwort')
        self.assertTrue(lines[1].startswith(b'R:') and b'@:MD5BBS' in lines[1], lines[1])
        self.assertEqual(lines[2], b'Du schriebst:')
        # the next box reads only our R: line as the way, the quote is no hop
        again = split_fwd_message(b'\r'.join(lines + [b'', b'Text.']), b'\r')
        self.assertEqual([c for c, _a, _t in r_hops(again['stamps'])], ['MD5BBS'])

    def test_stored_way_other_than_line_2_not_moved(self):
        stored = b'\n'.join([b'Treffen', b'Fortsetzung', R1, R2] + HEAD)
        msg = dict(bid_mid='MD2ACB', mid=7, subject='Treffen', header=stored, path=[R2.decode()],
                   sender='MD9OP', sender_bbs='MD7BBS.#CD.DEU.EU', receiver='MD7US', recipient_bbs='MD1BBS.#EF.DEU.EU')
        lines = build_msg_header(msg, 'MD5BBS.#GH.DEU.EU')['header'].split(b'\r\n')
        self.assertTrue(lines[1].startswith(b'R:'), lines[1])

    def test_local_mail_text_never_in_the_header(self):
        """ a mail written here: the header is built from the title, the own R: line and From/To - the text (with
            its quoted R: line) stays in the text; a later forward of that header keeps the form """
        msg = dict(bid_mid='', mid=8, subject='Antwort', header=b'', path='', msg=b'Du schriebst:\r' + R1 + b'\r',
                   sender='MD9OP', sender_bbs='MD5BBS.#GH.DEU.EU', receiver='MD7US', recipient_bbs='MD1BBS.#EF.DEU.EU')
        built = build_msg_header(dict(msg), 'MD5BBS.#GH.DEU.EU', lambda _mid: '000008MD5BBS')
        self.assertNotIn(b'Du schriebst', built['header'])
        self.assertNotIn(R1, built['header'])
        again = build_msg_header(dict(msg, header=built['header'], path=built['path'], bid_mid='000008MD5BBS'),
                                 'MD6BBS.#IJ.DEU.EU')['header'].split(b'\r\n')
        self.assertTrue(again[1].startswith(b'R:') and b'@:MD6BBS' in again[1], again[:3])
        self.assertTrue(again[2].startswith(b'R:') and b'@:MD5BBS' in again[2], again[:3])

    def test_without_extra_line_own_r_line_under_the_title(self):
        stored = b'\n'.join([b'Treffen', R1, R2] + HEAD)
        msg = dict(bid_mid='MD2ACB', mid=7, subject='Treffen', header=stored, path=[R1.decode(), R2.decode()],
                   sender='MD9OP', sender_bbs='MD7BBS.#CD.DEU.EU', receiver='MD7US', recipient_bbs='MD1BBS.#EF.DEU.EU')
        lines = build_msg_header(msg, 'MD5BBS.#GH.DEU.EU')['header'].split(b'\r\n')
        self.assertEqual(lines[0], b'Treffen')
        self.assertTrue(lines[1].startswith(b'R:'))
        self.assertEqual(lines[2:4], [R1, R2])


if __name__ == '__main__':
    unittest.main()
