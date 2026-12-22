"""
core/call_pattern: one wildcard syntax for the station alarm lists and the call block lists (F6, section 3a/3b).
"""
import unittest

from core.call_pattern import CallPatterns, list_verdict, normalize_pattern, specificity


class NormalizeTest(unittest.TestCase):

    def test_valid(self):
        for raw, want in ((' dl* ', 'DL*'), ('*-15', '*-15'), ('md1abc', 'MD1ABC'), ('MD1AB?', 'MD1AB?'),
                          ('MD1ABC-7', 'MD1ABC-7'), ('MD?*', 'MD?*')):
            self.assertEqual(normalize_pattern(raw), want, raw)

    def test_refused(self):
        for raw in ('', '   ', '*', '?', '*?*', '*-*', '-15', 'MD1ABC-', 'A-B-C', 'DL[0-9]*', 'DL.*', 'DL1 ABC',
                    'X' * 17, None, 5, b'DL*'):
            self.assertIsNone(normalize_pattern(raw), raw)

    def test_specificity(self):
        self.assertEqual(specificity('DL*'), 2)
        self.assertEqual(specificity('MD1ABC-7'), 8)
        self.assertGreater(specificity('DL1ABC'), specificity('DL*'))


class MatchTest(unittest.TestCase):

    def test_base_pattern_covers_all_ssids(self):
        pats = CallPatterns(['MD1ABC', 'DL*'])
        for call in ('MD1ABC', 'md1abc-7', 'MD1ABC-15'):
            self.assertEqual(pats.match(call), 'MD1ABC')
        self.assertEqual(pats.match('DL1XYZ-3'), 'DL*')
        self.assertIsNone(pats.match('MD1ABD'))
        self.assertIsNone(pats.match('XDL1A'))                  # anchored

    def test_full_pattern_and_ssid_zero(self):
        pats = CallPatterns(['*-15', 'MD1ABC-7', 'MD2*-0'])
        self.assertEqual(pats.match('MD9XYZ-15'), '*-15')
        self.assertIsNone(pats.match('MD9XYZ-1'))
        self.assertIsNone(pats.match('MD9XYZ-150'))
        self.assertEqual(pats.match('MD1ABC-7'), 'MD1ABC-7')
        self.assertIsNone(pats.match('MD1ABC'))
        self.assertEqual(pats.match('MD2XYZ'), 'MD2*-0')        # no SSID counts as -0
        self.assertIsNone(pats.match('MD2XYZ-1'))

    def test_question_mark_is_one_character(self):
        pats = CallPatterns(['MD?ABC'])
        self.assertEqual(pats.match('MD1ABC'), 'MD?ABC')
        self.assertIsNone(pats.match('MD12ABC'))

    def test_most_specific_wins(self):
        pats = CallPatterns(['D*', 'DL*', 'DL1ABC', 'DL1ABC-7'])
        self.assertEqual(pats.match('DL1ABC-7'), 'DL1ABC-7')
        self.assertEqual(pats.match('DL1ABC-3'), 'DL1ABC')
        self.assertEqual(pats.match('DL2XYZ'), 'DL*')
        self.assertEqual(pats.match('DO1XYZ'), 'D*')

    def test_invalid_and_duplicates(self):
        pats = CallPatterns(['dl*', 'DL*', '*', '', 'A-B-C'])
        self.assertEqual(pats.patterns, ['DL*'])
        self.assertEqual(pats.invalid, ['*', '', 'A-B-C'])
        self.assertTrue(pats)
        self.assertFalse(CallPatterns())
        self.assertFalse(CallPatterns(None))
        self.assertFalse(CallPatterns(['*']))

    def test_exact_only_needs_no_regex(self):
        pats = CallPatterns(['MD1ABC', 'MD2XYZ-1'])
        self.assertFalse(pats.has_wildcards)
        self.assertEqual(pats.match('MD2XYZ-1'), 'MD2XYZ-1')
        self.assertEqual(pats._cache, {})

    def test_bad_calls(self):
        pats = CallPatterns(['DL*'])
        for call in (None, '', '   ', 5):
            self.assertIsNone(pats.match(call))

    def test_cache_is_bounded(self):
        import core.call_pattern as cp
        pats = CallPatterns(['DL*'])
        for i in range(cp._CACHE_MAX + 10):
            pats.match(f'MD{i}')
        self.assertLessEqual(len(pats._cache), cp._CACHE_MAX)
        self.assertEqual(pats.match('DL1ABC'), 'DL*')


class VerdictTest(unittest.TestCase):

    def test_precedence(self):
        white = CallPatterns(['DL*', 'MD1ABC'])
        black = CallPatterns(['DL1ABC', '*-15', 'MD*'])
        self.assertEqual(list_verdict('DL2XYZ', white, black), ('white', 'DL*'))
        self.assertEqual(list_verdict('DL1ABC-3', white, black), ('black', 'DL1ABC'))   # more specific
        self.assertEqual(list_verdict('MD1ABC', white, black), ('white', 'MD1ABC'))      # beats MD*
        self.assertEqual(list_verdict('XX1XX', white, black), (None, None))

    def test_tie_goes_to_black(self):
        self.assertEqual(list_verdict('DL1ABC', CallPatterns(['DL*']), CallPatterns(['D?1*'])), ('black', 'D?1*'))
        self.assertEqual(list_verdict('DL1ABC', CallPatterns(['DL1ABC']), CallPatterns(['DL1ABC'])),
                         ('black', 'DL1ABC'))

    def test_missing_lists(self):
        self.assertEqual(list_verdict('DL1ABC', None, None), (None, None))
        self.assertEqual(list_verdict('DL1ABC', CallPatterns(['DL*'])), ('white', 'DL*'))
        self.assertEqual(list_verdict('DL1ABC', black=CallPatterns(['DL*'])), ('black', 'DL*'))


if __name__ == '__main__':
    unittest.main()
