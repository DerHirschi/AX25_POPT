""" fnc/crc_fnc: the AutoBIN/YAPP CRC table is built from the polynomial 0x1021 (license cleanup R42,
KOORDINATION>CLEANUP-18). The results must stay as before (fixed vectors taken from the old table). """
import binascii
import unittest

from fnc import crc_fnc
from fnc.crc_fnc import CRC_TAB, get_crc, init_crctab

VECTORS = [                                    # data, get_crc(data), get_crc(data, 0x1234)
    (b'', 0x0000, 0x1234),
    (b'\x00', 0x0000, 0x0673),
    (b'A', 0x0041, 0x0632),
    (b'123456789', 0xBEEF, 0x62C7),
    (bytes(range(256)), 0x33FC, 0xCD6C),
    (b'\xff' * 1000, 0x0D08, 0xC994),
    (b'PoPT AutoBIN test line\r', 0xCF38, 0x45F2),
]


class CrcPolyTest(unittest.TestCase):
    def test_results_as_before(self):
        for data, plain, chained in VECTORS:
            self.assertEqual(plain, get_crc(data), data[:12])
            self.assertEqual(chained, get_crc(data, 0x1234), data[:12])

    def test_table_matches_binascii(self):
        """ entry n = n * x^16 mod 0x1021, the same as the CCITT CRC of the single byte n with start 0 """
        self.assertEqual(256, len(CRC_TAB))
        self.assertEqual([binascii.crc_hqx(bytes([n]), 0) for n in range(256)], CRC_TAB)
        self.assertEqual(0x7FFF80, sum(CRC_TAB))

    def test_built_from_the_polynomial(self):
        self.assertEqual(0x1021, crc_fnc.CRC16_POLY)
        self.assertEqual(CRC_TAB, init_crctab())
        self.assertNotEqual(CRC_TAB, init_crctab(0x8005))

    def test_block_wise(self):
        data = bytes(range(256)) * 7
        crc = 0
        for i in range(0, len(data), 100):
            crc = get_crc(data[i:i + 100], crc)
        self.assertEqual(get_crc(data), crc)


if __name__ == '__main__':
    unittest.main()
