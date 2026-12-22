"""Protocol tests: 7PLUS codec (fnc/sevenplus.py), mails from the network as hard input.

Expectations (DEV-FileTransfer): decode_mails never raises, never a name with a path, never data without complete,
a complete file is the original. Only self-made data, calls MD<n>xxx. Skipped before the 7plus merge.
"""
import os
import time
import unittest

try:
    from fnc import sevenplus as sp
except ImportError:
    sp = None

from tests.proto_helpers import rng, mutate, FUZZ_CASES


def _check(case, results, original=None):
    for res in results:
        name = res.name
        case.assertTrue(name and not name.startswith('.'), name)
        for bad in ('/', '\\', ':', '\0', '..'):
            case.assertNotIn(bad, name)
        case.assertEqual(os.path.basename(name), name)
        if res.data is not None:
            case.assertTrue(res.complete and res.verified)
            case.assertEqual(len(res.data), res.size)
            if original is not None:
                case.assertEqual(res.data, original)
        if res.complete:
            case.assertIsNotNone(res.data)
            case.assertEqual(res.missing, [])
            case.assertEqual(res.missing_lines, {})


@unittest.skipIf(sp is None, 'no fnc.sevenplus (7plus not merged)')
class TestRoundtrip(unittest.TestCase):

    def test_sizes_and_splits(self):
        r = rng('7plus-rt')
        for size in (1, 61, 62, 63, 124, 8556, 8557, 20000):
            data = bytes(r.randrange(256) for _ in range(size))
            for lines in (1, 7, 138, 512):
                if -(-size // (lines * 62)) > 255:
                    continue
                parts = sp.encode(data, 'md1abc test.bin', part_lines=lines)
                res = sp.decode_mails(list(reversed(parts)))
                self.assertEqual(len(res), 1)
                self.assertTrue(res[0].complete, (size, lines, res[0].errors, res[0].missing_lines))
                self.assertEqual(res[0].data, data)

    def test_str_input_latin1_and_cp437(self):
        data = bytes(range(256)) * 3
        part = sp.encode(data, 'A.BIN')[0]
        for enc in ('latin-1', 'cp437'):
            res = sp.decode_mails([part.decode(enc)])
            self.assertTrue(res[0].complete, enc)
            self.assertEqual(res[0].data, data)

    def test_mixed_copies_complement(self):
        r = rng('7plus-copies')
        data = bytes(r.randrange(256) for _ in range(3000))
        part = sp.encode(data, 'X.BIN')[0]
        lines = part.split(b'\r')
        a = b'\r'.join(lines[:2] + lines[2:-2:2] + lines[-2:])
        b = b'\r'.join(lines[:2] + lines[3:-2:2] + lines[-2:])
        res = sp.decode_mails([a, b])
        self.assertTrue(res[0].complete, res[0].missing_lines)
        self.assertEqual(res[0].data, data)

    @unittest.expectedFailure   # TESTWACHE 22.12. (7P-1, klein): two versions of a file are mixed line by line
    def test_two_versions_are_not_mixed(self):
        """ the same 8.3 name and size, other content and other footer time (a newer upload): lines of both are
            joined into one 'complete, verified' file of neither version """
        a, b = b'A' * 1240, b'B' * 1240
        pa = sp.encode(a, 'X.BIN', part_lines=20, timestamp=0x5A2B1000)[0].split(b'\r')
        pb = sp.encode(b, 'X.BIN', part_lines=20, timestamp=0x5A2C2000)[0].split(b'\r')
        mail1 = b'\r'.join(pa[:11] + pa[-2:])
        mail2 = b'\r'.join(pb[:1] + pb[11:])
        for res in sp.decode_mails([mail1, mail2]):
            if res.complete:
                self.assertTrue(res.data in (a, b), 'lines of two versions joined into one file')


@unittest.skipIf(sp is None, 'no fnc.sevenplus (7plus not merged)')
class TestHostileNames(unittest.TestCase):

    def test_safe_name(self):
        for raw in ('../../etc/passwd', '..\\..\\boot.ini', 'C:\\x\\y.exe', '/abs/path', '.hidden', '..', '.',
                    '', 'a\0b', 'na\u00efve\u202ename', 'x' * 500, '\x1b[2J.txt', 'con', '....', 'a/..', '~/.ssh/id'):
            name = sp.safe_name(raw)
            self.assertTrue(name and not name.startswith('.'), (raw, name))
            for bad in ('/', '\\', ':', '\0', '\x1b'):
                self.assertNotIn(bad, name)
            self.assertLessEqual(len(name), 64)

    def test_long_name_line_with_path(self):
        data = b'MD1ABC' * 100
        for name in ('../../../tmp/evil.sh', '..\\..\\x.bat', '/etc/cron.d/x', 'a b c d e f g h i j k l.txt'):
            parts = sp.encode(data, name)
            res = sp.decode_mails(parts)
            _check(self, res, data)


@unittest.skipIf(sp is None, 'no fnc.sevenplus (7plus not merged)')
class TestHeaders(unittest.TestCase):

    def _head(self, text):
        """ a header line with valid mini/outer checks for any text (as the encoder makes it) """
        return sp._text_line(text, sp._MARK_NONE)

    def test_extreme_header_values(self):
        body = sp.encode(b'\x55' * 500, 'A.BIN')[0].split(b'\r')[1:]
        for text in (b' go_7+. 000 of 001 A.BIN        0000500 0200 08A (7PLUS v2.2) ',
                     b' go_7+. 999 of 001 A.BIN        0000500 0200 08A (7PLUS v2.2) ',
                     b' go_7+. 001 of 999 A.BIN        0000500 0200 08A (7PLUS v2.2) ',
                     b' go_7+. 001 of 001 A.BIN        0000000 0200 08A (7PLUS v2.2) ',
                     b' go_7+. 001 of 001 A.BIN        99999999 0200 08A (7PLUS v2.2)',
                     b' go_7+. 001 of 001 A.BIN        0000500 0200 000 (7PLUS v2.2) ',
                     b' go_7+. 001 of 001 A.BIN        0000500 0200 FFF (7PLUS v2.2) ',
                     b' go_7+. 001 of 001 ../../X.BIN  0000500 0200 08A (7PLUS v2.2) ',
                     b' go_7+. 001 of 001 A.BIN        0000001 0200 001 (7PLUS v2.2) '):
            mail = b'\r'.join([self._head(text)] + body)
            res = sp.decode_mails([mail])
            _check(self, res)
            if res and res[0].complete:
                self.assertEqual(len(res[0].data), res[0].size)

    def test_many_headers_without_content(self):
        heads = b'\r'.join(self._head(b' go_7+. %03d of 255 F%05d.BIN   0001000 0200 001 (7PLUS v2.2) ' % (1 + i % 255, i))
                           for i in range(2000))
        t = time.monotonic()
        res = sp.decode_mails([heads])
        self.assertLess(time.monotonic() - t, 10)
        self.assertLessEqual(len(res), 256)
        _check(self, res)


@unittest.skipIf(sp is None, 'no fnc.sevenplus (7plus not merged)')
class TestFuzz(unittest.TestCase):

    def test_mutated_mails(self):
        r = rng('7plus-fuzz')
        data = bytes(r.randrange(256) for _ in range(2000))
        parts = sp.encode(data, 'md2abc long file name.bin', part_lines=12)
        for _ in range(FUZZ_CASES):
            mails = []
            for p in parts:
                lines = p.split(b'\r')
                k = r.randint(0, 3)
                for _ in range(k):
                    i = r.randrange(len(lines))
                    lines[i] = mutate(r, lines[i])
                if r.random() < .2:
                    r.shuffle(lines)
                if r.random() < .1:
                    lines.insert(r.randrange(len(lines) + 1), bytes(r.randrange(256) for _ in range(r.randint(0, 200))))
                mails.append(b'\r'.join(lines))
            r.shuffle(mails)
            res = sp.decode_mails(mails)
            _check(self, res, data if all(x.name.startswith('md2abc') for x in res) else None)

    def test_random_lines(self):
        r = rng('7plus-lines')
        alphabet = bytes(sp._CODE_BYTES) + b' go_7+.stop_7+.of\xb0\xb1\xb2'
        for _ in range(FUZZ_CASES):
            lines = []
            for _ in range(r.randint(0, 40)):
                n = r.choice((0, 1, 68, 69, 70, r.randint(0, 200)))
                src = alphabet if r.random() < .7 else bytes(range(256))
                lines.append(bytes(r.choice(src) for _ in range(n)))
            if r.random() < .5:
                lines.insert(0, b' go_7+. 001 of 001 A.BIN 0000100 0200 001 (7PLUS v2.2) \xb0\xb1\xb2')
            text = b'\r'.join(lines)
            _check(self, sp.decode_mails([text, text.decode('latin-1')]))

    def test_many_damaged_lines_bounded(self):
        """ 5000 damaged code lines (69 characters): repair budget keeps the time small """
        part = sp.encode(b'\x00' * 62 * 50, 'A.BIN', part_lines=50)[0].split(b'\r')
        bad = [ln[:10] + bytes([ln[10] ^ 1]) + ln[11:] for ln in part[1:-2]] * 100
        mail = b'\r'.join(part[:1] + bad + part[-2:])
        t = time.monotonic()
        res = sp.decode_mails([mail])
        self.assertLess(time.monotonic() - t, 20)
        _check(self, res)


@unittest.skipIf(sp is None, 'no fnc.sevenplus (7plus not merged)')
class TestPartsAndLimits(unittest.TestCase):
    """ KOORDINATION 22.12.: missing, double and broken parts, footers, limits, big input """

    def setUp(self):
        r = rng('7plus-parts')
        self.data = bytes(r.randrange(256) for _ in range(5000))
        self.parts = sp.encode(self.data, 'P.BIN', part_lines=20)       # 1240 bytes per part: 5 parts

    def test_missing_part_listed_no_data(self):
        res = sp.decode_mails(self.parts[:2] + self.parts[3:])[0]
        self.assertEqual((res.missing, res.complete, res.data), ([3], False, None))
        self.assertEqual(res.parts_found, [1, 2, 4, 5])

    def test_double_parts_harmless(self):
        res = sp.decode_mails(self.parts + self.parts[::-1] + self.parts[2:3])[0]
        self.assertTrue(res.complete)
        self.assertEqual(res.data, self.data)

    def test_missing_line_listed(self):
        lines = self.parts[1].split(b'\r')
        broken = b'\r'.join(lines[:5] + lines[6:])
        res = sp.decode_mails(self.parts[:1] + [broken] + self.parts[2:])[0]
        self.assertFalse(res.complete)
        self.assertIsNone(res.data)
        self.assertEqual(res.missing_lines, {2: [4]})

    def test_footer_missing_or_broken(self):
        lines = self.parts[0].split(b'\r')
        no_foot = b'\r'.join(lines[:-2]) + b'\r'
        bad_foot = b'\r'.join(lines[:-2] + [b' stop_7+. garbage', b''])
        for p1 in (no_foot, bad_foot):
            res = sp.decode_mails([p1] + self.parts[1:])[0]
            _check(self, [res], self.data)
            self.assertEqual(res.data, self.data)       # the code lines are checked: still the file

    def test_header_of_other_size_is_another_file(self):
        other = sp.encode(self.data[:4999], 'P.BIN', part_lines=20)
        res = sp.decode_mails(self.parts[:3] + other[3:])
        self.assertEqual(len(res), 2)
        self.assertFalse(any(x.complete for x in res))

    def test_limits_parameters(self):
        self.assertEqual(sp.decode_mails(self.parts, max_size=4999)[0].data, None)
        self.assertEqual(sp.decode_mails(self.parts, max_parts=4)[0].data, None)
        many = [sp.encode(b'x' * 200, 'F%03d.BIN' % i)[0] for i in range(20)]
        self.assertEqual(len(sp.decode_mails(many, max_files=5)), 5)
        self.assertEqual(len(sp.decode_mails(many, max_files=0)), 0)

    def test_repair_budget_counts(self):
        lines = self.parts[0].split(b'\r')
        one = bytearray(lines[3])
        one[20] = 0x21 if one[20] != 0x21 else 0x22
        lines[3] = bytes(one)
        p1 = b'\r'.join(lines)
        self.assertTrue(sp.decode_mails([p1] + self.parts[1:])[0].complete)
        self.assertFalse(sp.decode_mails([p1] + self.parts[1:], max_repairs=0)[0].complete)

    def test_biggest_file_time(self):
        """ the biggest file of the format (8 094 720 bytes, 255 parts of 512 lines): decode in bounded time """
        data = bytes(range(256)) * (sp.MAX_FILE_SIZE // 256) + bytes(sp.MAX_FILE_SIZE % 256)
        t = time.monotonic()
        parts = sp.encode(data, 'BIG.BIN', part_lines=512)
        t_enc = time.monotonic() - t
        self.assertEqual(len(parts), 255)
        t = time.monotonic()
        res = sp.decode_mails(parts)
        t_dec = time.monotonic() - t
        self.assertTrue(res[0].complete)
        self.assertEqual(res[0].data, data)
        self.assertLess(t_dec, 120, (t_enc, t_dec))
        with self.assertRaises(sp.SevenPlusError):
            sp.encode(data + b'x', 'BIG.BIN', part_lines=512)


if __name__ == '__main__':
    unittest.main()
