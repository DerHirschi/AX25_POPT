""" PRIO 134 (R75): language packs are data, never code - parse_data, discover, load_texts, LangStore fallback.
A pack comes from outside: nothing in it may run (calls, names, imports, operators are refused). """
import os
import shutil
import tempfile
import unittest

from cfg import lang_packs as LP


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w', encoding='utf-8') as f:
        f.write(text)


def pack(root, code, index, texts=None, name=None, flag='XX', area='base'):
    write(os.path.join(root, code, LP.INFO_FILE),
          f"INFO = {{'code': {code!r}, 'name': {(name or code.upper())!r}, 'flag': {flag!r}, 'index': {index}}}\n")
    if texts is not None:
        write(os.path.join(root, code, area + LP.EXT), 'TEXTS = ' + repr(texts) + '\n')


class ParseData(unittest.TestCase):
    def test_plain(self):
        self.assertEqual(LP.parse_data("TEXTS = {'a': 'x\\r', 'b': None,\n 'c': 'l' 'ong'}", 'TEXTS'),
                         {'a': 'x\r', 'b': None, 'c': 'long'})

    def test_never_code(self):
        bad = ["import os\nTEXTS = {}", "TEXTS = {'a': __import__('os').system('true')}",
               "TEXTS = {'a': open('/etc/passwd').read()}", "TEXTS = {'a': 'x' + 'y'}", "TEXTS = {'a': f'{1}'}",
               "TEXTS = {'a': NAME}", "TEXTS = dict(a='x')", "TEXTS = {**X}", "TEXTS = {'a': ['x']}",
               "TEXTS = {'a': b'x'}", "TEXTS = {'a': True}", "OTHER = {}", "TEXTS = {}\nX = 1",
               "TEXTS: dict = {}", "TEXTS = {'a': 'x', 'a': 'y'}", "TEXTS = {'a b': 'x'}", "TEXTS = {1: 'x'}",
               "def f(): pass", "TEXTS = {'a': (lambda: 1)()}", "TEXTS = {", '']
        for src in bad:
            with self.assertRaises(LP.PackError, msg=src):
                LP.parse_data(src, 'TEXTS')

    def test_limits(self):
        with self.assertRaises(LP.PackError):
            LP.parse_data("TEXTS = {'a': '" + 'x' * (LP.TEXT_MAX + 1) + "'}", 'TEXTS')
        with self.assertRaises(LP.PackError):
            LP.parse_data('TEXTS = {' + '(' * 200000 + '}', 'TEXTS')


class SecurityR75(unittest.TestCase):
    """ DEV-Security review of S0 (MUSS 1, SOLL 1-3, KANN 2) """
    def test_prefilter_no_tree(self):
        for src in ["TEXTS = {'a': [0, 0, 0]}", "TEXTS = {'a': {'b': 'c'}}", "TEXTS = {'a': -1}",
                    "TEXTS = {'a': b'x'}", "TEXTS = {'a': rb'x'}", "TEXTS = {'a': 'x'} ; X = 1"]:
            with self.assertRaises(LP.PackError, msg=src):
                LP.parse_data(src, 'TEXTS')
        self.assertEqual(LP.parse_data("TEXTS = {'a': r'x\\n', 'b': u'y'}  # note", 'TEXTS'),
                         {'a': 'x\\n', 'b': 'y'})

    def test_control_and_bidi_refused(self):
        for bad in ('\\x1b[2J', '\\x07', '\\x7f', '\\x9b', '\\u202e', '\\u2066'):
            self.assertEqual(LP.parse_data("TEXTS = {'a': 'x" + bad + "', 'b': 'ok'}", 'TEXTS'),
                             {'a': None, 'b': 'ok'}, bad)
        self.assertEqual(LP.parse_data("TEXTS = {'a': 'x\\t\\n\\r'}", 'TEXTS'), {'a': 'x\t\n\r'})

    def test_signature(self):
        self.assertEqual(LP.signature('a {} b {name!r:>4} $ownCall %s'),
                         ((('', None, ''), ('name', 'r', '>4')), ('$ownCall',), ('%s',)))
        self.assertIsNone(LP.signature('a { b'))

    def test_placeholders_fail_closed(self):
        root = tempfile.mkdtemp()
        try:
            pack(root, 'en', 1, {'a': 'Hi {}', 'b': 'Port {port}', 'c': 'x $ownCall', 'd': 'ok {}'})
            pack(root, 'fi', 11, {'a': 'Hei {:>999999999}', 'b': 'Portti {port.__class__}', 'c': 'y $destCall',
                                  'd': 'hyvä {}'})
            s = LP.LangStore(root)
            self.assertEqual([s.text(k, 11) for k in 'abcd'], ['Hi {}', 'Port {port}', 'x $ownCall', 'hyvä {}'])
        finally:
            shutil.rmtree(root, ignore_errors=True)

    def test_info_name_printable(self):
        root = tempfile.mkdtemp()
        try:
            pack(root, 'fi', 11, name='Suomi\u202e')
            found, refused = LP.discover(root)
            self.assertEqual((found, [r[0] for r in refused]), ({}, ['fi']))
        finally:
            shutil.rmtree(root, ignore_errors=True)

    def test_not_regular_refused(self):
        root = tempfile.mkdtemp()
        try:
            os.makedirs(os.path.join(root, 'x.lang'))
            with self.assertRaises(LP.PackError):
                LP._read(os.path.join(root, 'x.lang'))
        finally:
            shutil.rmtree(root, ignore_errors=True)

    def test_pack_limit(self):
        self.assertEqual(LP.PACKS_MAX, 200)
        self.assertLessEqual(LP.FILE_MAX, 1024 * 1024)


class Discover(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def test_found_and_refused(self):
        pack(self.root, 'de', 0, name='Deutsch', flag='DE')
        pack(self.root, 'en', 1, name='English', flag='GB')
        pack(self.root, 'fi', 11, name='Suomi', flag='FI')
        pack(self.root, 'xx', 1)                             # index of en again: both refused
        write(os.path.join(self.root, 'bad', LP.INFO_FILE), "INFO = {'code': 'bad', 'name': print('x')}")
        write(os.path.join(self.root, 'ab', LP.INFO_FILE),
              "INFO = {'code': 'zz', 'name': 'Z', 'flag': 'ZZ', 'index': 12}")      # code != folder
        os.makedirs(os.path.join(self.root, 'noinfo'))
        found, refused = LP.discover(self.root)
        self.assertEqual(sorted(found), [0, 11])
        self.assertEqual(found[11].name, 'Suomi')
        self.assertEqual({r[0] for r in refused}, {'bad', 'ab', 'en', 'xx'})

    def test_missing_root(self):
        self.assertEqual(LP.discover(os.path.join(self.root, 'none')), ({}, []))

    def test_link_not_followed(self):
        outside = tempfile.mkdtemp()
        try:
            pack(outside, 'fi', 11)
            os.symlink(os.path.join(outside, 'fi'), os.path.join(self.root, 'fi'))
            self.assertEqual(LP.discover(self.root)[0], {})
        finally:
            shutil.rmtree(outside, ignore_errors=True)


class Store(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        pack(self.root, 'de', 0, {'a': 'A-de', 'b': 'B-de', 'c': 'C-de'})
        pack(self.root, 'en', 1, {'a': 'A-en', 'b': 'B-en', 'd': ''})
        pack(self.root, 'fi', 11, {'a': 'A-fi', 'b': None, 'd': ' '})
        write(os.path.join(self.root, 'fi', 'broken' + LP.EXT), "TEXTS = {'x': exec('1')}")
        write(os.path.join(self.root, 'fi', 'notes.txt'), 'ignored')
        self.store = LP.LangStore(self.root)

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def test_languages(self):
        self.assertEqual([lang[:2] for lang in self.store.languages()], [(0, 'de'), (1, 'en'), (11, 'fi')])

    def test_fallback_chain(self):
        s = self.store
        self.assertEqual(s.text('a', 11), 'A-fi')
        self.assertEqual(s.text('b', 11), 'B-en')       # None -> EN
        self.assertEqual(s.text('c', 11), 'C-de')       # not in EN -> DE
        self.assertEqual(s.text('d', 11), 'd')          # blank everywhere -> key
        self.assertEqual(s.text('a', 99), 'A-en')       # unknown language
        self.assertEqual(s.text('', 11), '')

    def test_bad_area_skipped(self):
        self.assertNotIn('x', LP.load_texts(self.store.packs[11]))

    def test_coverage(self):
        self.assertEqual(self.store.coverage(11), (1, 3))


if __name__ == '__main__':
    unittest.main()
