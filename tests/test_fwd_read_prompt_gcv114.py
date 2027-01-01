import cli  # noqa: F401
"""
GCV-114 (false hit test F2, KOORDINATION>CORE-312): the read_back candidate of GCV-103 ('Returned to Node NOA:MD2NOA'
in a mail) was confirmed by a frame end in the mail text ('NOA:MD2NOA}' cut by paclen), and a text line naming the
box ('Msg #12 MD4USR> ') ended the read window. Now only the prompt of a hop confirms or ends: learnt, seen on that
hop before the read command (the box prompt the read command was typed at, RS-08), or a prompt that is only its call
('NOA:MD2NOA} ', 'MD2NOA 12:03:44>'); and only once its line ended (GCV-113). Our next line after such a prompt
takes the confirmed back line before our line counts.
"""
import time
import unittest
from unittest import mock

from ax25.ax25_l3 import ax25Connection
from ax25.ax25_l3.fwd_connect import is_call_prompt
from fwd_connect_matrix import Link, START, TARGET


class Base(unittest.TestCase):
    def setUp(self):
        p = mock.patch.object(ax25Connection, 'LOG_BOOK')
        p.start()
        self.addCleanup(p.stop)

    @staticmethod
    def reading_link(box_prompt=b''):
        link = Link()
        link.hop(TARGET)
        if box_prompt:
            link.rx(box_prompt)
        link.send('R 12')
        link.rx(b'line 1 of the mail\r')
        return link


class CallPrompt(unittest.TestCase):
    def test_shapes(self):
        for text, call, want in (('MD2NOA>', 'MD2NOA', True), ('NOA:MD2NOA}', 'MD2NOA', True),
                                 ('[MD2NOA]', 'MD2NOA', True), ('MD2NOA 12:03:44>', 'MD2NOA', True),
                                 ('(12) MD4USR BBS>', 'MD4USR', False), ('Msg #12 MD4USR>', 'MD4USR', False),
                                 ('NOA:MD2NOA}', 'MD4USR', False), ('MD2NOA-1>', 'MD2NOA', False)):
            self.assertEqual(is_call_prompt(text, call), want, (text, call))


class Bait(Base):
    def test_cut_alias_call_in_the_mail(self):
        """ F2, seed 20261231/bait/4/lesen/58 and /59 """
        for cut in (b'NOA:MD2NOA}', b'NOA:MD2NOA} '):
            with self.subTest(cut=cut):
                link = self.reading_link()
                link.rx(b'Re: node [MD7AB]\r\nReturned to Node NOA:MD2NOA\r\n' + cut)
                link.rx(b' Reconnected to MD2NOA\r\n')
                self.assertEqual(link.call(), TARGET)
                self.assertTrue(link.fwd.reading(time.time()))

    def test_text_line_naming_the_box(self):
        """ F2 'Koeder 3': 'Msg #12 MD4USR> ' at a frame end, then an end line """
        link = self.reading_link()
        link.rx(b'Msg #12 MD4USR> ')
        link.rx(b'\rLink to MD4USR lost\r*** MD4USR disconnected\r')
        self.assertEqual((link.call(), link.stack()), (TARGET, [START]))


class Genuine(Base):
    def test_box_prompt_seen_before_ends_the_window(self):
        """ RS-08: the box prompt the read command was typed at (seen once) ends the window """
        link = self.reading_link(b'(11) MD4USR BBS> ')
        link.rx(b'end\r(12) MD4USR BBS> ')
        link.rx(b'\r*** reconnected to MD2NOA\r')
        self.assertEqual(link.call(), START)

    def test_node_call_prompt_confirms_the_back_line(self):
        link = self.reading_link()
        link.rx(b'*** reconnected to NOA:MD2NOA\rNOA:MD2NOA} ')
        link.rx(b'\r')
        self.assertEqual((link.call(), link.stack()), (START, []))

    def test_our_line_takes_the_back_line_first(self):
        link = self.reading_link()
        link.rx(b'*** reconnected to NOA:MD2NOA\rNOA:MD2NOA} ')
        link.send('C MD5XYZ')
        self.assertEqual(link.call(), START)
        self.assertEqual(link.fwd.expect['target'], 'MD5XYZ')


if __name__ == '__main__':
    unittest.main()
