import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""R73 RE-DOLLAR (KOORDINATION, list RE_MATCH_DOLLAR_R72): the call, call-SSID and hours patterns of cfg/ft_cfg.py
are full matches - with re.match and '$' a trailing newline passed. The callers strip their input today; the patterns
are checked on their own as well. Calls invented (MD<n>xxx).
"""
import unittest

from cfg import ft_cfg as fc


class TestFullMatch(unittest.TestCase):
    def test_patterns_refuse_a_trailing_newline(self):
        for rx, good in ((fc._CALL_RE, 'MD1ABC'), (fc._CALL_SSID_RE, 'MD1ABC-15'), (fc._HOURS_RE, '06-22')):
            with self.subTest(pattern=rx.pattern):
                self.assertIsNotNone(rx.fullmatch(good))
                self.assertIsNone(rx.fullmatch(good + '\n'))
                self.assertIsNone(rx.fullmatch(good + 'X\n'))

    def test_callers(self):
        self.assertEqual(fc.base_call('md1abc-7'), 'MD1ABC')
        self.assertEqual(fc.base_call('1234'), '', 'a letter is needed')
        self.assertTrue(fc.hours_ok('06-22'))
        self.assertFalse(fc.hours_ok('06-25'))
        self.assertEqual(fc.tx_path('md1abc-15 md2xyz'), 'MD1ABC-15 MD2XYZ')
        self.assertEqual(fc.tx_path('MD1ABC-16'), '')
        self.assertEqual(fc.dest_entries(['md3tnn=md3tnn-11', 'MD4X=MD4X-99']), ['MD3TNN=MD3TNN-11'])

    def test_no_dollar_left(self):
        for rx in (fc._CALL_RE, fc._CALL_SSID_RE, fc._HOURS_RE):
            self.assertFalse(rx.pattern.endswith('$'), rx.pattern)


if __name__ == '__main__':
    unittest.main()
