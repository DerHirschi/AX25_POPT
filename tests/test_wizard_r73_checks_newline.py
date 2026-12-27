"""
R73 (Testwache RE_MATCH_DOLLAR_R72, KOORDINATION): core/wizard/checks.py matched with '^...$', which lets a trailing
'\\n' through. Now re.fullmatch; one test with '\\n' per pattern. Found on the way: a host label 'a\\n' (inside the
host, so strip() did not take it) passed as a valid label.
"""
import unittest
from unittest import mock

from core.wizard import checks


class TestCallPattern(unittest.TestCase):
    def test_newline_is_cleaned_first(self):
        self.assertTrue(checks.is_valid_call('MD1ABC\n'))        # clean_call removes it before the pattern

    def test_pattern_itself_refuses_a_trailing_newline(self):
        with mock.patch.object(checks, 'clean_call', side_effect=lambda c: str(c)):
            self.assertFalse(checks.is_valid_call('MD1ABC\n'))   # '^[A-Z0-9-]+$' let it through
            self.assertTrue(checks.is_valid_call('MD1ABC'))


class TestHostPatterns(unittest.TestCase):
    def test_label_with_newline(self):
        self.assertFalse(checks.is_valid_host('a\n.example.org'))     # was True
        self.assertFalse(checks.is_valid_host('host\n.example.org'))
        self.assertTrue(checks.is_valid_host('host.example.org'))

    def test_digits_with_newline(self):
        # '^[0-9.]+$' (looks like IPv4, but is none): a trailing '\n' of the whole host goes with strip(); inside,
        # a digits label with '\n' is refused as well
        self.assertFalse(checks.is_valid_host('192.0.2\n.300'))
        self.assertTrue(checks.is_valid_host('192.0.2.1\n'))         # strip(), then a real address
        self.assertFalse(checks.is_valid_host('192.0.2.300\n'))      # strip(), digits only: no host
        with mock.patch.object(checks.re, 'fullmatch', wraps=checks.re.fullmatch) as fm:
            checks.is_valid_host('192.0.2.300')
        self.assertIn(mock.call(r'[0-9.]+', '192.0.2.300'), fm.call_args_list)


if __name__ == '__main__':
    unittest.main()
