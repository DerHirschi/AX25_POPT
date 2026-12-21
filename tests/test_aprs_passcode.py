"""passcode_matches (PLAN-WIZARD W4): bool only, invalid input -> False. Invented calls MD<n>xxx."""
import unittest

import aprslib

from ax25aprs.aprs_passcode import passcode_matches


class TestPasscodeMatches(unittest.TestCase):

    def test_match_with_ssid_case_and_text(self):
        code = aprslib.passcode('MD1AAA')
        self.assertTrue(passcode_matches('MD1AAA', code))
        self.assertTrue(passcode_matches('md1aaa-10', str(code)))
        self.assertTrue(passcode_matches(' MD1AAA ', f' {code} '))

    def test_no_match_and_invalid(self):
        code = aprslib.passcode('MD1AAA')
        self.assertFalse(passcode_matches('MD1AAA', (code + 1) % 0x8000))
        self.assertFalse(passcode_matches('MD3XYZ', code))
        for bad_call, bad_code in (('MD1AAA', '-1'), ('MD1AAA', ''), ('MD1AAA', None), ('MD1AAA', 'abc'),
                                   ('MD1AAA', '1.5'), ('', code), (None, code), ('MD1/AAA', code)):
            with self.subTest(call=bad_call, code=bad_code):
                self.assertIs(passcode_matches(bad_call, bad_code), False)


if __name__ == '__main__':
    unittest.main()
