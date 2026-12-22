"""
AX.25 frame length (TNC finding A2, TNC>AX25-30): AX25Frame._validate checked '256 < len < 15', never true, so
frames of any length were encoded and decoded. Now the whole frame must be FRAME_MIN..FRAME_MAX bytes; an info
field over our N1 of 256 stays allowed up to FRAME_INFO_MAX (other stations, e.g. Dire Wolf, send up to 2048).
"""
import unittest

from ax25.ax25Error import AX25DecodingERROR, AX25EncodingERROR
from ax25.ax25_l2.ax25dec_enc import FRAME_INFO_MAX, FRAME_MAX, FRAME_MIN, AX25Frame


def ui(info: bytes, vias=()):
    f = AX25Frame(dict(from_call_str='MD1AAA', to_call_str='MD2BBB', via_calls=list(vias)))
    f.ctl_byte.UIcByte()
    f.pid_byte.text()
    f.ctl_byte.cmd = True
    f.payload = info
    return f


class TestFrameLength(unittest.TestCase):
    def roundtrip(self, info, vias=()):
        f = ui(info, vias)
        f.encode_ax25frame()
        g = AX25Frame()
        g.decode_ax25frame(bytes(f.data_bytes))
        return bytes(g.payload)

    def test_limits(self):
        self.assertEqual(FRAME_MIN, 15)
        self.assertEqual(FRAME_MAX, 70 + 2 + 1 + FRAME_INFO_MAX)

    def test_long_info_of_other_stations_passes(self):
        for n in (0, 256, 257, 1000, FRAME_INFO_MAX):
            self.assertEqual(len(self.roundtrip(b'x' * n, vias=['MD5DIG'] * 8)), n)

    def test_overlong_frame_not_encoded(self):
        with self.assertRaises(AX25EncodingERROR):
            ui(b'x' * 3000).encode_ax25frame()

    def test_overlong_frame_not_decoded(self):
        f = ui(b'x' * FRAME_INFO_MAX, vias=['MD5DIG'] * 8)
        f.encode_ax25frame()
        raw = bytes(f.data_bytes) + b'y' * 100                 # over FRAME_MAX
        with self.assertRaises(AX25DecodingERROR):
            AX25Frame().decode_ax25frame(raw)


if __name__ == '__main__':
    unittest.main()
