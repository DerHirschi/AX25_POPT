"""
Characterization of the KISS / SMACK / AGWPE framing (ax25/ax25_l2/ax25Kiss.py, ax25AGWPE.py).

Pins today's behaviour, known deviations included (finding ids K1-K5 of
DEV-AX25/berichte/BERICHT_AX25_ANALYSE.md). Round X3 changes the framing; it changes exactly
the tests of the findings it fixes, with a reason, nothing else.
"""
import logging
import random
import unittest

import cli  # noqa: import order (circular imports in PoPT)
from ax25 import crc_x25
from ax25.ax25_l2.ax25AGWPE import AGWPEHandler
from ax25.ax25_l2.ax25Kiss import Kiss, FEND, FESC
from fnc.crc_fnc import crc16_ccitt

# a small valid AX.25 frame (SABM MD2XYZ-5 > MD1ABC), built by hand
AX25 = bytes(ord(c) << 1 for c in 'MD1ABC') + b'\xe0' + bytes(ord(c) << 1 for c in 'MD2XYZ') + b'\x6b\x3f'


def setUpModule():
    logging.disable(logging.WARNING)      # the KISS code logs WARNING per odd frame; not part of these tests


def tearDownModule():
    logging.disable(logging.NOTSET)


def kiss(**cfg):
    return Kiss(dict(cfg))


class TestKissEncode(unittest.TestCase):
    def test_data_frame_channel_0(self):
        self.assertEqual(kiss().encode_tnc(AX25), FEND + b'\x00' + AX25 + FEND)

    def test_channels(self):
        for ch in range(8):
            self.assertEqual(kiss().encode_tnc(AX25, ch)[:2], FEND + bytes([ch << 4]))

    def test_escaping(self):
        self.assertEqual(kiss().encode_tnc(b'\x01\xc0\x02\xdb\x03'), b'\xc0\x00\x01\xdb\xdc\x02\xdb\xdd\x03\xc0')

    def test_disabled_passes_through(self):
        self.assertEqual(kiss(parm_kiss_is_on=False).encode_tnc(AX25), AX25)

    def test_k3_fcs_on_raises_type_error(self):
        """ K3: bytes + int (crc_x25 returns int) - every TX with FCS 'on' fails today """
        with self.assertRaises(TypeError):
            kiss(parm_kiss_fcs_mode='on').encode_tnc(AX25)
        with self.assertRaises(TypeError):
            kiss(parm_kiss_fcs_mode='on').kiss_ax25kernel(AX25)
        self.assertIsInstance(crc_x25(AX25), int)

    def test_k8_smack_encode_raises(self):
        """ K8: crc16_ccitt() returns bytes, encode_tnc calls .to_bytes() on it - SMACK TX fails """
        self.assertIsInstance(crc16_ccitt(AX25), bytes)
        k = kiss()
        k._is_smack, k._fcs_mode = True, 'on'
        with self.assertRaises(AttributeError):
            k.encode_tnc(AX25)
        k._fcs_mode = 'off'                                     # SMACK without FCS: no CRC appended
        self.assertEqual(k.encode_tnc(AX25), FEND + b'\x80' + AX25 + FEND)

    def test_parameter_frames(self):
        """ Characterization: parameter frames start with a double FEND (KISS_TXD() already holds one) """
        k = kiss(parm_kiss_TXD=35, parm_kiss_Pers=160, parm_kiss_Slot=30, parm_kiss_Tail=15, parm_kiss_F_Duplex=0)
        self.assertEqual(k.set_all_parameter(),
                         b'\xc0\xc0\x01\x23\xc0' b'\xc0\xc0\x02\xa0\xc0' b'\xc0\xc0\x03\x1e\xc0'
                         b'\xc0\xc0\x04\x0f\xc0' b'\xc0\xc0\x05\x00\xc0')
        self.assertEqual(k.set_all_parameter_ax25kernel()[0], b'\xc0\x01\x23')
        self.assertEqual(kiss(parm_kiss_channel=2).set_all_parameter()[:5], b'\xc0\xc0\x21\x23\xc0')
        self.assertEqual(kiss(parm_set_kiss_param=False).set_all_parameter(), b'')

    def test_start_end_commands(self):
        k = kiss(parm_kiss_init_cmd=[(b'\x1b@K', True)], parm_kiss_end_cmd=[(b'\xc0\xff\xc0', False)])
        self.assertEqual((k.device_start(), k.device_end()), (b'\x1b@K\r', b'\xc0\xff\xc0'))
        k = kiss(parm_kiss_init_cmd=b'\x1b@K\r', parm_kiss_end_cmd=b'\xc0\xff\xc0')     # old config format
        self.assertEqual((bytes(k.device_start()), bytes(k.device_end())), (b'\x1b@K\r', b'\xc0\xff\xc0'))
        k = kiss(parm_kiss_send_init=False, parm_kiss_send_close=False)
        self.assertEqual((k.device_start(), k.device_end()), (b'', b''))


class TestKissDecode(unittest.TestCase):
    def test_single_frame(self):
        self.assertEqual(kiss().decode_tnc_multi_ch(FEND + b'\x00' + AX25 + FEND), (AX25, 0))

    def test_channel_number(self):
        self.assertEqual(kiss().decode_tnc_multi_ch(FEND + b'\x30' + AX25 + FEND), (AX25, 3))

    def test_escape_roundtrip_random(self):
        rng = random.Random(7)
        for _ in range(500):
            data = bytes(rng.choice((0xc0, 0xdb, 0xdc, 0xdd, rng.randrange(256))) for _ in range(rng.randint(1, 60)))
            k = kiss()
            self.assertEqual(k.decode_tnc_multi_ch(k.encode_tnc(data)), (data, 0), data.hex())

    def test_not_a_data_frame(self):
        """ Command byte with low nibble != 0 (parameter frames, echo of own commands) is dropped """
        self.assertEqual(kiss().decode_tnc_multi_ch(b'\xc0\x01\x23\xc0'), (None, None))

    def test_incomplete_buffers(self):
        k = kiss()
        for buf in (b'', b'\xc0', b'\xc0\xc0', FEND + b'\x00' + AX25, b'\x00' + AX25 + FEND):
            self.assertEqual(k.decode_tnc_multi_ch(buf), (None, None), buf)

    def test_k1_two_frames_in_one_buffer(self):
        """ K1: no stream framing - two frames in one read come back as ONE frame """
        frame, ch = kiss().decode_tnc_multi_ch(FEND + b'\x00' + AX25 + FEND + FEND + b'\x00' + AX25 + FEND)
        self.assertEqual(ch, 0)
        self.assertEqual(frame, AX25 + FEND + FEND + b'\x00' + AX25)

    def test_k2_leading_double_fend_switches_to_smack(self):
        """ K2: C0 C0 00 ... is read as SMACK channel 12; the port stays in SMACK/FCS 'on' afterwards """
        k = kiss()
        self.assertEqual(k.decode_tnc_multi_ch(FEND + FEND + b'\x00' + AX25 + FEND), (None, 12))
        self.assertTrue(k._is_smack)
        self.assertEqual(k._fcs_mode, 'on')
        with self.assertRaises(AttributeError):                # K2 + K8: no TX any more
            k.encode_tnc(AX25)

    def test_disabled_passes_through(self):
        self.assertEqual(kiss(parm_kiss_is_on=False).decode_tnc_multi_ch(b'xyz'), (b'xyz', 0))

    def test_fcs_on_receive(self):
        crc = crc_x25(b'\x00' + AX25).to_bytes(2, 'little')
        self.assertEqual(kiss(parm_kiss_fcs_mode='on').decode_tnc_multi_ch(FEND + b'\x00' + AX25 + crc + FEND),
                         (AX25, 0))
        # bad CRC: the frame is passed on with the two CRC bytes (and one WARNING)
        self.assertEqual(kiss(parm_kiss_fcs_mode='on').decode_tnc_multi_ch(FEND + b'\x00' + AX25 + b'\x00\x00' + FEND),
                         (AX25 + b'\x00\x00', 0))

    def test_k4_fcs_auto(self):
        crc = crc_x25(b'\x00' + AX25).to_bytes(2, 'little')
        k = kiss(parm_kiss_fcs_mode='auto')
        self.assertEqual(k.decode_tnc_multi_ch(FEND + b'\x00' + AX25 + crc + FEND), (AX25, 0))
        self.assertEqual(k._fcs_mode, 'on')                     # K4: one matching CRC switches for good
        k = kiss(parm_kiss_fcs_mode='auto')
        for _ in range(4):
            self.assertEqual(k.decode_tnc_multi_ch(FEND + b'\x00' + AX25 + FEND), (AX25, 0))
        self.assertEqual(k._fcs_mode, 'off')                    # four misses switch off

    def test_k8_smack_receive_drops_every_frame(self):
        """ K8: received CRC (int) is compared with crc16_ccitt() (bytes) - never equal """
        k = kiss()
        good = FEND + b'\x80' + AX25 + crc16_ccitt(b'\x80' + AX25) + FEND
        self.assertEqual(k.decode_tnc_multi_ch(good), (None, 8))
        self.assertTrue(k._is_smack)
        self.assertEqual(k._fcs_mode, 'on')
        self.assertEqual(kiss().decode_tnc_multi_ch(FEND + b'\x80' + AX25 + b'\x00\x00' + FEND), (None, 8))


class TestKissAx25Kernel(unittest.TestCase):
    """ Linux kernel port (AF_PACKET): one leading KISS byte, the kernel (mkiss) escapes itself """

    def test_k9_tx_escapes(self):
        """ K9: TX escapes C0/DB although the kernel driver does that itself (to verify on a kernel port) """
        self.assertEqual(kiss().kiss_ax25kernel(AX25 + b'\xc0\xdb'), b'\x00' + AX25 + b'\xdb\xdc\xdb\xdd')

    def test_k9_rx_drops_first_frame_byte(self):
        """ K9: de_kiss_ax25kernel strips the KISS byte and then one more (the first address byte) """
        k = kiss()
        self.assertEqual(k.de_kiss_ax25kernel(b'\x00' + AX25), AX25[1:])
        self.assertEqual(k.de_kiss_ax25kernel(b'\x10' + AX25), AX25[1:])     # channel 1 accepted (WARNING)
        self.assertEqual(k.de_kiss_ax25kernel(b'\x00\x00' + AX25 + b'\xdb\xdc'), AX25 + b'\xc0')

    def test_short_and_command(self):
        k = kiss()
        self.assertIsNone(k.de_kiss_ax25kernel(b'\x00'))
        self.assertIsNone(k.de_kiss_ax25kernel(b'\x01' + AX25))     # command byte, not data


class TestUnknownKissFrame(unittest.TestCase):
    def test_classification(self):
        cases = [
            (FEND + b'\x00' + AX25 + FEND, False),
            (b'\x11', True), (b'\x18', True), (b'\x1b', True),
            (b'@K\r', True), (b'\xff\x03', True), (b'\xff\x00', True), (b'\xc0\xff\xc0', True),
            (b'\xc0\x01\x23\xc0', True),
            (b'\xc0\x20abc\xc0', True),
            (b'no kiss', True),
            (b'ab', False),
        ]
        for inp, res in cases:
            self.assertEqual(kiss().unknown_kiss_frame(inp), res, inp)
        self.assertEqual(kiss(parm_kiss_is_on=False).unknown_kiss_frame(b'abc'), b'abc')

    def test_tnc_emu_state(self):
        k = kiss()
        k.unknown_kiss_frame(b'\x1b')
        self.assertTrue(k._is_tnc_emu_esc)
        k.unknown_kiss_frame(b'@K\r')
        self.assertTrue(k._is_tnc_emu_kiss)
        k.unknown_kiss_frame(b'\xc0\xff\xc0')
        self.assertFalse(k._is_tnc_emu_kiss)

    def test_k5_high_channel_byte_switches_to_smack(self):
        k = kiss()
        self.assertTrue(k.unknown_kiss_frame(b'\xc0\x90abc\xc0'))
        self.assertTrue(k._is_smack)                              # K5
        self.assertEqual(k._fcs_mode, 'on')

    def test_other_channel_changes_tnc_channel(self):
        k = kiss()
        k.unknown_kiss_frame(b'\xc0\x30abc\xc0')
        self.assertEqual(k._tnc_ch, 3)


class TestAGWPE(unittest.TestCase):
    def test_k_frame_roundtrip(self):
        agw = AGWPEHandler({})
        raw = agw.encode_tnc(AX25)
        self.assertEqual(len(raw), 36 + 1 + len(AX25))
        self.assertEqual((raw[4], int.from_bytes(raw[28:32], 'little')), (0x4B, len(AX25) + 1))
        self.assertEqual(bytes(agw.decode_tnc(raw)), AX25)

    def test_no_stream_framing(self):
        """ Like K1: a read must hold exactly one AGWPE frame """
        agw = AGWPEHandler({})
        raw = agw.encode_tnc(AX25)
        self.assertIsNone(agw.decode_tnc(raw + raw))
        self.assertIsNone(agw.decode_tnc(raw[:-1]))
        self.assertIsNone(agw.decode_tnc(raw[:20]))

    def test_other_kinds_give_no_frame(self):
        agw = AGWPEHandler({})
        for kind in (b'R', b'G', b'k', b'X'):
            raw = bytearray(36)
            raw[4] = kind[0]
            self.assertIsNone(agw.decode_tnc(bytes(raw)), kind)


if __name__ == '__main__':
    unittest.main()
