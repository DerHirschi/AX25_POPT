""" PRIO 134 S0 (R75): tools/lang_gen.py - key equality, check, fallback chosen -> EN -> DE -> key.
Synthetic tables for the rules, one test on today's STR_TABLE (all languages have the EN keys, DE/EN complete). """
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'tools'))
import lang_gen as L     # noqa: E402


def langs():
    return {'de': {'a': 'Hallo {}', 'b': 'nur DE', 'c': '$ownCall da'},
            'en': {'a': 'Hello {}', 'b': '', 'c': '$ownCall here'},
            'nl': {'a': 'Hallo', 'b': None, 'c': '$destCall hier'}}


class KeyDiff(unittest.TestCase):
    def test_equal(self):
        self.assertEqual(L.key_diff(langs()), {})

    def test_missing_and_extra(self):
        t = langs()
        del t['nl']['a']
        t['nl']['z'] = 'x'
        self.assertEqual(L.key_diff(t), {'nl': {'missing': ['a'], 'extra': ['z']}})


class Check(unittest.TestCase):
    def test_empty_and_placeholders(self):
        rep = L.check(langs())
        self.assertEqual(rep['en']['empty'], ['b'])
        self.assertEqual(rep['nl']['empty'], ['b'])
        self.assertEqual(rep['nl']['placeholder'], ['a', 'c'])     # '{}' lost, other $var
        self.assertEqual(rep['de']['placeholder'], [])

    def test_placeholder_forms(self):
        self.assertEqual(L.placeholders('{} {0} {name:>5} {{lit}}'), (('', '0', 'name'), ()))
        self.assertEqual(L.placeholders(None), ((), ()))

    def test_problems(self):
        self.assertEqual(L.problems(langs()), ['en: 1 empty texts'])


class Resolve(unittest.TestCase):
    def test_chain(self):
        t = langs()
        self.assertEqual(L.resolve(t, 'a', 'nl'), 'Hallo')
        self.assertEqual(L.resolve(t, 'b', 'nl'), 'nur DE')      # NL None, EN blank -> DE
        t['en']['b'] = 'only EN'
        self.assertEqual(L.resolve(t, 'b', 'nl'), 'only EN')     # EN before DE
        self.assertEqual(L.resolve(t, 'b', 'xx'), 'only EN')     # unknown language
        self.assertEqual(L.resolve(t, 'nokey', 'de'), 'nokey')
        self.assertEqual(L.resolve(t, '', 'de'), '')


class Today(unittest.TestCase):
    def test_current_tables(self):
        t = L.load_current()
        self.assertEqual(len(t), 11)
        self.assertEqual(L.problems(t), [])
        self.assertEqual(L.main(['check']), 0)


if __name__ == '__main__':
    unittest.main()
