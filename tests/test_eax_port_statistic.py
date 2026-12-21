"""
Review R17 rest (DEV-Plan-Protokoll, P0): an I frame of an EAX.25 connection of other stations (source SSID
bits '01', modulo 128) has two control octets. The modulo-8 reading of get_frame_conf() takes the second one
as PID, so payload_len is one byte too big. The port statistic must take the payload length from the
modulo-128 reading conf['eax']; the frame count (ctl_flag) stays as it is (DEV-GUI, GUI>PLAN-PROTOKOLL-1).
"""
import unittest

from ax25.ax25_l2.ax25dec_enc import AX25Frame
from ax25.ax25_util.ax25PortStatistic import PortStatistic

HEAD = bytes(ord(c) << 1 for c in 'MD1ABC') + b'\xe0' + bytes(ord(c) << 1 for c in 'MD2XYZ')


def _conf(raw):
    frame = AX25Frame()
    frame.decode_ax25frame(raw)
    return frame.get_frame_conf()


class TestEaxPayloadInPortStatistic(unittest.TestCase):
    def test_eax_i_frame_counts_the_real_payload(self):
        conf = _conf(HEAD + b'\x21' + b'\x14\x0a\xf0hallo')     # EAX: N(S) 10, N(R) 5, PID F0, 5 bytes
        self.assertEqual(conf['eax']['payload_len'], 5)
        stat = PortStatistic()
        stat.add_frame(1, conf)
        row = stat._stat_buf[1]
        self.assertEqual(row['DATA'], 5)
        self.assertEqual((row['n_I'], row['N_pack']), (1, 1))
        self.assertEqual(row['DATA_W_HEADER'], len(conf['ax25_raw']))

    def test_plain_frame_unchanged(self):
        conf = _conf(HEAD + b'\x61' + b'\x14\xf0hallo')        # modulo 8
        self.assertNotIn('eax', conf)
        stat = PortStatistic()
        stat.add_frame(1, conf)
        self.assertEqual(stat._stat_buf[1]['DATA'], 5)


if __name__ == '__main__':
    unittest.main()
