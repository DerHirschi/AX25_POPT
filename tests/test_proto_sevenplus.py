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


if __name__ == '__main__':
    unittest.main()
