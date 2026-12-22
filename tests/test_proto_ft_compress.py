"""Protocol tests: DIDADIT compression types (WinSTOP, ax25/ax25_ft/ft_compress.py), hard input from the peer.

The packed stream and the COMPRESS line come from the peer. The unpacker must never hand out much more than the
announced SIZE (zip bomb): _unpack_part checks the size only after a whole feed(). Skipped without ft_compress
(before the WinSTOP merge). Findings as expectedFailure (owner DEV-FileTransfer).
"""
import gzip
import unittest

try:
    from ax25.ax25_ft import ft_compress as fc
except ImportError:         # before the WinSTOP merge
    fc = None

SIZE = 4096


def _out(unpacker, data):
    """ bytes handed out by one feed() """
    return sum(len(p) for p in unpacker.feed(data))


@unittest.skipIf(fc is None, 'no ft_compress (WinSTOP not merged)')
class TestOffers(unittest.TestCase):

    def test_names_case_and_unknown(self):
        self.assertEqual(fc.parse_offers('GZIP,100,PPMd,50,foo,1'), {'gzip': 100})
        self.assertEqual(fc.parse_offers('gzip'), {})
        self.assertEqual(fc.parse_offers('gzip,-1,gzip,1e3,gzip,'), {})
        self.assertEqual(fc.parse_offers(None), {})

    def test_at_most_eight_pairs(self):
        line = ','.join(f'x{i},{i}' for i in range(8)) + ',gzip,10'
        self.assertEqual(fc.parse_offers(line), {})

    @unittest.expectedFailure   # TESTWACHE 22.12. (FT-C2, klein): str.isdigit takes non-ASCII digits from the wire
    def test_only_ascii_digits(self):
        self.assertEqual(fc.parse_offers('gzip,١٢٣'), {})
        self.assertEqual(fc.parse_offers('gzip,²'), {})

    def test_choose_smallest_enabled_and_smaller_than_file(self):
        self.assertEqual(fc.choose({'gzip': 900, 'LZH': 100}, ['gzip'], 1000), 'gzip')
        self.assertEqual(fc.choose({'gzip': 1000}, ['gzip'], 1000), '')
        self.assertEqual(fc.choose({'gzip': 10}, [], 1000), '')
        self.assertEqual(fc.choose({'LZH': 10}, ['LZH'], fc.LZH_MAX + 1), '')


@unittest.skipIf(fc is None, 'no ft_compress (WinSTOP not merged)')
class TestUnpack(unittest.TestCase):

    def test_gzip_roundtrip_and_damage(self):
        raw = bytes(range(256)) * 64
        packed = gzip.compress(raw, 9, mtime=0)
        u = fc.unpacker('GZip', len(raw))
        self.assertEqual(b''.join(u.feed(packed)) + u.end(), raw)
        for bad in (packed[:-5], packed + b'x', packed[:10] + b'\xff' * 20 + packed[30:]):
            u = fc.unpacker('gzip', len(raw))
            with self.assertRaises(fc.CompressError):
                u.feed(bad)
                u.end()

    def test_lzh_length_head_must_be_size(self):
        raw = b'MD1ABC DIDADIT ' * 20
        packed = fc.TYPES['LZH'][0](raw)
        u = fc.unpacker('lzh', len(raw) + 1)
        u.feed(packed)
        with self.assertRaises(fc.CompressError):
            u.end()
        self.assertIsNone(fc.unpacker('LZH', fc.LZH_MAX + 1))

    @unittest.expectedFailure   # TESTWACHE 22.12. (FT-C1, mittel): one feed() of a gzip bomb hands out everything
    def test_gzip_bomb_one_feed_bounded(self):
        """ 16 KiB of gzip (16 MiB of zeros, one rx chunk) for SIZE 4096: at most SIZE + one CHUNK out """
        packed = gzip.compress(b'\0' * (16 << 20), 9)
        self.assertLess(len(packed), 64 * 1024)
        self.assertLessEqual(_out(fc.unpacker('gzip', SIZE), packed), SIZE + fc.CHUNK)

    @unittest.skipUnless(fc is not None and 'LZMA' in fc.TYPES, 'no lzma')
    @unittest.expectedFailure   # TESTWACHE 22.12. (FT-C1): LZMA the same, ratio about 6000:1 (off by default)
    def test_lzma_bomb_one_feed_bounded(self):
        import lzma
        packed = lzma.compress(b'\0' * (16 << 20), format=lzma.FORMAT_XZ)
        self.assertLessEqual(_out(fc.unpacker('LZMA', SIZE), packed), SIZE + fc.CHUNK)


if __name__ == '__main__':
    unittest.main()
