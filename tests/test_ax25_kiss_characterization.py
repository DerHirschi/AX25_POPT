"""
Characterization of the KISS / SMACK / AGWPE framing (ax25/ax25_l2/ax25Kiss.py, ax25AGWPE.py).

Pinned the behaviour of 2.127.24 in round X1 (finding ids K1-K11, H1 of
DEV-AX25/berichte/BERICHT_AX25_ANALYSE.md). Round X3 fixed the KISS framing; the tests of the
fixed findings were changed to the new behaviour, each with its reason ("X3:"), nothing else.
"""
import logging
import random
import unittest

import cli  # noqa: import order (circular imports in PoPT)
from ax25 import crc_x25
from ax25.ax25_l2.ax25AGWPE import AGWPEHandler, AGWPEDeframer
from ax25.ax25_l2.ax25Kiss import Kiss, KissDeframer, FEND, FESC, crc16_smack
from ax25.ax25_ports.port_limits import KISS_DEFAULTS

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

    def test_k3_fcs_on(self):
        """ X3 (K3): FCS 'on' sends; before: bytes + int -> TypeError on every TX.
            The CRC covers the command byte like on receive (round trip) """
        k = kiss(parm_kiss_fcs_mode='on')
        raw = k.encode_tnc(AX25)
        self.assertEqual(raw, FEND + b'\x00' + AX25 + crc_x25(b'\x00' + AX25).to_bytes(2, 'little') + FEND)
        self.assertEqual(kiss(parm_kiss_fcs_mode='on').decode_tnc_multi_ch(raw), (AX25, 0))
        raw = k.encode_tnc(AX25, 2)
        self.assertEqual(kiss(parm_kiss_fcs_mode='on').decode_tnc_multi_ch(raw), (AX25, 2))
        self.assertEqual(kiss(parm_kiss_fcs_mode='on').kiss_ax25kernel(AX25),
                         b'\x00' + AX25 + crc_x25(b'\x00' + AX25).to_bytes(2, 'little'))

    def test_k8_k10_smack_encode(self):
        """ X3 (K8/K10): SMACK sends: CRC16 (SMACK 1.0) over command byte + data, low byte first, escaped.
            Before: AttributeError (crc16_ccitt() returned bytes), CRC-CCITT, no escaping """
        self.assertEqual(crc16_smack(b'123456789'), 0xBB3D)          # CRC-16/ARC check value = SMACK table
        k = kiss()
        k._is_smack = True
        crc = crc16_smack(b'\x80' + AX25).to_bytes(2, 'little')
        self.assertEqual(k.encode_tnc(AX25), FEND + b'\x80' + (AX25 + crc).replace(b'\xdb', b'\xdb\xdd')
                         .replace(b'\xc0', b'\xdb\xdc') + FEND)
        self.assertEqual(kiss().decode_tnc_multi_ch(k.encode_tnc(AX25)), (AX25, 0))
        data = b'\xc0\xdb' + AX25 + b'\xc0'
        for ch in range(8):                                     # channel 4: command byte 0xC0 is escaped too
            raw = k.encode_tnc(data, ch)
            self.assertEqual(raw.count(FEND), 2, ch)
            self.assertEqual(kiss().decode_tnc_multi_ch(raw), (data, ch), ch)

    def test_parameter_frames(self):
        """ X3: one FEND per parameter frame; before: FEND FEND cmd val FEND (an empty frame first,
            for the kernel port even C0 cmd val) """
        k = kiss(parm_kiss_TXD=35, parm_kiss_Pers=160, parm_kiss_Slot=30, parm_kiss_Tail=15, parm_kiss_F_Duplex=0)
        self.assertEqual(k.set_all_parameter(),
                         b'\xc0\x01\x23\xc0' b'\xc0\x02\xa0\xc0' b'\xc0\x03\x1e\xc0'
                         b'\xc0\x04\x0f\xc0' b'\xc0\x05\x00\xc0')
        self.assertEqual(k.set_all_parameter_ax25kernel()[0], b'\x01\x23')
        txd = bytes([KISS_DEFAULTS['parm_kiss_TXD']])                         # R41-5: one source of fallbacks
        self.assertEqual(kiss(parm_kiss_channel=2).set_all_parameter()[:4], b'\xc0\x21' + txd + b'\xc0')
        self.assertEqual(kiss(parm_set_kiss_param=False).set_all_parameter(), b'')

    def test_start_end_commands(self):
        k = kiss(parm_kiss_init_cmd=[(b'\x1b@K', True)], parm_kiss_end_cmd=[(b'\xc0\xff\xc0', False)])
        self.assertEqual((k.device_start(), k.device_end()), (b'\x1b@K\r', b'\xc0\xff\xc0'))
        k = kiss(parm_kiss_init_cmd=b'\x1b@K\r', parm_kiss_end_cmd=b'\xc0\xff\xc0')     # old config format
        self.assertEqual((bytes(k.device_start()), bytes(k.device_end())), (b'\x1b@K\r', b'\xc0\xff\xc0'))
        k = kiss(parm_kiss_send_init=False, parm_kiss_send_close=False)
        self.assertEqual((k.device_start(), k.device_end()), (b'', b''))

    def test_h1_jhost1_never_in_start_sequence(self):
        """ X3 (H1): JHOST1 puts a TheFirmware TNC into WA8DED host mode - skipped in the KISS start sequence """
        k = kiss(parm_kiss_init_cmd=[(b'\x11\x18\x1bJHOST1', True), (b'\x1b@K', True)],
                 parm_kiss_end_cmd=[(b'\xc0\xff\xc0', False), (b'\x11\x18\x1bJHOST1', True)])
        self.assertEqual(bytes(k.device_start()), b'\x1b@K\r')
        self.assertEqual(bytes(k.device_end()), b'\xc0\xff\xc0\x11\x18\x1bJHOST1\r')    # end: back to host mode

    def test_h2_command_lists(self):
        """ X3 (H1/H2): start list leaves host mode with a host mode block, end list returns to host mode """
        from cfg.constant import TNC_KISS_START_CMD, TNC_KISS_END_CMD
        self.assertIn(b'\x00\x01\x05JHOST0', TNC_KISS_START_CMD)
        self.assertFalse([c for c in TNC_KISS_START_CMD if b'JHOST1' in c])
        self.assertIn(b'\x11\x18\x1bJHOST1\r', TNC_KISS_END_CMD)
        self.assertFalse([c for c in TNC_KISS_END_CMD if b'JHOST0' in c])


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

    def test_k11_bpq_multidrop_frames_ignored(self):
        """ K11: G8BPQ ack ($xC) and poll ($xE) are not supported - dropped, no mode switch """
        k = kiss()
        for raw in (b'\xc0\x5c\x01\x02\xc0', b'\xc0\x0e\xc0', b'\xc0\x8c\x01\x02\xc0'):
            self.assertEqual(k.decode_tnc_multi_ch(raw), (None, None), raw)
        self.assertFalse(k._is_smack)

    def test_incomplete_buffers(self):
        k = kiss()
        for buf in (b'', b'\xc0', b'\xc0\xc0', FEND + b'\x00' + AX25, b'\x00' + AX25 + FEND):
            self.assertEqual(k.decode_tnc_multi_ch(buf), (None, None), buf)

    def test_k1_decoder_still_takes_one_frame(self):
        """ K1: decode_tnc_multi_ch() takes ONE frame; the ports split the stream first (KissDeframer).
            Fed two frames at once it still returns one (the ports never do that any more) """
        frame, ch = kiss().decode_tnc_multi_ch(FEND + b'\x00' + AX25 + FEND + FEND + b'\x00' + AX25 + FEND)
        self.assertEqual(ch, 0)
        self.assertEqual(frame, AX25 + FEND + FEND + b'\x00' + AX25)

    def test_k2_leading_double_fend(self):
        """ X3 (K2): C0 C0 00 ... is a normal frame (empty frame before it); before: SMACK channel 12,
            port in SMACK/FCS 'on' for good and no TX any more """
        k = kiss()
        self.assertEqual(k.decode_tnc_multi_ch(FEND + FEND + b'\x00' + AX25 + FEND + FEND), (AX25, 0))
        self.assertFalse(k._is_smack)
        self.assertEqual(k._fcs_mode, 'off')
        self.assertEqual(k.encode_tnc(AX25), FEND + b'\x00' + AX25 + FEND)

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
        self.assertEqual(k._fcs_mode, 'auto')                   # X3 (K4): one match is no proof any more
        self.assertEqual(k.decode_tnc_multi_ch(FEND + b'\x00' + AX25 + FEND), (AX25, 0))   # a miss resets
        for _ in range(2):
            k.decode_tnc_multi_ch(FEND + b'\x00' + AX25 + crc + FEND)
        self.assertEqual(k._fcs_mode, 'auto')
        k.decode_tnc_multi_ch(FEND + b'\x00' + AX25 + crc + FEND)
        self.assertEqual(k._fcs_mode, 'on')                     # three in a row switch for good
        k = kiss(parm_kiss_fcs_mode='auto')
        for _ in range(4):
            self.assertEqual(k.decode_tnc_multi_ch(FEND + b'\x00' + AX25 + FEND), (AX25, 0))
        self.assertEqual(k._fcs_mode, 'off')                    # four misses switch off

    def test_k8_k10_smack_receive(self):
        """ X3 (K8/K10): a SMACK frame with valid CRC16 is taken (channel 0-7) and switches TX to SMACK;
            a bad CRC drops the frame without mode switch. Before: every SMACK frame dropped, channel 8-15,
            SMACK/FCS 'on' on any byte >= 0x80 """
        k = kiss()
        good = FEND + b'\x80' + AX25 + crc16_smack(b'\x80' + AX25).to_bytes(2, 'little') + FEND
        bad = FEND + b'\x80' + AX25 + b'\x00\x00' + FEND
        self.assertEqual(k.decode_tnc_multi_ch(bad), (None, 0))
        self.assertFalse(k._is_smack)
        self.assertEqual(k.decode_tnc_multi_ch(good), (AX25, 0))
        self.assertTrue(k._is_smack)
        self.assertEqual(k._fcs_mode, 'off')                    # SMACK is no KISS FCS mode
        crc = crc16_smack(b'\x90' + AX25).to_bytes(2, 'little')
        self.assertEqual(kiss().decode_tnc_multi_ch(FEND + b'\x90' + AX25 + crc + FEND), (AX25, 1))


class TestKissAx25Kernel(unittest.TestCase):
    """ Linux kernel port (AF_PACKET): one leading KISS byte, the kernel (mkiss) escapes itself """

    def test_k9_tx_no_escaping(self):
        """ X3 (K9): no escaping, the kernel driver (mkiss) escapes itself; before: C0/DB escaped twice """
        self.assertEqual(kiss().kiss_ax25kernel(AX25 + b'\xc0\xdb'), b'\x00' + AX25 + b'\xc0\xdb')

    def test_k9_rx(self):
        """ X3 (K9): only the KISS byte is stripped, no un-escaping; before: one frame byte more stripped
            (since d6f6dbcd) and DB DC turned into C0 """
        k = kiss()
        self.assertEqual(k.de_kiss_ax25kernel(b'\x00' + AX25), AX25)
        self.assertEqual(k.de_kiss_ax25kernel(b'\x10' + AX25), AX25)          # channel 1 accepted (WARNING)
        self.assertEqual(k.de_kiss_ax25kernel(b'\x00' + AX25 + b'\xdb\xdc'), AX25 + b'\xdb\xdc')
        self.assertIsNone(k.de_kiss_ax25kernel(b'\x80' + AX25))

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

    def test_k5_high_channel_byte(self):
        """ X3 (K5): an undecodable frame with command byte >= 0x80 is only logged; before: SMACK/FCS 'on' """
        k = kiss()
        self.assertTrue(k.unknown_kiss_frame(b'\xc0\x90abc\xc0'))
        self.assertFalse(k._is_smack)
        self.assertEqual(k._fcs_mode, 'off')

    def test_other_channel_keeps_tnc_channel(self):
        """ G3 (N4): a frame of another channel is only logged; before it changed the parameter channel """
        k = kiss()
        self.assertTrue(k.unknown_kiss_frame(b'\xc0\x30abc\xc0'))
        self.assertEqual(k._tnc_ch, 0)


class TestAGWPE(unittest.TestCase):
    def test_k_frame_roundtrip(self):
        agw = AGWPEHandler({})
        raw = agw.encode_tnc(AX25)
        self.assertEqual(len(raw), 36 + 1 + len(AX25))
        self.assertEqual((raw[4], int.from_bytes(raw[28:32], 'little')), (0x4B, len(AX25) + 1))
        self.assertEqual(bytes(agw.decode_tnc(raw)), AX25)

    def test_decoder_takes_one_frame(self):
        """ decode_tnc() takes exactly one AGWPE frame; the port splits the stream first (AGWPEDeframer) """
        agw = AGWPEHandler({})
        raw = agw.encode_tnc(AX25)
        self.assertIsNone(agw.decode_tnc(raw + raw))
        self.assertIsNone(agw.decode_tnc(raw[:-1]))
        self.assertIsNone(agw.decode_tnc(raw[:20]))

    def test_k1_deframer(self):
        """ X3 (K1): stream framing by header length - several frames per read, frames split anywhere """
        agw = AGWPEHandler({})
        raw = agw.encode_tnc(AX25)
        stream = raw + raw + raw
        for cut in (1, 5, 35, 36, 37, len(raw) - 1, len(raw), len(raw) + 7):
            d = AGWPEDeframer()
            frames = []
            for i in range(0, len(stream), cut):
                frames += d.feed(stream[i:i + cut])
            self.assertEqual(frames, [raw] * 3, cut)
            self.assertEqual([bytes(agw.decode_tnc(f)) for f in frames], [AX25] * 3)
        d = AGWPEDeframer()
        bad = bytearray(raw)
        bad[28:32] = (10 ** 6).to_bytes(4, 'little')
        self.assertEqual(d.feed(bytes(bad) + raw), [])          # out of step: dropped
        self.assertEqual(d.dropped, 1)
        self.assertEqual(d.feed(raw), [raw])

    def test_other_kinds_give_no_frame(self):
        agw = AGWPEHandler({})
        for kind in (b'R', b'G', b'k', b'X'):
            raw = bytearray(36)
            raw[4] = kind[0]
            self.assertIsNone(agw.decode_tnc(bytes(raw)), kind)


class TestKissDeframer(unittest.TestCase):
    """ X3 (K1/K2/K6): stream framing for KISS-TCP and KISS serial """

    def _split(self, stream, cut):
        d, frames = KissDeframer(), []
        for i in range(0, len(stream), cut):
            frames += d.feed(stream[i:i + cut])
        return d, frames

    def test_several_frames_any_split(self):
        k = kiss()
        f1, f2 = k.encode_tnc(AX25), k.encode_tnc(AX25 + b'\xc0\xdb', 3)
        stream = f1 + f2 + FEND + f1
        for cut in range(1, len(stream) + 1):
            d, frames = self._split(stream, cut)
            self.assertEqual(frames, [f1, f2, f1], cut)
        self.assertEqual([kiss().decode_tnc_multi_ch(f) for f in frames],
                         [(AX25, 0), (AX25 + b'\xc0\xdb', 3), (AX25, 0)])

    def test_text_before_first_fend(self):
        d = KissDeframer()
        self.assertEqual(d.feed(b'TNC2 banner\r\n' + FEND + b'\x00' + AX25[:5]), [])
        self.assertEqual(d.pop_text(), b'TNC2 banner\r\n')
        self.assertEqual(d.feed(AX25[5:] + FEND), [FEND + b'\x00' + AX25 + FEND])
        self.assertEqual(d.pop_text(), b'')

    def test_empty_frames_dropped(self):
        d = KissDeframer()
        self.assertEqual(d.feed(FEND * 5 + b'\x00' + AX25 + FEND * 3), [FEND + b'\x00' + AX25 + FEND])

    def test_overlong_garbage_dropped(self):
        d = KissDeframer()
        self.assertEqual(d.feed(FEND + b'x' * (KissDeframer.MAX_FRAME + 1)), [])
        self.assertEqual(d.dropped, 1)
        self.assertEqual(d.feed(b'yy' + FEND + b'\x00' + AX25 + FEND), [FEND + b'\x00' + AX25 + FEND])

    def test_review_text_after_first_frame_is_text(self):
        """ Review X3 (nit 1): plain text between FENDs after the first frame is no frame any more -
            "0..." / "P..." read as data on channel 3/5 before """
        k = kiss()
        f1 = k.encode_tnc(AX25)
        d = KissDeframer()
        self.assertEqual(d.feed(f1 + b'0K\r' + FEND + b'PoPT> \x1b@K\r' + FEND + f1), [f1, f1])
        self.assertEqual(d.pop_text(), b'0K\rPoPT> \x1b@K\r')

    def test_review_kiss_commands_stay_frames(self):
        d = KissDeframer()
        for raw in (b'\xc0\x01\x23\xc0', b'\xc0\xff\xc0', b'\xc0\x0e\xc0', b'\xc0\x5c\x01\x02\xc0'):
            self.assertEqual(d.feed(raw), [raw], raw)
        self.assertEqual(d.feed(b'\xc0\x01\x23\x24\xc0'), [])           # parameter with 2 values: text
        crc = crc16_smack(b'\x80' + AX25).to_bytes(2, 'little')
        smack = FEND + b'\x80' + AX25 + crc + FEND
        self.assertEqual(d.feed(smack), [smack])
        self.assertEqual(d.feed(FEND + b'\x00' + AX25[:10] + FEND), [])      # too short for AX.25

    def test_reset(self):
        d = KissDeframer()
        d.feed(FEND + b'\x00half')
        d.reset()
        self.assertEqual(d.feed(b'rest' + FEND + b'\x00' + AX25 + FEND), [FEND + b'\x00' + AX25 + FEND])


if __name__ == '__main__':
    unittest.main()
