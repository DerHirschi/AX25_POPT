"""
R73 RE-DOLLAR, addendum (RE_MATCH_DOLLAR_R72 'Nachtrag'): the patterns of web/ (api_mail TOKEN_RE and FIELD_RE,
api_map ICON_RE, auth _BASE_CALL_RE, server _LENGTH_RE, static_files _NAME_RE) and fnc/ (loc_fnc _LOCATOR_RE,
one_wire_fnc _DEVICE_ID, str_fnc _DELTA_STR) end in \\Z. A trailing '\\n' no longer passes; _DELTA_STR keeps
taking white space at the end (its '\\s*' does that on purpose).
"""
import unittest

from re_dollar_helper import check_patterns

CASES = (
    ('web.api_mail', 'TOKEN_RE', 'A' * 32),
    ('web.api_mail', 'FIELD_RE', 'MD1ABC @ JO62'),
    ('web.api_map', 'ICON_RE', '1-23.png'),
    ('web.auth', '_BASE_CALL_RE', 'MD1ABC'),
    ('web.server', '_LENGTH_RE', '1024'),
    ('web.static_files', '_NAME_RE', 'popt.css'),
    ('fnc.loc_fnc', '_LOCATOR_RE', 'JO62QM'),
    ('fnc.one_wire_fnc', '_DEVICE_ID', '28-0000075a1b2c'),
)


class Patterns(unittest.TestCase):
    def test_trailing_newline(self):
        check_patterns(self, CASES)


class Behaviour(unittest.TestCase):
    def test_base_call(self):
        from web.auth import _BASE_CALL_RE
        self.assertIsNone(_BASE_CALL_RE.match('MD1AB\n'))

    def test_device_id(self):
        from fnc.one_wire_fnc import is_1wire_device_id
        self.assertTrue(is_1wire_device_id('28-0000075a1b2c'))
        self.assertFalse(is_1wire_device_id('28-0000075a1b2c\n'))

    def test_delta_keeps_trailing_white_space(self):
        from fnc import str_fnc
        self.assertEqual(str_fnc._DELTA_STR.match('1 day, 1:02:03\n').groups(), ('1', '1', '02', '03'))
        self.assertIsNone(str_fnc._DELTA_STR.match('1:02:03\nx'))


if __name__ == '__main__':
    unittest.main()
