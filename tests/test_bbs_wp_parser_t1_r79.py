"""NETX T1 (doc/protokolle/bbs_netx.md 3.9.2): parser of FBB WP update lines (bbs/bbs_wp.py). Invented calls."""
import datetime
import unittest

import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
from bbs import bbs_wp as wp

TODAY = datetime.date(2026, 12, 28)


def one(line):
    return wp.parse_line(line, TODAY)


class Lines(unittest.TestCase):
    def test_full_u_line(self):
        what, row = one('On 261227 MD5USR/U @ MD2BBS.#AB.DEU.EU zip 12345 Hans Berlin Mitte')
        self.assertEqual(what, 'row')
        self.assertEqual(row, {'call': 'MD5USR', 'kind': 'U', 'date': datetime.date(2026, 12, 27),
                               'haddr': 'MD2BBS.#AB.DEU.EU', 'zip': '12345', 'name': 'Hans', 'qth': 'Berlin Mitte'})

    def test_kinds_and_missing_suffix(self):
        self.assertEqual(one('On 261227 MD5USR/G @ MD2BBS zip 1 A B')[1]['kind'], 'G')
        self.assertEqual(one('On 261227 MD5USR/I @ MD2BBS zip 1 A B')[1]['kind'], 'I')
        self.assertEqual(one('On 261227 MD5USR @ MD2BBS zip 1 A B')[1]['kind'], 'G')
        self.assertEqual(one('On 261227 MD5USR/X @ MD2BBS zip 1 A B'), ('skip', None))

    def test_ssid_dropped(self):
        self.assertEqual(one('On 261227 MD5USR-7/U @ MD2BBS zip 1 A B')[1]['call'], 'MD5USR')

    def test_unknown_fields_never_returned(self):
        what, row = one('On 261227 MD6USR/U @ MD3BBS zip ? ? ?')
        self.assertEqual(what, 'row')
        self.assertEqual(set(row), {'call', 'kind', 'date', 'haddr'})
        self.assertNotIn('haddr', one('On 261227 MD6USR/U @ ? zip ? Hans')[1])
        self.assertEqual(one('On 261227 MD6USR/U @ MD3BBS zip ?')[1].get('name'), None)

    def test_zip_forms(self):
        self.assertEqual(one('On 261227 MD5USR/U @ MD2BBS zip D-12345 A B')[1]['zip'], 'D-12345')
        self.assertEqual(one('On 261227 MD5USR/U @ MD2BBS zip 12345 A B')[1]['zip'], '12345')
        self.assertEqual(one('On 261227 MD5USR/U @ MD2BBS zip 12345678901 A B'), ('skip', None))
        self.assertEqual(one('On 261227 MD5USR/U @ MD2BBS zip 12;45 A B'), ('skip', None))

    def test_name_and_qth_cut(self):
        row = one('On 261227 MD5USR/U @ MD2BBS zip 1 Verylongname123 ' + 'Q' * 40)[1]
        self.assertEqual(row['name'], 'Verylongname')
        self.assertEqual(len(row['qth']), wp.QTH_MAX)

    def test_haddr(self):
        self.assertEqual(one('On 261227 MD5USR/U @ md2bbs.#ab.deu.eu zip 1 A B')[1]['haddr'], 'MD2BBS.#AB.DEU.EU')
        for bad in ('MD2BBS;RM', 'NOCALL7.#AB', 'MD2BBS..EU', 'MD2BBS.' + 'A' * 9):   # BBS-290: 'NOCALL' is a CB call
            with self.subTest(bad=bad):
                self.assertEqual(one(f'On 261227 MD5USR/U @ {bad} zip 1 A B'), ('skip', None))

    def test_too_long_and_control_characters(self):
        self.assertEqual(one('On 261227 MD5USR/U @ MD2BBS zip 1 A ' + 'B' * 120), ('skip', None))
        self.assertEqual(one('On 261227 MD5USR/U @ MD2BBS zip 1 A B\x07'), ('skip', None))
        # KOORDINATION>BBS-290: name / QTH are free text - an umlaut no longer drops the line
        self.assertEqual(one('On 261227 MD5USR/U @ MD2BBS zip 1 Jürgen B')[1]['name'], 'Juergen')
        self.assertEqual(one('On 261227 MD5USR/U @ MD2BBS zip 1 A B\x9b'), ('skip', None))      # C1 control: skip

    def test_dates(self):
        self.assertEqual(one('On 261229 MD5USR/U @ MD2BBS zip 1 A B')[0], 'row')        # 1 day ahead: ok
        self.assertEqual(one('On 261230 MD5USR/U @ MD2BBS zip 1 A B'), ('skip', None))
        self.assertEqual(one('On 261340 MD5USR/U @ MD2BBS zip 1 A B'), ('skip', None))

    def test_queries(self):
        self.assertEqual(one('MD8USR ?'), ('query', 'MD8USR'))
        self.assertEqual(one('On 261227 MD8USR/U ?'), ('query', 'MD8USR'))
        self.assertEqual(one('md8usr ?'), ('query', 'MD8USR'))

    def test_other_shapes(self):
        for line in ('[ From WP @ MD2BBS ]', 'Hello', 'On 261227 MD5USR/U MD2BBS zip 1 A B', 'On 2612 X'):
            with self.subTest(line=line):
                self.assertEqual(one(line), ('skip', None))
        self.assertEqual(one('   '), ('empty', None))


class Mail(unittest.TestCase):
    def test_mixed_mail(self):
        text = (b'[ From WP @ MD2BBS ]\r\nOn 261227 MD5USR/U @ MD2BBS zip 1 A B\r\n\r\nMD8USR ?\n'
                b'On 261227 MD6USR/G @ MD3BBS zip ? ? ?\rbad line\r')
        res = wp.parse(text, datetime.datetime(2026, 12, 28, 3, 10))
        self.assertEqual([r['call'] for r in res.rows], ['MD5USR', 'MD6USR'])
        self.assertEqual((res.queries, res.skipped, res.cut), (['MD8USR'], 2, False))

    def test_limits(self):
        line = 'On 261227 MD5USR/U @ MD2BBS zip 1 A B\r'
        res = wp.parse(line * (wp.LINES_MAX + 5), TODAY)
        self.assertEqual((len(res.rows), res.cut), (wp.LINES_MAX, True))
        big = (line * 2000).encode()
        res = wp.parse(big, TODAY)
        self.assertTrue(res.cut)
        self.assertLessEqual(len(res.rows) * len(line), wp.MAIL_MAX + len(line))

    def test_empty(self):
        self.assertEqual(wp.parse(b'', TODAY), wp.WpResult([], [], 0, False))
        self.assertEqual(wp.parse(None, TODAY), wp.WpResult([], [], 0, False))


class OldParserGone(unittest.TestCase):
    def test_extract_wp_data_unused(self):
        """ the old parser is replaced (3.9.2): nothing outside bbs_fnc may call it """
        import os
        root = os.path.dirname(os.path.dirname(os.path.abspath(wp.__file__)))
        hits = []
        for folder in ('bbs', 'cfg', 'gui', 'web', 'fnc', 'core'):
            for base, _dirs, files in os.walk(os.path.join(root, folder)):
                for name in files:
                    if name.endswith('.py') and name not in ('bbs_fnc.py', 'bbs_wp.py'):
                        with open(os.path.join(base, name), encoding='utf-8', errors='replace') as f:
                            if 'extract_wp_data' in f.read():
                                hits.append(name)
        self.assertEqual(hits, [])


if __name__ == '__main__':
    unittest.main()
