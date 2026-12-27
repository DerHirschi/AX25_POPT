"""R72 hunt (DEV-BBS), SECURITY>BBS-83 KANN 1: the size of a forward proposal only as ASCII digits.

int() and str.isdigit() also take '+1', ' 1', '1_000', '²' and the digits of other scripts ('٣', '３'). With the
bound of 2 MiB (02e8a7bdd) that was harmless; the proposal parser is strict now: the FA/FB field 6
(bbs_fnc.parse_forward_header) and rx_size of the session and the passive forward. Calls MD<n>xxx."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import unittest

from bbs.bbs_fnc import parse_forward_header
from bbs.bbs_fwd_connection import rx_size

ODD = ('+1', '1_000', '²', '٣٣', '３', '1e3', '-5', '0x10', '1.5')


def header(size):
    return f'FA P MD5USR MD2BBS MD6USR 12345_MD5BBS {size}'


class TestParser(unittest.TestCase):
    def test_ascii_digits_taken(self):
        for size in ('0', '7', '1000', '999999999'):
            with self.subTest(size=size):
                self.assertEqual(parse_forward_header(header(size))['message_size'], size)

    def test_other_forms_refused(self):
        for size in ODD + ('1234567890',):
            with self.subTest(size=size):
                self.assertIsNone(parse_forward_header(header(size)))


class TestRxSize(unittest.TestCase):
    def test_numbers(self):
        self.assertEqual(rx_size({'message_size': '1000'}), 1000)
        self.assertEqual(rx_size({'message_size': 1000}), 1000)
        self.assertEqual(rx_size({'message_size': ' 42 '}), 42)            # blanks around, as before
        self.assertEqual(rx_size({}), 0)
        self.assertEqual(rx_size({'message_size': ''}), 0)
        self.assertEqual(rx_size(None), 0)

    def test_other_forms_are_no_number(self):
        for size in ODD:
            with self.subTest(size=size):
                self.assertEqual(rx_size({'message_size': size}), -1)


if __name__ == '__main__':
    unittest.main()
