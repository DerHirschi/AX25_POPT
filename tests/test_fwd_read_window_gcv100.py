import cli  # noqa: F401
"""
GCV-100 (Jagd R83 J83-1, KOORDINATION>CORE-301): a frame end on ':', '?' or '>' ended the read window (7b). A mail
text cut by paclen ('see https:', 'Subject:', 'what do you think?') opened the way for a quoted reconnect / end line
further down: the channel jumped from the BBS back to the node. Now in the read window only a prompt naming the
current call or a learnt prompt of a hop of the link ends it, never a bare frame end in the middle of the text.
"""
import time
import unittest
from unittest import mock

from ax25.ax25_l3 import ax25Connection
from fwd_connect_matrix import Link, START, TARGET


class Base(unittest.TestCase):
    def setUp(self):
        p = mock.patch.object(ax25Connection, 'LOG_BOOK')
        p.start()
        self.addCleanup(p.stop)
        self.link = Link()
        self.link.hop(TARGET)
        self.link.send('R 12')

    def reading(self):
        return self.link.fwd.reading(time.time())


class TextFrameEnds(Base):
    def test_cut_mail_text_keeps_the_window(self):
        for first, second in ((b'Hello all,\rsee https:', b'//example.org/x\r*** reconnected to NOA:MD2NOA\rbye\r'),
                              (b'Hello all,\rwhat do you think?', b'\r*** reconnected to NOA:MD2NOA\r'),
                              (b'From: MD5XYZ\rSubject:', b' test\rDisconnected fm MD4USR\r'),
                              (b'see list #', b'3\r*** reconnected to MD2NOA\r'),
                              (b'quote >', b'> text\rLink to MD4USR lost\r')):
            with self.subTest(first=first):
                self.setUp()
                self.link.rx(first)
                self.assertTrue(self.reading())
                self.link.rx(second)
                self.assertEqual(self.link.call(), TARGET)
                self.assertEqual(self.link.stack(), [START])

    def test_prompt_naming_the_box_ends_the_window(self):
        """ counter-check: the call prompt of the box ends the window once its line ended (GCV-113/114), a back
            line after it counts """
        self.link.rx(b'end of the mail\rMD4USR> ')
        self.assertTrue(self.reading())                         # its line may go on (mail text)
        self.link.rx(b'\r*** reconnected to NOA:MD2NOA\r')
        self.assertFalse(self.reading())
        self.assertEqual(self.link.call(), START)

    def test_text_naming_the_box_is_no_prompt(self):
        """ GCV-114: a text line that names the box ('(12) MD4USR BBS> ' not learnt, 'Msg #12 MD4USR> ') is no
            prompt of the hop: the window stays """
        for text in (b'end of the mail\r(12) MD4USR BBS> ', b'Msg #12 MD4USR> '):
            with self.subTest(text=text):
                self.setUp()
                self.link.rx(text)
                self.link.rx(b'\rLink to MD4USR lost\r')
                self.assertTrue(self.reading())
                self.assertEqual(self.link.call(), TARGET)

    def test_learnt_prompt_ends_the_window(self):
        link = Link()
        with mock.patch.object(ax25Connection, 'LOG_BOOK'):
            link.hop(TARGET)
            for _ in range(2):
                link.send('S')
                link.rx(b'ok\rBOX> ')
            self.assertTrue(link.fwd.prompts.matches(TARGET, 'BOX>'))
            link.send('R 1')
            link.rx(b'text with a colon:')
            self.assertTrue(link.fwd.reading(time.time()))
            link.rx(b'\rmore\rBOX> ')
            self.assertTrue(link.fwd.reading(time.time()))     # GCV-113: only once its line ended
            link.rx(b'\r')
            self.assertFalse(link.fwd.reading(time.time()))

    def test_mail_text_is_not_learnt_in_the_window(self):
        for _ in range(3):
            self.link.rx(b'line\rSubject:')
            self.link.rx(b' x\r')
        self.assertEqual(self.link.fwd.prompts.learnt, {})
        self.assertTrue(self.reading())

    def test_our_next_line_still_ends_it(self):
        self.link.rx(b'text:')
        self.link.send('K 12')
        self.assertFalse(self.reading())


if __name__ == '__main__':
    unittest.main()
