import cli  # noqa: F401
"""
GCV-101 (Jagd R83 J83-2, KOORDINATION>CORE-301): the side stop of the box (' # (A)=Cancel, (O)=continue without
stopping, (Return)=continue -->', op_prompt_0/1 in all languages) counted as a prompt: from page 2 of a mail on
there was no read window. Now the side stop keeps the window open, is never learnt, and the answer to it (Return,
A, O, R) is no 'other line of ours'.
"""
import time
import unittest
from unittest import mock

from ax25.ax25_l3 import ax25Connection
from ax25.ax25_l3.fwd_connect import is_side_stop
from cfg.string_tab import STR_TABLE
from fwd_connect_matrix import Link, START, TARGET


class SideStop(unittest.TestCase):
    def setUp(self):
        p = mock.patch.object(ax25Connection, 'LOG_BOOK')
        p.start()
        self.addCleanup(p.stop)

    def _page(self, answer, stop=' # (A)=Cancel, (O)=continue without stopping, (Return)=continue -->'):
        link = Link()
        link.hop(TARGET)
        link.send('R 12')
        link.rx(b'page one of the mail\r' + stop.encode('utf-8'))
        link.send(answer)
        link.rx(b'\r*** reconnected to NOA:MD2NOA\rrest of page two\r')
        return link

    def test_page_two_keeps_the_window(self):
        for answer in ('', 'O', 'o', 'R'):
            with self.subTest(answer=answer):
                link = self._page(answer)
                self.assertEqual(link.call(), TARGET)
                self.assertTrue(link.fwd.reading(time.time()))

    def test_every_language_of_the_box(self):
        for key in ('op_prompt_0', 'op_prompt_1'):
            for text in STR_TABLE[key]:
                with self.subTest(text=text):
                    self.assertTrue(is_side_stop(text.strip()))
                    self.assertEqual(self._page('', text.strip()).call(), TARGET)

    def test_never_learnt(self):
        link = Link()
        link.hop(TARGET)
        link.send('R 12')
        for _ in range(3):
            link.rx(b'page\r # (A)=Cancel, (R)=Read, (Return)=continue -->')
            link.send('')
        self.assertEqual(link.fwd.prompts.learnt, {})

    def test_side_stop_of_a_long_help_is_not_learnt(self):
        """ outside a read window too: else the learnt side stop would end the next read window """
        link = Link()
        link.hop(TARGET)
        for _ in range(2):
            link.send('H')
            link.rx(b'help page\r # (A)=Cancel, (O)=continue without stopping, (Return)=continue -->')
            link.send('A')
        self.assertEqual(link.fwd.prompts.learnt, {})
        link.send('R 12')
        link.rx(b'page\r # (A)=Cancel, (O)=continue without stopping, (Return)=continue -->')
        self.assertTrue(link.fwd.reading(time.time()))

    def test_a_command_after_the_side_stop_ends_the_window(self):
        """ counter-check: a whole command line is our next other line """
        link = self._page('K 12')
        self.assertFalse(link.fwd.reading(time.time()))

    def test_prompts_are_no_side_stop(self):
        for text in ('NOA:MD2NOA} ', '(12) MD4USR BBS> ', 'MD2NOA 12:03:44> ', '=>'):
            self.assertFalse(is_side_stop(text), text)

    def test_without_read_command_as_before(self):
        link = Link()
        link.hop(TARGET)
        link.rx(b'*** reconnected to NOA:MD2NOA\r')
        self.assertEqual(link.call(), START)


if __name__ == '__main__':
    unittest.main()
