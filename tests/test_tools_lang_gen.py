""" PRIO 134 S0 (R75): tools/lang_gen.py - key equality, check, fallback chosen -> EN -> DE -> key.
Synthetic tables for the rules, one test on today's STR_TABLE (all languages have the EN keys, DE/EN complete). """
import os
import shutil
import sys
import tempfile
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



class DummyPack(unittest.TestCase):
    """ the English template is a valid pack (the loader's own checks), holds every key with the EN text,
    and the report counts what differs from EN """
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        cls.empty = os.path.join(cls.tmp, 'lang')
        os.makedirs(cls.empty)
        cls.info = L.dummy_pack(cls.tmp, code='fi', name='Suomi', flag='FI', lang_root=cls.empty)
        cls.en = L.load_current()['en']

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_round_trip(self):
        from cfg.lang_packs import load_texts
        self.assertEqual((self.info.code, self.info.index), ('fi', 11))
        self.assertEqual(load_texts(self.info), {k: v for k, v in self.en.items() if v})
        areas = {f for f in os.listdir(self.info.path) if f.endswith('.lang')}
        self.assertIn('_info.lang', areas)
        self.assertIn('base.lang', areas)
        self.assertGreater(len(areas), 20)

    def test_report(self):
        rep = L.pack_report(self.info.path)
        self.assertEqual((rep['translated'], rep['total']), (0, len(self.en)))
        self.assertEqual(rep['unknown'], [])

    def test_exists_refused(self):
        with self.assertRaises(FileExistsError):
            L.dummy_pack(self.tmp, code='fi', lang_root=self.empty)

    def test_next_index_skips_used(self):
        from cfg.lang_packs import INFO_FILE
        os.makedirs(os.path.join(self.empty, 'sv'), exist_ok=True)
        with open(os.path.join(self.empty, 'sv', INFO_FILE), 'w', encoding='utf-8') as f:
            f.write("INFO = {'code': 'sv', 'name': 'Svenska', 'flag': 'SE', 'index': 11}")
        try:
            self.assertEqual(L.next_index(self.empty), 12)
        finally:
            shutil.rmtree(os.path.join(self.empty, 'sv'))


class PackReport(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_counts(self):
        ref = {'a': 'Hello {}', 'b': 'Bye', 'c': 'x $ownCall'}
        L.write_pack(os.path.join(self.tmp, 'fi'), {'code': 'fi', 'name': 'Suomi', 'flag': 'FI', 'index': 11},
                     {'base': {'a': 'Hei', 'b': 'Bye', 'c': 'y $ownCall', 'z': 'extra'}})
        rep = L.pack_report(os.path.join(self.tmp, 'fi'), ref)
        self.assertEqual((rep['translated'], rep['total']), (2, 3))      # b = EN: not translated
        self.assertEqual(rep['placeholder'], ['a'])
        self.assertEqual(rep['unknown'], ['z'])

    def test_refused_header(self):
        os.makedirs(os.path.join(self.tmp, 'fi'))
        with open(os.path.join(self.tmp, 'fi', '_info.lang'), 'w', encoding='utf-8') as f:
            f.write("INFO = {'code': __import__('os').getcwd()}")
        self.assertIn('error', L.pack_report(os.path.join(self.tmp, 'fi'), {}))


if __name__ == '__main__':
    unittest.main()
