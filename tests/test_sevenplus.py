""" 7PLUS codec (fnc/sevenplus.py): check values with the test vectors of the clean-room description,
    RADIX216, header/footer, parts, line numbers, 1-character repair, limits, names. Only self-made test data. """
import random
import time
import unittest

from fnc import sevenplus as sp


def _data(n, seed=1):
    rng = random.Random(seed)
    return bytes(rng.getrandbits(8) for _ in range(n))     # randbytes needs Python 3.9


class TestVectors(unittest.TestCase):
    """ test vectors of berichte/7PLUS_PRUEFSUMMEN_REINRAUM.md (also in doc/protokolle/7plus.md) """

    def test_r16(self):
        for hx, want in (('', 0), ('41', 0x41), ('4142', 0x4142), ('414243', 0x1AA6),
                         (b'123456789'.hex(), 0xBEEF), ('ffffffff', 0xE2F0), ('800000', 0x9188)):
            self.assertEqual(sp.r16(bytes.fromhex(hx)), want, hx)

    def _tail(self, data64, n):
        body = data64 + sp._inner(data64, n)
        return (body + sp._outer(body))[64:]

    def test_code_lines(self):
        A = sp._CODE_BYTES
        cases = ((b'\x21' * 64, 0, 'd93721f03e'), (A[:64], 1, '979e215d9e'),
                 (bytes(reversed(A))[:64], 511, '92a9d8c851'), (bytes.fromhex('4142b0fc') * 16, 291, '9f9689bb75'))
        for data, n, want in cases:
            tail = self._tail(data, n)
            self.assertEqual(tail.hex(), want, n)
            self.assertTrue(sp._inner_ok(data + tail))
            self.assertTrue(sp._outer_ok(data + tail))

    def test_text_lines(self):
        h1 = b' go_7+. 001 of 001 HALLO.TXT    0000100 0080 002 (7PLUS v2.2) '
        h2 = b' go_7+. 003 of 012 ABC.BIN      0031744 8000 200 (7PLUS v2.2) '
        f1 = b' stop_7+. (HALLO.7PL) [5A3C1234]'
        for text, mark, want in ((h1, b'\xdb', '4ed7a4'), (h2, b'*', '21fc82'), (f1, b'\xdb', '9c393d')):
            line = sp._text_line(text, mark)
            self.assertEqual(len(line), 69)
            self.assertEqual(line[66:].hex(), want, text)
            self.assertTrue(sp._mini_ok(line))
        self.assertEqual(sp.r16(h1 + b'\xb0\xb1\xb2\xdb'), 0x0104)

    def test_report_crc(self):
        """ .err/.cor CRC = R over the lines, each followed by 0A (not used for decoding yet) """
        cases = (([b'7PLUS error report: HALLO.TXT 002 100', b'01', b'000 FFF', b'[5A3C1234]', b'00'], 0xA277),
                 ([b'7P', b'00'], 0xCA98),
                 ([b'7PLUS correction: HALLO.TXT 100 002 [5A3C1234]', b' P01:', b' L000:', b'!' * 69, b' P00:'],
                  0x70A9))
        for lines, want in cases:
            self.assertEqual(sp.r16(b''.join(x + b'\n' for x in lines)), want)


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


def _head(part=1, total=1, size=100, block=0x10, name=b'X.BIN', mark=b'\xdb'):
    """ a header line with a correct mini check """
    text = b' go_7+. %03d of %03d %-12s %07d 0000 %03X (7PLUS v2.2) ' % (part, total, name, size, block)
    return sp._text_line(text, mark)


def _lines(part: bytes) -> list:
    return part.split(b'\r')[:-1]


def _join(lines) -> bytes:
    return b'\r'.join(lines) + b'\r'


class TestEncodeDecode(unittest.TestCase):

    def _rt(self, data, lines=sp.DEFAULT_SPLIT, name='TEST.BIN'):
        parts = sp.encode(data, name, part_lines=lines)
        res = sp.decode_mails(parts)
        self.assertEqual(len(res), 1, res)
        r = res[0]
        self.assertEqual((r.errors, r.missing, r.missing_lines, r.warnings), ([], [], {}, []))
        self.assertTrue(r.complete)
        self.assertTrue(r.verified)
        self.assertEqual(r.repaired, 0)
        self.assertEqual(r.data, data)
        return parts, r

    def test_sizes(self):
        for n in (1, 30, 31, 32, 61, 62, 63, 124, 1000, 8556, 8557, 31744):
            with self.subTest(n=n):
                self._rt(_data(n, n))

    def test_part_boundaries(self):
        for lines in (1, 2, 7, 512):
            for n in (lines * 62 - 1, lines * 62, lines * 62 + 1, 3 * lines * 62):
                with self.subTest(lines=lines, n=n):
                    parts, r = self._rt(_data(n, n + lines), lines)
                    self.assertEqual(r.parts_total, len(parts))

    def test_layout(self):
        parts = sp.encode(_data(200), 'Test.txt', part_lines=2, timestamp=0x5A3C1234)
        self.assertEqual(len(parts), 2)
        lines = _lines(parts[1])
        self.assertTrue(all(len(x) == sp.LINE_CHARS for x in lines), [len(x) for x in lines])
        self.assertTrue(lines[0].startswith(b' go_7+. 002 of 002 TEST.TXT     0000200 0080 002 (7PLUS v2.2) '
                                            b'\xb0\xb1\xb2\xdb'))
        self.assertEqual(len(lines), 1 + 2 + 1)                 # 200 bytes, 2 lines per part: part 2 = 76 bytes
        self.assertTrue(lines[-1].startswith(b' stop_7+. (TEST.P02/02) [5A3C1234]  '))
        self.assertTrue(all(sp._mini_ok(x) for x in (lines[0], lines[-1])))
        self.assertEqual([sp._number(x[64:67]) >> 14 for x in lines[1:-1]], [0, 1])  # numbers restart per part
        one = _lines(sp.encode(b'x', 'one.txt')[0])
        self.assertTrue(one[-1].startswith(b' stop_7+. (ONE.7PL) [0]  '))
        self.assertIn(b' 0040 ', one[0])                          # CCCC = 64 x lines in this part

    def test_long_name(self):
        data = _data(100)
        lines = _lines(sp.encode(data, 'Mein Urlaubsbild.jpeg')[0])
        self.assertEqual(lines[0][65:66], b'*')
        self.assertTrue(lines[1].startswith(b'/Mein_Urlaubsbild.jpeg///'))
        self.assertTrue(sp._mini_ok(lines[1]))
        r = sp.decode_mails([_join(lines)])[0]
        self.assertEqual((r.name, r.name83, r.data), ('Mein_Urlaubsbild.jpeg', 'MEIN_URL.JPE', data))
        lines[1] = lines[1][:5] + b'X' + lines[1][6:]             # long-name line broken twice: 8.3 name
        lines[1] = lines[1][:9] + b'X' + lines[1][10:]
        r = sp.decode_mails([_join(lines)])[0]
        self.assertEqual((r.name, r.data), ('MEIN_URL.JPE', data))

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

    def test_lines_in_any_order(self):
        data = _data(1500, 8)
        lines = _lines(sp.encode(data, 'a.bin')[0])
        body = lines[1:-1]
        random.Random(5).shuffle(body)
        self.assertEqual(sp.decode_mails([_join([lines[0]] + body + [lines[-1]])])[0].data, data)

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
        self.assertEqual(res['a.bin'].data, a)          # lower case: sent as long name
        self.assertEqual(res['b.bin'].data, b)
        self.assertTrue(res['b.bin'].verified)


class TestRepair(unittest.TestCase):

    def setUp(self):
        self.data = _data(1240, 21)                               # 20 lines, 1 part
        self.lines = _lines(sp.encode(self.data, 'R.BIN', timestamp=0x1234)[0])

    def _dec(self, lines, **kw):
        return sp.decode_mails([_join(lines)], **kw)[0]

    def test_one_character(self):
        for pos in (0, 31, 63, 64, 66, 67, 68):
            for how in ('sub', 'del', 'ins'):
                with self.subTest(pos=pos, how=how):
                    lines = list(self.lines)
                    x = lines[5]
                    other = sp._CODE_BYTES[(sp._VALUE[x[pos]] + 7) % 216:][:1]
                    lines[5] = {'sub': x[:pos] + other + x[pos + 1:], 'del': x[:pos] + x[pos + 1:],
                                'ins': x[:pos] + other + x[pos:]}[how]
                    r = self._dec(lines)
                    self.assertEqual(r.data, self.data)
                    self.assertTrue(r.verified)
                    self.assertLessEqual(r.repaired, 1)           # damage in 67..68 alone needs no repair

    def test_header_and_footer_repaired(self):
        lines = list(self.lines)
        lines[0] = lines[0][:20] + b'Q' + lines[0][21:]           # inside the name field
        lines[-1] = lines[-1][:15] + b'Z' + lines[-1][16:]
        r = self._dec(lines)
        self.assertEqual((r.data, r.timestamp, r.repaired), (self.data, 0x1234, 2))

    def test_two_characters_not_repaired(self):
        lines = list(self.lines)
        lines[3] = b'!!' + lines[3][2:] if lines[3][:2] != b'!!' else b'""' + lines[3][2:]
        r = self._dec(lines)
        self.assertEqual(r.missing_lines, {1: [2]})
        self.assertIsNone(r.data)
        self.assertFalse(r.verified)

    def test_repair_budget(self):
        lines = list(self.lines)
        for i in (2, 3, 4):
            lines[i] = lines[i][:10] + lines[i][11:]
        r = self._dec(lines, max_repairs=2)
        self.assertEqual(r.missing_lines, {1: [3]})
        self.assertEqual(self._dec(lines).data, self.data)

    def test_second_copy_completes(self):
        a, b = list(self.lines), list(self.lines)
        del a[3:6]
        del b[10:12]
        r = sp.decode_mails([_join(a), _join(b)])[0]
        self.assertEqual(r.data, self.data)

    def test_long_name_after_repaired_header(self):
        """ spec 3.2 step 3/4 (S10): the long-name line before the header repair still names the file """
        part = sp.encode(bytes(range(256)) * 2, 'pic.jpg', timestamp=0x5A3C1234)[0]
        lines = part.split(b'\r')
        self.assertTrue(lines[1].startswith(b'/pic.jpg/'))
        lines[0] = lines[0][:52] + b'X' + lines[0][53:]           # inside '(7PLUS v2.2)'
        r = sp.decode_mails([b'\r'.join(lines)])[0]
        self.assertTrue(r.complete, r.errors)
        self.assertGreaterEqual(r.repaired, 1)
        self.assertEqual(r.name, 'pic.jpg')

    def test_code_line_with_slash_is_no_long_name(self):
        """ a code line that starts with '/' after a damaged header stays data """
        for seed in range(400):
            data = _data(1240, seed)
            lines = _lines(sp.encode(data, 'R.BIN', timestamp=0x1234)[0])
            if lines[1].startswith(b'/'):
                break
        else:
            self.skipTest('no data line starting with /')
        lines[0] = lines[0][:20] + b'Q' + lines[0][21:]
        r = self._dec(lines)
        self.assertEqual((r.data, r.name), (data, 'R.BIN'))


class TestRepairCost(unittest.TestCase):
    """ DEV-Security review 7plus: MUSS budget per sender, SOLL-1 long header numbers, SOLL-2 device names """

    def test_budget_shared_across_calls(self):
        data = _data(1240, 41)
        lines = _lines(sp.encode(data, 'S.BIN')[0])
        lines[4] = lines[4][:10] + lines[4][11:]
        mail = _join(lines)
        now = [0.0]
        budget = sp.RepairBudget(per_window=2, window_s=600, clock=lambda: now[0])
        got = [sp.decode_mails([mail], budget=budget)[0].data for _ in range(3)]
        self.assertEqual(got, [data, data, None])                # third call: the sender's budget is used up
        now[0] += 300                                            # half the window: one repair again
        self.assertEqual(sp.decode_mails([mail], budget=budget)[0].data, data)
        self.assertIsNone(sp.decode_mails([mail], budget=budget)[0].data)

    def test_fake_headers_cost_no_repair(self):
        fake = _head()[:30] + b'#' + _head()[31:]               # mini check fails, no code line follows
        budget = sp.RepairBudget(per_window=1)
        start = time.monotonic()
        self.assertEqual(sp.decode_mails([_join([fake] * 2000)], budget=budget), [])
        self.assertLess(time.monotonic() - start, 2.0)
        self.assertTrue(budget.take())                           # nothing was spent on them

    def test_damaged_header_repaired_when_code_follows(self):
        data = _data(500, 42)
        lines = _lines(sp.encode(data, 'H.BIN')[0])
        lines[0] = lines[0][:25] + b'#' + lines[0][26:]
        r = sp.decode_mails([_join(lines)])[0]
        self.assertEqual((r.data, r.repaired), (data, 1))

    def test_long_header_numbers(self):
        for field in (b'1' * 5000, b'9' * 10):
            text = b' go_7+. 001 of 001 X.BIN        ' + field + b' 0000 010 (7PLUS v2.2) '
            line = sp._text_line(text, b'\xdb') if len(text) <= 62 else text + b'\xb0\xb1\xb2\xdb!!!'
            self.assertEqual(sp.decode_mails([line]), [], len(field))

    def test_windows_device_names(self):
        for raw, want in (('CON', '_CON'), ('nul.txt', '_nul.txt'), ('COM1.bin', '_COM1.bin'), ('LPT9', '_LPT9'),
                          ('CONSOLE.txt', 'CONSOLE.txt'), ('../aux', '_aux')):
            self.assertEqual(sp.safe_name(raw), want, raw)


class TestBroken(unittest.TestCase):

    def setUp(self):
        self.data = _data(3000, 11)
        self.parts = sp.encode(self.data, 'F.ZIP', part_lines=10)     # 5 parts

    def test_missing_parts_reported(self):
        r = sp.decode_mails([self.parts[0], self.parts[3]])[0]
        self.assertEqual(r.missing, [2, 3, 5])
        self.assertEqual(r.parts_found, [1, 4])
        self.assertFalse(r.complete)
        self.assertIsNone(r.data)

    def test_duplicates(self):
        r = sp.decode_mails(self.parts + self.parts[:2])[0]
        self.assertTrue(r.complete)

    def test_missing_lines_reported(self):
        lines = _lines(self.parts[2])
        r = sp.decode_mails(self.parts[:2] + [_join(lines[:3] + lines[5:])] + self.parts[3:])[0]
        self.assertEqual(r.missing_lines, {3: [2, 3]})
        self.assertFalse(r.complete)

    def test_line_of_other_part_or_number_out_of_range(self):
        last = _lines(self.parts[4])                              # part 5: 3000 - 4*620 = 520 bytes = 9 lines
        self.assertEqual(len(last), 11)
        extra = sp.code_line(b'x', 9)                             # line 9 does not exist in part 5
        r = sp.decode_mails(self.parts[:4] + [_join(last[:-1] + [extra] + last[-1:])])[0]
        self.assertEqual(r.data, self.data)

    def test_bad_character(self):
        lines = _lines(self.parts[0])
        lines[2] = b'**' + lines[2][2:]
        r = sp.decode_mails([_join(lines)] + self.parts[1:])[0]
        self.assertEqual(r.missing_lines, {1: [1]})

    def test_missing_footer(self):
        cut = self.parts[4].split(b' stop_7+.')[0]
        r = sp.decode_mails(self.parts[:4] + [cut])[0]
        self.assertIn('part 5: stop_7+ line missing', r.warnings)
        self.assertEqual(r.data, self.data)

    def test_header_check_fails(self):
        lines = _lines(self.parts[0])
        lines[0] = lines[0].replace(b'001 of 005', b'001 of 019')    # 2 characters changed: no repair
        r = sp.decode_mails([_join(lines)] + self.parts[1:])[0]
        self.assertEqual(r.missing, [1])

    def test_header_inconsistent(self):
        r = sp.decode_mails([_head(total=9, size=100, block=0x10)])[0]
        self.assertTrue(any('parts announced' in e for e in r.errors), r.errors)

    def test_two_versions_not_mixed(self):
        """ Testwache 7P-1: same 8.3 name, size and split, other content and footer time """
        a, b = _data(1240, 31), _data(1240, 32)
        la = _lines(sp.encode(a, 'V.BIN', timestamp=0x100)[0])
        lb = _lines(sp.encode(b, 'V.BIN', timestamp=0x200)[0])
        mixed = [la[0]] + la[1:11] + [la[-1]]
        mixed_b = [lb[0]] + lb[11:21] + [lb[-1]]
        res = sp.decode_mails([_join(mixed), _join(mixed_b)])
        self.assertEqual(len(res), 2)
        for r in res:
            self.assertFalse(r.complete)
            self.assertIsNone(r.data)
            self.assertIn('several versions of this file (other footer times); kept apart', r.warnings)
        res = {r.timestamp: r for r in sp.decode_mails([_join(la), _join(lb)])}
        self.assertEqual((res[0x100].data, res[0x200].data), (a, b))

    def test_part_without_footer_joins_the_only_version(self):
        la = _lines(sp.encode(self.data, 'F.ZIP', part_lines=10, timestamp=7)[0])
        r = sp.decode_mails([_join(la[:-1])] + sp.encode(self.data, 'F.ZIP', part_lines=10, timestamp=7)[1:])
        self.assertEqual(len(r), 1)
        self.assertEqual(r[0].data, self.data)

    def test_conflicting_copies_of_a_line(self):
        """ same footer time, but a line number with other content: error, no data """
        a = _lines(self.parts[0])
        b = list(a)
        b[3] = sp.code_line(b'other', 2)
        r = sp.decode_mails([_join(a), _join(b)] + self.parts[1:])[0]
        self.assertIsNone(r.data)
        self.assertIn('part 1: copies differ in lines [2]', r.errors)

    def test_no_7plus(self):
        self.assertEqual(sp.decode_mails(['hello', b'', b' go_7+. nonsense', b'\xff' * 1000]), [])

    def test_undecodable_str_skipped(self):
        self.assertEqual(sp.decode_mails(['\u20ac\u4e00 go_7+.']), [])


class TestLimits(unittest.TestCase):

    def test_size_limit(self):
        r = sp.decode_mails([_head(size=9_999_999)])[0]
        self.assertTrue(any('outside 1..' in e for e in r.errors), r.errors)
        r = sp.decode_mails([_head(size=0)])[0]
        self.assertTrue(r.errors)
        data = _data(5000)
        r = sp.decode_mails(sp.encode(data, 'x.bin'), max_size=4999)[0]
        self.assertIsNone(r.data)
        self.assertEqual(sp.decode_mails(sp.encode(data, 'x.bin'), max_size=5000)[0].data, data)

    def test_part_limits(self):
        r = sp.decode_mails([_head(part=300, total=300)])[0]
        self.assertTrue(any('outside 1..255' in e for e in r.errors), r.errors)
        self.assertLessEqual(len(r.missing), 255)
        self.assertTrue(sp.decode_mails([_head(part=3, total=2)])[0].errors)
        self.assertTrue(sp.decode_mails([_head(total=10)], max_parts=5)[0].errors)

    def test_block_limits(self):
        for block in (0, 0x201):
            r = sp.decode_mails([_head(block=block)])[0]
            self.assertTrue(any('block size' in e for e in r.errors), (block, r.errors))

    def test_max_files(self):
        mails = [b''.join(sp.encode(b'x', f'f{i}.bin')) for i in range(10)]
        self.assertEqual(len(sp.decode_mails(mails, max_files=4)), 4)

    def test_path_traversal_name(self):
        data = b'data'
        good = _lines(sp.encode(data, 'ok.bin')[0])
        head = _head(size=4, block=sp.DEFAULT_SPLIT, name=b'..\\\\EVIL.BAT', mark=b'*')
        long = sp._text_line(b'/..\\..\\.bashrc/', b'*', pad=b'/')
        r = sp.decode_mails([_join([head, long] + good[1:])])[0]
        self.assertEqual((r.name, r.name83, r.data), ('bashrc', 'EVIL.BAT', data))
        long = sp._text_line(b'/../', b'*', pad=b'/')            # nothing left of the long name: 8.3
        self.assertEqual(sp.decode_mails([_join([head, long] + good[1:])])[0].name, 'EVIL.BAT')
        long = sp._text_line(b'/C:\\\\Windows\\\\x.dll/', b'*', pad=b'/')
        self.assertEqual(sp.decode_mails([_join([head, long] + good[1:])])[0].name, 'x.dll')

    def test_encode_limits(self):
        for bad in (dict(part_lines=0), dict(part_lines=513)):
            with self.assertRaises(sp.SevenPlusError):
                sp.encode(b'x', 'a', **bad)
        with self.assertRaises(sp.SevenPlusError):
            sp.encode(b'', 'a')
        with self.assertRaises(sp.SevenPlusError):
            sp.encode(bytes(300 * 62 + 1), 'a', part_lines=1)    # 301 parts


if __name__ == '__main__':
    unittest.main()
