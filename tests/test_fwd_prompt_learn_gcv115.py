import cli  # noqa: F401
"""
GCV-115 (false hit test F3, KOORDINATION>CORE-312): PromptBook learnt in the read window - frame ends of the mail
('To:', 'Subject:', '(#) MD4USR BBS> From:') and random bytes with control characters (':e\\x1fu0B\\x1c$'). Now in the
read window nothing is learnt, and a frame end with control characters is never a prompt (not learnt, it ends no
window, confirms nothing).
"""
import time
import unittest
from unittest import mock

from ax25.ax25_l3 import ax25Connection
from ax25.ax25_l3.fwd_connect import prompt_shape
from fwd_connect_matrix import Link, TARGET


class Learn(unittest.TestCase):
    def setUp(self):
        p = mock.patch.object(ax25Connection, 'LOG_BOOK')
        p.start()
        self.addCleanup(p.stop)
        self.link = Link()
        self.link.hop(TARGET)

    def test_control_characters_are_no_prompt(self):
        for text in (b':e\x1fu0B\x1c$', b'MD4USR\x07> ', b'(12) MD4USR\x1b[0m BBS> ', b'ok\x7f>'):
            with self.subTest(text=text):
                self.assertIsNone(prompt_shape(text))

    def test_control_characters_never_learnt(self):
        for _ in range(3):
            self.link.rx(b'line\r:e\x1fu0B\x1c$')
        self.assertEqual(self.link.fwd.prompts.learnt, {})

    def test_nothing_learnt_in_the_read_window(self):
        self.link.send('R 12')
        for _ in range(3):
            self.link.rx(b'\r(12) MD4USR BBS> From:')
            self.link.send('R 12')
        self.assertEqual(self.link.fwd.prompts.learnt, {})
        self.assertEqual(self.link.fwd.prompts.seen, {})

    def test_counter_check_learnt_outside(self):
        for n in (12, 13):
            self.link.rx(b'\r(%d) MD4USR BBS> ' % n)
        self.assertEqual(self.link.fwd.prompts.learnt, {TARGET: ['(#) MD4USR BBS>']})
        self.assertFalse(self.link.fwd.reading(time.time()))


if __name__ == '__main__':
    unittest.main()
