import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import random
import unittest

from ax25 import crc_x25, crc16_arc
from ax25.ax25_l2.ax25Kiss import crc16_smack

try:
    import crcmod.predefined as _crcmod
except ImportError:         # crcmod is no longer a requirement: the comparison runs where it is installed
    _crcmod = None


class TestCrcCheckValues(unittest.TestCase):
    def test_x25(self):
        self.assertEqual(crc_x25(b'123456789'), 0x906E)
        self.assertEqual(crc_x25(b''), 0x0000)

    def test_arc(self):
        self.assertEqual(crc16_arc(b'123456789'), 0xBB3D)
        self.assertEqual(crc16_arc(b''), 0x0000)
        self.assertIs(crc16_smack, crc16_arc)

    def test_types(self):
        data = b'\x00\x82\xa0\xa4\xa6@@\xe0'
        self.assertEqual(crc_x25(data), crc_x25(bytearray(data)))
        self.assertEqual(crc_x25(data), crc_x25(memoryview(data)))


@unittest.skipIf(_crcmod is None, 'crcmod not installed')
class TestCrcAgainstCrcmod(unittest.TestCase):
    """ Every polynomial PoPT used from crcmod: 'x-25' (AX.25/AXIP/KISS) and 'crc-16' (SMACK) """
    def test_random_frames(self):
        ref_x25 = _crcmod.mkCrcFun('x-25')
        ref_arc = _crcmod.mkCrcFun('crc-16')
        rnd = random.Random(10093)
        for length in list(range(0, 40)) + [rnd.randrange(40, 400) for _ in range(300)]:
            data = bytes(rnd.randrange(256) for _ in range(length))
            self.assertEqual(crc_x25(data), ref_x25(data), data.hex())
            self.assertEqual(crc16_arc(data), ref_arc(data), data.hex())


if __name__ == '__main__':
    unittest.main()
