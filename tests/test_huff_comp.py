""" ax25_comp.huff_comp: SP //COMP and TOP #HUF# codec, test vectors of the clean-room description (COMP_REINRAUM.md 5) """
import random
import unittest
from fractions import Fraction

from ax25.ax25_comp import huff_comp as hc


def h(text: str) -> bytes:
    return bytes.fromhex(text)


L255 = (b'abcdefghijklmnopqrstuvwxyz ' * 10)[:254] + b'\r'
T300 = (b'73 de MD1ABC, Test der Framegrenze. ' * 9)[:299] + b'\r'

S13 = h('FE A0 D3 39 03 5F CC 74 7E 96 C8 B4 43 E9 72 5D 0F BD 47 DF 98 FF 50 69 9C 81 AF E6 3A 3F 4B 64 5A 21 F4 B9 2E '
        '87 DE A3 EF CC 7F A8 34 CE 40 D7 F3 1D 1F A5 B2 2D 10 FA 5C 97 43 EF 51 F7 E6 3F D4 1A 67 20 6B F9 8E 8F D2 D9 '
        '16 88 7D 2E 4B A1 F7 A8 FB F3 1F EA 0D 33 90 35 FC C7 47 E9 6C 8B 44 3E 97 25 D0 FB D4 7D F9 8F F5 06 99 C8 1A '
        'FE 63 A3 F4 B6 45 A2 1F 4B 92 E8 7D EA 3E FC C7 FA 83 4C E4 0D 7F 31 D1 FA 5B 22 D1 0F A5 C9 74 3E F5 1F 7E 63 '
        'FD 41 A6 72 06 BF 98 E8 FD 2D 91 68 87 D2 E4 BA 1F 7A 8F BF 31 FE A0 D3 39 03 5F CC 74 7E 96 C8 B4 43 E9 72 5D '
        '0F BD 47 DF 98 FF 50 69 9C 81 AF E6 3A 3F 7D 00')
S15A = h('FE AA 4F 33 96 35 FF D8 E3 C9 C2 71 B5 2E E7 2E 6B CE 52 C5 5F 14 3F 57 6A A4 F3 39 63 5F FD 8E 3C 9C 27 1B '
         '52 EE 72 E6 BC E5 2C 55 F1 43 F5 76 AA 4F 33 96 35 FF D8 E3 C9 C2 71 B5 2E E7 2E 6B CE 52 C5 5F 14 3F 57 6A '
         'A4 F3 39 63 5F FD 8E 3C 9C 27 1B 52 EE 72 E6 BC E5 2C 55 F1 43 F5 76 AA 4F 33 96 35 FF D8 E3 C9 C2 71 B5 2E '
         'E7 2E 6B CE 52 C5 5F 14 3F 57 6A A4 F3 39 63 5F FD 8E 3C 9C 27 1B 52 EE 72 E6 BC E5 2C 55 F1 43 F5 76 AA 4F '
         '33 96 35 FF D8 E3 C9 C2 71 B5 2E E7 2E 6B CE 52 C5 5F 14 3F 57 6A A4 F3 00')
S15B = h('2C 72 C6 BF FB 1C 79 38 4E 36 A5 DC E5 CD 79 CA 58 AB E2 87 EA ED 54 9E 67 2C 6B FF B1 C7 9E 80')

SP_VECTORS = (
    ('S2', b'e', h('FF 65')),
    ('S3', b'ee', h('FF 65 65')),
    ('S4', b'eee', h('FF 65 65 65')),
    ('S5', b'eeee', h('03 49 20')),
    ('S6', b'\r', h('FF 0D')),
    ('S7', b'Hallo MD1ABC\r', h('0C 01 A1 4B 6E 35 FF D8 E3 C9 DE 80')),
    ('S8', b'73 de MD1ABC 145.300\r', h('14 AA 4F 33 96 35 FF D8 E3 C9 DB DA F6 F9 BA 78 44 8F A0')),
    ('S9', b'Gr\x81\xe1e \x84\x94\x81\r', h('FF 47 72 81 E1 65 20 84 94 81 0D')),
    ('S10', b'Gr\xfc\xdfe \xe4\xf6\xfc\r', h('FF 47 72 FC DF 65 20 E4 F6 FC 0D')),
    ('S11', b'ok\r\n', h('FF 6F 6B 0D 0A')),
    ('S12', b'\0\0\0\0', h('FF 00 00 00 00')),
    ('S13', L255, S13),
    ('S14', b'\0' * 255, b'\xff' + b'\0' * 255),
    ('S15a', T300[:255], S15A),
    ('S15b', T300[255:], S15B),
)

TOP_VECTORS = (
    ('T1', b'', h('9F E4 00')),
    ('T2', b'e', h('9F E4 01 65')),
    ('T3', b'ee', h('9F E4 02 65 65')),
    ('T4', b'eee', h('49 55 62')),
    ('T5', b'eeee', h('49 2A AC 40')),
    ('T6', b'\r', h('9F E4 01 0D')),
    ('T7', b'Hallo MD1ABC\r', h('01 A1 4B 6E 35 FF D8 E3 C9 DE AA B1 00')),
    ('T8', b'73 de MD1ABC 145.300\r', h('AA 4F 33 96 35 FF D8 E3 C9 DB DA F6 F9 BA 78 44 8F AA AC 40')),
    ('T9', b'Gr\x81\xe1e \x84\x94\x81\r', h('9F E4 0A 47 72 81 E1 65 20 84 94 81 0D')),
    ('T10', b'Gr\xfc\xdfe \xe4\xf6\xfc\r', h('9F E4 0A 47 72 FC DF 65 20 E4 F6 FC 0D')),
    ('T11', b'ok\r\n', h('9F E4 04 6F 6B 0D 0A')),
    ('T12', b'\0\0\0\0', h('9F E4 04 00 00 00 00')),
    ('T13', L255, S13[1:-2] + h('7D 55 62')),           # '... 3A 3F 7D 55 62'
    ('T14', b'\0' * 255, h('9F E4 FF') + b'\0' * 255),
    ('T15a', T300[:255], S15A[1:-2] + h('F3 55 62')),
    ('T15b', T300[255:], h('72 C6 BF FB 1C 79 38 4E 36 A5 DC E5 CD 79 CA 58 AB E2 87 EA ED 54 9E 67 2C 6B FF B1 C7 '
                           '9E AA B1 00')),
)


class TestTable(unittest.TestCase):

    def test_complete_and_prefix_free(self):
        self.assertEqual(len(hc.CODES), 258)
        self.assertEqual(sum(Fraction(1, 2 ** len(c)) for c in hc.CODES), 1)
        codes = sorted(hc.CODES)
        for a, b in zip(codes, codes[1:]):
            self.assertFalse(b.startswith(a), (a, b))
        self.assertEqual((min(map(len, hc.CODES)), max(map(len, hc.CODES))), (3, 15))

    def test_fixed_bytes(self):
        self.assertEqual(hc.top_pack(b'')[:2], hc.TOP_RAW)
        self.assertEqual(hc.CODES[hc.END].ljust(16, '0'), format(0xAAC4, '016b'))
        self.assertEqual(hc.CODES[hc.RAW].ljust(16, '0'), format(0x9FE4, '016b'))

    def test_vector_strings(self):
        self.assertEqual((len(L255), len(T300), T300[255:]), (255, 300, b'de MD1ABC, Test der Framegrenze. 73 de MD1AB\r'))


class TestSp(unittest.TestCase):

    def test_encoder_vectors(self):
        self.assertEqual(hc.sp_pack(b''), b'')                              # S1
        for name, plain, frame in SP_VECTORS:
            self.assertEqual(hc.sp_pack(plain), frame, name)
            self.assertEqual(hc.sp_unpack(frame), plain, name)
        self.assertEqual((len(S13), len(S15A)), (201, 169))

    def test_frames(self):
        self.assertEqual(hc.sp_frames(T300, 256), [S15A, S15B])
        for paclen in (2, 10, 128, 255, 256):
            for frame in hc.sp_frames(bytes(range(256)) * 3, paclen):
                self.assertLessEqual(len(frame), paclen)

    def test_decoder_vectors(self):
        for name, frame, want in (('SD1', '03 49 20', b'eeee'), ('SD2', '03 49 21', None), ('SD3', '03 49 20 00', None),
                                  ('SD4', '04 49 20', None), ('SD5', '02 49 20', None), ('SD6', '03', None),
                                  ('SD7', 'FF', None), ('SD8', 'FF 41', b'A')):
            self.assertEqual(hc.sp_unpack(h(frame)), want, name)

    def test_end_and_raw_are_invalid(self):
        bits = hc.CODES[hc.END] + '0'
        self.assertIsNone(hc.sp_unpack(bytes((0,)) + int(bits, 2).to_bytes(2, 'big')))

    def test_too_long(self):
        self.assertIsNone(hc.sp_unpack(b'\xff' * 257))
        with self.assertRaises(ValueError):
            hc.sp_pack(b'x' * 256)

    def test_random_round_trip(self):
        rng = random.Random('sp-comp')
        for _ in range(500):
            data = bytes(rng.choice(b'etaoin shrdlu\r' if rng.random() < .7 else range(256))
                         for _ in range(rng.randint(1, 255)))
            frame = hc.sp_pack(data)
            self.assertLessEqual(len(frame), len(data) + 1)
            self.assertEqual(hc.sp_unpack(frame), data)

    def test_any_frame_no_exception(self):
        rng = random.Random('sp-fuzz')
        for _ in range(3000):
            frame = bytes(rng.getrandbits(8) for _ in range(rng.randint(0, 300)))
            res = hc.sp_unpack(frame)
            self.assertTrue(res is None or isinstance(res, bytes))


class TestTop(unittest.TestCase):

    def test_encoder_vectors(self):
        for name, plain, unit in TOP_VECTORS:
            self.assertEqual(hc.top_pack(plain), unit, name)
            self.assertEqual(hc.TopDecoder().feed(unit), plain, name)

    def test_decoder_vectors(self):
        for name, frames, want in (
                ('TD1', ['49 55 62 9F E4 01 65'], [b'eeee']),
                ('TD2', ['01 A1 4B 6E 35', 'FF D8 E3 C9 DE AA B1 00'], [b'Hallo M', b'D1ABC\r']),
                ('TD3', ['9F E4 02', '84 94'], [b'', b'\x84\x94']),
                ('TD4', ['AA C4'], [b''])):
            dec = hc.TopDecoder()
            self.assertEqual([dec.feed(h(f)) for f in frames], want, name)

    def test_length_zero_means_no_raw_bytes(self):
        dec = hc.TopDecoder()
        self.assertEqual(dec.feed(h('9F E4 00') + hc.top_pack(b'eeee')), b'eeee')

    def test_frames_fit_paclen(self):
        self.assertEqual(len(hc.top_frames(b'\0' * 255, 256)[0]), 256)      # 253 + 3: T14 would be 258
        for paclen in (4, 10, 128, 256):
            for unit in hc.top_frames(bytes(range(256)) * 3, paclen):
                self.assertLessEqual(len(unit), paclen)

    def test_stream_round_trip(self):
        rng = random.Random('top-comp')
        dec = hc.TopDecoder()
        for _ in range(300):
            data = bytes(rng.choice(b'etaoin shrdlu\r' if rng.random() < .7 else range(256))
                         for _ in range(rng.randint(0, 600)))
            units = hc.top_frames(data, rng.choice((16, 128, 256)))
            stream = b''.join(units)
            cut = sorted(rng.sample(range(len(stream) + 1), min(3, len(stream) + 1)))
            pieces = [stream[a:b] for a, b in zip([0] + cut, cut + [len(stream)])]
            self.assertEqual(b''.join(dec.feed(p) for p in pieces), data)

    def test_any_input_no_exception_and_bounded(self):
        rng = random.Random('top-fuzz')
        dec = hc.TopDecoder()
        for _ in range(2000):
            frame = bytes(rng.getrandbits(8) for _ in range(rng.randint(0, 300)))
            out = dec.feed(frame)
            self.assertLessEqual(len(out), len(frame) * 8 // 3 + 1)
            self.assertLess(dec._nbits, 24)

    def test_reset(self):
        dec = hc.TopDecoder()
        dec.feed(h('9F E4 05 41'))
        dec.reset()
        self.assertEqual(dec.feed(hc.top_pack(b'eeee')), b'eeee')


if __name__ == '__main__':
    unittest.main()
