"""GCV-52 (Testwache, KOORDINATION>BBS-308, 31.12.): at the first contact with the box the C-text ended without a CR
right before the language menu ('...greetingPlease choose a language.'). The menu starts on a line of its own now;
a C-text that ends with CR or LF gets no second one, an empty C-text none at all. Invented calls MD<n>xxx only."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import unittest
from unittest import mock

from cli.cli_frontends import cliBOX
from test_cli_guest_userdb import TestGuestBoxRegistration


class TestCTextBeforeTheMenu(unittest.TestCase):
    _box = TestGuestBoxRegistration._box

    def first_contact(self, c_text: str) -> str:
        c, sent = self._box(False)
        c._c_text = c_text
        c._s0()
        return b''.join(sent).decode('utf-8', 'ignore'), c._getTabStr_CLI('bbs_new_user_reg0')

    def test_menu_on_its_own_line(self):
        # the output turns LF into CR (send_output), so an LF at the end shows as the CR there
        for c_text, want in (('Moin, greeting', 'Moin, greeting\r'), ('greeting\r', 'greeting\r'),
                             ('greeting\n', 'greeting\r')):
            out, menu = self.first_contact(c_text)
            with self.subTest(c_text=c_text):
                self.assertIn(want + menu, out)
                self.assertNotIn(want + '\r' + menu, out)            # no blank line added

    def test_x10(self):
        for i in range(10):
            out, menu = self.first_contact(f'MD{i % 9 + 1}BOX text {i}')
            with self.subTest(i=i):
                self.assertIn(f'MD{i % 9 + 1}BOX text {i}\r{menu}', out)

    def test_counter_check_the_old_join(self):
        with mock.patch.object(cliBOX, 'line_ended', lambda text: text):
            out, menu = self.first_contact('greeting')
        self.assertIn('greeting' + menu, out)                         # what the Testwache saw

    def test_helper(self):
        self.assertEqual(cliBOX.line_ended(''), '')
        self.assertEqual(cliBOX.line_ended('a'), 'a\r')
        self.assertEqual(cliBOX.line_ended('a\r'), 'a\r')
        self.assertEqual(cliBOX.line_ended('a\n'), 'a\n')


if __name__ == '__main__':
    unittest.main()
