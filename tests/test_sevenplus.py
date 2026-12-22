""" 7PLUS codec without check sums (fnc/sevenplus.py): RADIX216, header/footer, parts, limits, names.
    Only self-made test data. """
import random
import unittest

from fnc import sevenplus as sp


def _data(n, seed=1):
    rng = random.Random(seed)
    return bytes(rng.getrandbits(8) for _ in range(n))     # randbytes needs Python 3.9


class TestRadix216(unittest.TestCase):

    def test_charset(self):
        self.assertEqual(len(sp._CODE_BYTES), 216)
        for bad in (*range(0x00, 0x21), 0x2A, 0x7F, 0x91, 0x93, *range(0xFD, 0x100)):
            self.assertNotIn(bad, sp._CODE_BYTES, hex(bad))

    def test_group_roundtrip(self):
        for d in (bytes(31), b'\xff' * 31, _data(31, 2), _data(31, 3), bytes(range(31))):
            code = sp.encode_group(d)
            self.assertEqual(len(code), 32)
            self.assertTrue(set(code) <= set(sp._CODE_BYTES))
            self.assertEqual(sp.decode_group(code), d)

    def test_short_group_padded(self):
        self.assertEqual(sp.decode_group(sp.encode_group(b'abc')), b'abc' + bytes(28))

    def test_bad_groups(self):
        good = sp.encode_group(_data(31))
        with self.assertRaises(sp.SevenPlusError):
            sp.decode_group(good[:31])
        with self.assertRaises(sp.SevenPlusError):
            sp.decode_group(b'*' + good[1:])               # 0x2A is not a code character
        top = bytes([sp._CODE_BYTES[215]]) * 4             # 216^4 - 1 > 2^31
        with self.assertRaises(sp.SevenPlusError):
            sp.decode_group(top + good[4:])
        with self.assertRaises(sp.SevenPlusError):
            sp.encode_group(bytes(32))


class TestNames(unittest.TestCase):

    def test_no_path(self):
        cases = {'../../etc/passwd': 'passwd', '..\\..\\boot.ini': 'boot.ini', 'C:\\x\\y.zip': 'y.zip',
                 '/abs/file.txt': 'file.txt', '..': 'unnamed', '.': 'unnamed', '': 'unnamed',
                 '.hidden': 'hidden', 'a b?.txt': 'a_b_.txt', 'TEST.TXT': 'TEST.TXT', 'x\x00y': 'x_y',
                 '...zip': 'zip', 'NAME.': 'NAME'}
        for raw, want in cases.items():
            self.assertEqual(sp.safe_name(raw), want, raw)
            self.assertEqual(sp.safe_name(raw.encode('latin-1')), want, raw)
        self.assertLessEqual(len(sp.safe_name('a' * 500)), 64)

    def test_dos_83(self):
        self.assertEqual(sp.dos_83('Mein Bild.jpeg'), 'MEIN_BIL.JPE')
        self.assertEqual(sp.dos_83('README'), 'README')
        self.assertEqual(sp.dos_83('a.b.c.tar.gz'), 'A_B_C_TA.GZ')


class TestEncodeDecode(unittest.TestCase):

    def _rt(self, data, lines=sp.DEFAULT_SPLIT, name='TEST.BIN'):
        parts = sp.encode(data, name, part_lines=lines)
        res = sp.decode_mails(parts)
        self.assertEqual(len(res), 1, res)
        r = res[0]
        self.assertEqual((r.errors, r.missing), ([], []))
        self.assertTrue(r.complete)
        self.assertFalse(r.verified)                         # until the check sums exist
        self.assertEqual(r.data, data)
        return parts, r

    def test_sizes(self):
        for n in (0, 1, 30, 31, 32, 61, 62, 63, 124, 1000, 8556, 8557, 31744):
            with self.subTest(n=n):
                self._rt(_data(n, n))

    def test_part_boundaries(self):
        for lines in (1, 2, 7, 512):
            for n in (lines * 62 - 1, lines * 62, lines * 62 + 1, 3 * lines * 62):
                with self.subTest(lines=lines, n=n):
                    parts, r = self._rt(_data(n, n + lines), lines)
                    self.assertEqual(r.parts_total, len(parts))

    def test_layout(self):
        parts = sp.encode(_data(200), 'Test.txt', part_lines=2)
        self.assertEqual(len(parts), 2)
        lines = parts[1].split(b'\r')
        self.assertTrue(lines[0].startswith(b' go_7+. 002 of 002 TEST.TXT     0000200 '))
        self.assertTrue(all(len(x) == sp.LINE_CHARS for x in lines[1:-2]))
        self.assertTrue(lines[-2].startswith(b' stop_7+. (TEST.P02/02) ['))
        self.assertTrue(sp.encode(b'x', 'one.txt')[0].split(b'\r')[-2].startswith(b' stop_7+. (ONE.7PL/01)'))

    def test_order_text_around_and_line_ends(self):
        data = _data(5000, 7)
        parts = sp.encode(data, 'pic.jpg', part_lines=20)
        mails = []
        for i, p in enumerate(parts):
            body = b'From: MD1xxx\r\nSubject: pic.jpg %d\r\n\r\n' % i + p.replace(b'\r', b'\r\n') + b'73 de MD1xxx\r\n'
            mails.append(body if i % 2 else body.replace(b'\r\n', b'\n'))
        random.Random(3).shuffle(mails)
        r = sp.decode_mails(mails)[0]
        self.assertTrue(r.complete, r.errors)
        self.assertEqual(r.data, data)

    def test_str_input_latin1_and_cp437(self):
        data = _data(700, 9)
        parts = sp.encode(data, 'a.bin', part_lines=4)
        for enc in ('latin-1', 'cp437'):
            r = sp.decode_mails([p.decode(enc) for p in parts])[0]
            self.assertEqual(r.data, data, enc)

    def test_two_files_in_one_mail(self):
        a, b = _data(300, 1), _data(900, 2)
        mail = b'text\r' + b''.join(sp.encode(a, 'a.bin', 3)) + b'more\r' + b''.join(sp.encode(b, 'b.bin', 3))
        res = {r.name: r for r in sp.decode_mails([mail])}
        self.assertEqual(res['A.BIN'].data, a)
        self.assertEqual(res['B.BIN'].data, b)

    def test_trailing_spaces_ignored(self):
        data = _data(400, 4)
        part = sp.encode(data, 'x.bin')[0].replace(b'\r', b'  \r')
        self.assertEqual(sp.decode_mails([part])[0].data, data)


class TestBroken(unittest.TestCase):

    def setUp(self):
        self.data = _data(3000, 11)
        self.parts = sp.encode(self.data, 'f.zip', part_lines=10)     # 5 parts

    def test_missing_parts_reported(self):
        r = sp.decode_mails([self.parts[0], self.parts[3]])[0]
        self.assertEqual(r.missing, [2, 3, 5])
        self.assertEqual(r.parts_found, [1, 4])
        self.assertFalse(r.complete)
        self.assertIsNone(r.data)

    def test_duplicates(self):
        r = sp.decode_mails(self.parts + self.parts[:2])[0]
        self.assertTrue(r.complete)
        changed = self.parts[1].replace(self.parts[1][200:201], b'!', 1)
        r = sp.decode_mails(self.parts + [changed])[0]
        self.assertIn('part 2: copies differ', r.errors)

    def test_missing_or_extra_line(self):
        lines = self.parts[2].split(b'\r')
        for broken in (lines[:3] + lines[4:], lines[:3] + [lines[3]] + lines[3:]):
            r = sp.decode_mails(self.parts[:2] + [b'\r'.join(broken)] + self.parts[3:])[0]
            self.assertFalse(r.complete)
            self.assertTrue(any('code lines' in e for e in r.errors), r.errors)

    def test_bad_character_and_short_line(self):
        lines = self.parts[0].split(b'\r')
        lines[2] = b'*' + lines[2][1:]
        r = sp.decode_mails([b'\r'.join(lines)] + self.parts[1:])[0]
        self.assertFalse(r.complete)
        lines[2] = lines[2][:40]
        r = sp.decode_mails([b'\r'.join(lines)] + self.parts[1:])[0]
        self.assertTrue(any('characters, expected 69' in e for e in r.errors), r.errors)

    def test_missing_footer(self):
        cut = self.parts[4].split(b' stop_7+.')[0]
        r = sp.decode_mails(self.parts[:4] + [cut])[0]
        self.assertIn('part 5: stop_7+ line missing', r.errors)
        self.assertFalse(r.complete)

    def test_header_inconsistent(self):
        bad = self.parts[0].replace(b'001 of 005', b'001 of 009')
        r = [x for x in sp.decode_mails([bad]) if x.parts_total == 9][0]
        self.assertTrue(any('parts announced' in e for e in r.errors), r.errors)

    def test_no_7plus(self):
        self.assertEqual(sp.decode_mails(['hello', b'', b'go_7+. nonsense', b'\xff' * 1000]), [])

    def test_undecodable_str_skipped(self):
        self.assertEqual(sp.decode_mails(['\u20ac\u4e00 go_7+.']), [])


class TestLimits(unittest.TestCase):

    def _head(self, part=1, total=1, size=100, block=0x10, name=b'X.BIN'):
        return b' go_7+. %03d of %03d %-12s %07d 0000 %03X (t) !!!!!!!\r' % (part, total, name, size, block)

    def test_size_limit(self):
        r = sp.decode_mails([self._head(size=9_999_999)])[0]
        self.assertTrue(any('above the limit' in e for e in r.errors), r.errors)
        data = _data(5000)
        r = sp.decode_mails(sp.encode(data, 'x.bin'), max_size=4999)[0]
        self.assertIsNone(r.data)
        self.assertEqual(sp.decode_mails(sp.encode(data, 'x.bin'), max_size=5000)[0].data, data)

    def test_part_limits(self):
        r = sp.decode_mails([self._head(part=300, total=300)])[0]
        self.assertTrue(any('outside 1..255' in e for e in r.errors), r.errors)
        self.assertLessEqual(len(r.missing), 255)
        r = sp.decode_mails([self._head(part=3, total=2)])[0]
        self.assertTrue(r.errors)
        r = sp.decode_mails([self._head(total=10)], max_parts=5)[0]
        self.assertTrue(r.errors)

    def test_block_limits(self):
        for block in (0, 0x201):
            r = sp.decode_mails([self._head(block=block)])[0]
            self.assertTrue(any('block size' in e for e in r.errors), (block, r.errors))

    def test_too_many_lines(self):
        line = sp.encode(_data(62), 'x')[0].split(b'\r')[1]
        mail = self._head(size=600 * 62, total=2, block=0x200) + (line + b'\r') * 600
        r = sp.decode_mails([mail])[0]
        self.assertIn('more than 512 code lines', r.errors)

    def test_max_files(self):
        mails = [b''.join(sp.encode(b'x', f'f{i}.bin')) for i in range(10)]
        self.assertEqual(len(sp.decode_mails(mails, max_files=4)), 4)

    def test_path_traversal_name(self):
        mail = sp.encode(b'data', 'ok.bin')[0].replace(b'OK.BIN      ', b'..\\\\EVIL.BAT', 1)
        r = sp.decode_mails([mail])[0]
        self.assertEqual(r.name, 'EVIL.BAT')

    def test_encode_limits(self):
        with self.assertRaises(sp.SevenPlusError):
            sp.encode(b'x', 'a', part_lines=0)
        with self.assertRaises(sp.SevenPlusError):
            sp.encode(b'x', 'a', part_lines=513)
        with self.assertRaises(sp.SevenPlusError):
            sp.encode(bytes(300 * 62 + 1), 'a', part_lines=1)    # 301 parts


if __name__ == '__main__':
    unittest.main()
