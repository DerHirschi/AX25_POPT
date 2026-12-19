import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""G8b: QSO export for line printers (80 columns, form feed, CP437/ASCII) - Tk-free model."""
import unittest

from gui.gui_classes import qso_export_model as qe


class TestLines(unittest.TestCase):
    def test_wrap_at_80(self):
        line = ' '.join(['word'] * 30)                      # 149 chars
        out = qe.body_lines(line)
        self.assertTrue(all(len(x) <= 80 for x in out))
        self.assertEqual(' '.join(out), line)
        self.assertEqual(qe.body_lines('x' * 170), ['x' * 80, 'x' * 80, 'x' * 10])

    def test_control_chars_removed_tabs_expanded(self):
        self.assertEqual(qe.body_lines('a\tb\x1b[31mc\x07\x0c\r\nd\re\n'), ['a       b[31mc', 'd', 'e'])
        self.assertEqual(qe.body_lines('one\n\nthree'), ['one', '', 'three'])

    def test_page_lines_clamped(self):
        self.assertEqual(qe.clean_page_lines('x'), qe.PAGE_LINES_DEFAULT)
        self.assertEqual(qe.clean_page_lines(5), qe.PAGE_LINES_MIN)
        self.assertEqual(qe.clean_page_lines(10000), qe.PAGE_LINES_MAX)
        self.assertEqual(qe.clean_page_lines('70'), 70)


class TestPages(unittest.TestCase):
    def test_pages_with_header(self):
        text = '\n'.join(f'line {i}' for i in range(1, 41))
        pages = qe.paginate(text, page_lines=20, title='PoPT QSO CH 1 MD1TES', page_word='Seite')
        self.assertEqual(len(pages), 3)                          # 18 body lines per page
        self.assertTrue(all(len(p) <= 20 for p in pages))
        self.assertEqual(len(pages[0][0]), 80)
        self.assertTrue(pages[0][0].startswith('PoPT QSO CH 1 MD1TES'))
        self.assertTrue(pages[2][0].endswith('Seite 3/3'))
        self.assertEqual(pages[0][1], '')
        self.assertEqual(pages[1][2], 'line 19')

    def test_without_header_and_empty(self):
        self.assertEqual(len(qe.paginate('a\nb', page_lines=20)[0]), 2)
        self.assertEqual(qe.paginate('', 20), [[]])

    def test_bytes(self):
        data = qe.export_bytes('\n'.join(['x'] * 30), 'cp437', page_lines=20)
        self.assertEqual(data.count(b'\x0c'), 1)
        self.assertTrue(data.endswith(b'\r\n'))
        self.assertNotIn(b'\n\n', data.replace(b'\r\n', b'|'))


class TestCodecs(unittest.TestCase):
    def test_cp437(self):
        self.assertEqual(qe.export_bytes('Grüße ░ 😀', 'cp437').rstrip(b'\r\n'),
                         'Grüße ░ ?'.encode('cp437'))

    def test_ascii(self):
        self.assertEqual(qe.export_bytes('Grüße – é ░', 'ascii').rstrip(b'\r\n'), b'Gruesse - e ?')

    def test_ascii_umlauts_at_the_column_limit(self):
        for text in ('ä' * 80, 'x' * 78 + 'äö', 'wort ' * 15 + 'Grüße Grüße Grüße'):
            data = qe.export_bytes(text, 'ascii').decode('ascii')
            lines = data.split('\r\n')[:-1]
            self.assertTrue(all(len(x) <= 80 for x in lines), [len(x) for x in lines])
            self.assertEqual(''.join(lines).replace(' ', ''), qe.to_ascii(text).replace(' ', ''))
        head = qe.export_bytes('a', 'ascii', title='Ü' * 90, page_word='Sëite').decode('ascii').split('\r\n')[0]
        self.assertEqual(len(head), 80)
        self.assertTrue(head.endswith('Seite 1/1'))

    def test_unknown_codec_falls_back(self):
        self.assertEqual(qe.export_bytes('ä', 'utf-8'), 'ä\r\n'.encode('cp437'))


if __name__ == '__main__':
    unittest.main()
