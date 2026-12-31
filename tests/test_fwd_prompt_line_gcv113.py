import cli  # noqa: F401
"""
GCV-113 (false hit test F1, rest of GCV-100, KOORDINATION>CORE-312): the box prompt '(12) MD4USR BBS> ' was still the
line in work, the mail was appended to it, and the frame was cut after 'From:'. The frame end looked like the
hop's prompt and ended the read window; a quoted 'Disconnected fm' / '*** reconnected to' further down then took
the hop back. Now a prompt counts only as the whole line: a line in work that had a prompt-shaped frame end and goes
on in a later frame is no prompt (only a space more: the same prompt, not counted again), and in the read window a
prompt ends it only once its line ended with it (the next data starts a new line) or our line answered it.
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

    def reading(self):
        return self.link.fwd.reading(time.time())


class PromptLine(Base):
    def test_mail_appended_to_the_open_prompt(self):
        """ F1: seed 20261231/rnd/1172 - the open box prompt, the mail behind it, cut after 'From:' """
        self.link.rx(b'\r(12) MD4USR BBS> ')
        self.link.send('R 12')
        self.link.rx(b'From:')
        self.assertTrue(self.reading())
        self.link.rx(b' MD5XYZ\rSubject: hi\rDisconnected fm MD4USR\r*** reconnected to MD2NOA\r')
        self.assertEqual((self.link.call(), self.link.stack()), (TARGET, [START]))

    def test_prompt_then_text_in_the_same_line(self):
        self.link.send('R 12')
        self.link.rx(b'text\rMD4USR> ')
        self.link.rx(b'quoted\rLink to MD4USR lost\r')
        self.assertTrue(self.reading())
        self.assertEqual(self.link.call(), TARGET)

    def test_a_space_more_is_the_same_prompt(self):
        """ F3 part: the same open line with a space more is not counted again (no learning on one prompt) """
        self.link.rx(b'\r(12) MD4USR BBS> ')
        self.link.rx(b' ')
        self.assertEqual(self.link.fwd.prompts.learnt, {})

    def test_line_end_after_the_prompt(self):
        self.link.send('R 12')
        self.link.rx(b'text\rMD4USR> ')
        self.assertTrue(self.reading())
        self.link.rx(b'\r*** reconnected to MD2NOA\r')
        self.assertFalse(self.reading())
        self.assertEqual(self.link.call(), START)

    def test_our_line_answers_the_prompt(self):
        self.link.send('R 12')
        self.link.rx(b'text\rMD4USR> ')
        self.link.send('R 13')                                  # read again: a new window
        self.assertTrue(self.reading())
        self.link.send('K 13')
        self.assertFalse(self.reading())

    def test_learning_counts_whole_lines(self):
        for n in (12, 13):
            self.link.rx(b'\r(%d) MD4USR BBS> ' % n)
        self.assertEqual(self.link.fwd.prompts.learnt, {TARGET: ['(#) MD4USR BBS>']})


if __name__ == '__main__':
    unittest.main()
