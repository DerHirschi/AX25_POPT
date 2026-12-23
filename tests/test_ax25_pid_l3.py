""" PIDByte.decode: AX.25 layer-3 PIDs (yy01yyyy, yy10yyyy) were never recognised because a
3-char slice of the bit string was compared with 2-char strings. """
import unittest

from ax25.ax25_l2.ax25dec_enc import PIDByte


class TestPidLayer3(unittest.TestCase):
    def _flag(self, value):
        pid = PIDByte()
        pid.decode(value)
        return pid.flag, pid.hex

    def test_yy01yyyy_is_ax25_l3(self):
        for value in (0x10, 0x1F, 0x50, 0x9A, 0xD5):
            self.assertEqual(self._flag(value), ('AX.25 (L3)', value), hex(value))

    def test_yy10yyyy_is_ax25_l3(self):
        for value in (0x20, 0x2F, 0x60, 0xA3, 0xE0):
            self.assertEqual(self._flag(value), ('AX.25 (L3)', value), hex(value))

    def test_others_stay_unknown(self):
        for value in (0x02, 0x40, 0x80, 0xC0, 0xF1, 0xFE):
            self.assertEqual(self._flag(value), ('Unknown PID', value), hex(value))

    def test_known_pids_unchanged(self):
        self.assertEqual(self._flag(0xF0)[0], 'Text (NO L3)')
        self.assertEqual(self._flag(0xCF)[1], 0xCF)


if __name__ == '__main__':
    unittest.main()
