"""
core/call_pattern: one wildcard syntax for the station alarm lists and the call block lists (F6, section 3a/3b).
"""
import unittest

import time

from core import call_pattern as cp
from core.call_pattern import (CallPatterns, is_broad, list_verdict, normalize_pattern, specificity,
                               wildcard_match)


class NormalizeTest(unittest.TestCase):

    def test_valid(self):
        for raw, want in ((' dl* ', 'DL*'), ('*-15', '*-15'), ('md1abc', 'MD1ABC'), ('MD1AB?', 'MD1AB?'),
                          ('MD1ABC-7', 'MD1ABC-7'), ('MD?*', 'MD?*')):
            self.assertEqual(normalize_pattern(raw), want, raw)

    def test_refused(self):
        for raw in ('', '   ', '*', '?', '*?*', '*-*', '-15', 'MD1ABC-', 'A-B-C', 'DL[0-9]*', 'DL.*', 'DL1 ABC',
                    'X' * 11, None, 5, b'DL*'):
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
        pats = CallPatterns(['D*', 'DL*', 'DL1ABC', 'DL1ABC-7', 'DL2XY?'])
        self.assertEqual(pats.match('DL1ABC-7'), 'DL1ABC-7')
        self.assertEqual(pats.match('DL1ABC-3'), 'DL1ABC')
        self.assertEqual(pats.match('DL2XYZ'), 'DL2XY?')
        self.assertEqual(pats.match('DL3XYZ'), 'DL*')
        self.assertEqual(pats.match('DO1XYZ'), 'D*')

    def test_exact_beats_more_specific_pattern(self):
        pats = CallPatterns(['DL1', 'DL1*'])         # SECURITY: exact entry first
        self.assertEqual(pats.match('DL1'), 'DL1')

    def test_protected_calls_never_hit_by_wildcards(self):
        pats = CallPatterns(['MD*', 'MD1ABC-9', '*-15'], protected=['MD1ABC-3', 'md2nod'])
        for call in ('MD1ABC', 'MD1ABC-3', 'MD1ABC-15', 'MD2NOD-7'):
            self.assertNotEqual(pats.match(call), 'MD*', call)
            self.assertNotEqual(pats.match(call), '*-15', call)
        self.assertEqual(pats.match('MD1ABC-9'), 'MD1ABC-9')   # an exact entry still hits
        self.assertEqual(pats.match('MD3XYZ'), 'MD*')

    def test_limits(self):
        many = [f'MD{i}*' for i in range(cp.MAX_WILDCARDS + 5)]
        pats = CallPatterns(many + ['MD1ABC'])
        self.assertEqual(len(pats._wild), cp.MAX_WILDCARDS)
        self.assertEqual(len(pats.invalid), 5)
        self.assertEqual(pats.match('MD1ABC'), 'MD1ABC')       # exact entries are not limited
        long_pats = CallPatterns(['MD*', '*A*B*C*'])
        self.assertIsNone(long_pats.match('MD' + 'X' * 20))
        self.assertIsNone(long_pats.match('A' * 5000 + 'BC'))
        self.assertEqual(long_pats._cache, {})                  # too long: not even cached
        self.assertEqual(long_pats.match('MD' + 'X' * 10), 'MD*')

    def test_bad_pattern_is_fast(self):
        pat = '*?*?*?*?*?'
        self.assertIsNotNone(normalize_pattern('*?*?*?*?1'))
        t0 = time.perf_counter()
        for _ in range(2000):
            self.assertFalse(wildcard_match('*?*?*?*?1', 'A' * 16))
            self.assertTrue(wildcard_match(pat, 'A' * 16))
        self.assertLess(time.perf_counter() - t0, 2.0)

    def test_wildcard_match(self):
        for pat, text, want in (('A*B', 'AB', True), ('A*B', 'AXXB', True), ('A*B', 'AXXC', False),
                                ('*', '', True), ('?', '', False), ('A?C', 'ABC', True), ('*-15', 'X-15', True),
                                ('*-15', 'X-150', False), ('**A', 'BA', True)):
            self.assertEqual(wildcard_match(pat, text), want, (pat, text))

    def test_broad(self):
        self.assertTrue(is_broad('D*'))
        self.assertTrue(is_broad('M?1*'))
        self.assertFalse(is_broad('DL1*'))
        self.assertFalse(is_broad('MD'))                        # exact, not a pattern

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
        self.assertEqual(list_verdict('DL1', CallPatterns(['DL1']), CallPatterns(['DL1*'])), ('white', 'DL1'))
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
