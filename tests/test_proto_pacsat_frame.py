"""
PACSAT broadcast frames (doc/protokolle/PACSAT_BROADCAST.md 2.1, 2.2, 2.4, 2.5, 2.6; section 10 points 1-3).

Every rule test runs twice: against the Testwache oracle tests/pacsat_ref.py (proves the test, runs today) and
against the implementation bound in tests/pacsat_spec_adapter.py (skipped until stage 1 is bound).
  1. CRC: check value 0x31C3; 2.7 frames register 0; one flipped bit -> drop crc_bad; swapped CRC -> drop
     crc_swapped [PB-14].
  2. Header: VV != 0, bit 4, block mode (counter block_mode), bit-granular length, offset overflow -> drop;
     bits 5-7 -> kept [PB-3]..[PB-8]; no log line per dropped frame (PB-3).
  3. Envelope: PID 0xBB to QST-1 broadcast, other destination request, not UI -> not evaluated; 0xBD directory
     [PB-1] [PB-2] [PB-17].
  Request frames [PB-16] (CC 0/1: bytes after block_size ignored; bits 5-7 ignored). Encoder (stage 3)
  reproduces 2.7 byte for byte. Frames are the corrected 2.7 vectors (ac0c9e43e), recomputed in
  test_proto_pacsat_ref.py.
"""
import unittest

try:
    import pacsat_ref as ref
    import pacsat_spec_adapter as adapter
    from log_assert import assert_no_logs
except ImportError:
    from tests import pacsat_ref as ref
    from tests import pacsat_spec_adapter as adapter
    from tests.log_assert import assert_no_logs

FRAME0 = bytes.fromhex('022301000000000000aa550100042301000002000854455354202020200300035458540400046200000005000480'
                       '602c6ba07e')
FRAME1 = bytes.fromhex('02230100000028000006000480602c6b0700010008000100090002e3030a00024e0c0b00025400260008746573742e'
                       '74787400000048616c6c6f205041435341540d0a55c4')
REQUEST = bytes.fromhex('1223010000c8002800003a00')        # 2.7: 12 23010000 c800 2800 00 3a00


class _Codec:
    """Contract functions from the oracle or the adapter."""

    def __init__(self, source):
        self.source = source

    def __getattr__(self, name):
        if self.source == 'ref':
            return getattr(ref, name)
        func = adapter.get(name)
        if func is None:
            raise unittest.SkipTest('not bound: ' + name)
        return func


class FrameRules:
    SOURCE = 'ref'

    def setUp(self):
        self.c = _Codec(self.SOURCE)

    def assertDrop(self, info, counter=None):
        with assert_no_logs(self, None, 'INFO'):
            ok, cnt, _ = self.c.decode_broadcast(info)
        self.assertFalse(ok, info.hex())
        if counter is not None:
            self.assertEqual(cnt, counter)

    def assertKeep(self, info):
        ok, cnt, fields = self.c.decode_broadcast(info)
        self.assertTrue(ok, '%s dropped (%s)' % (info.hex(), cnt))
        return fields

    # ---- 1. CRC [PB-14]
    def test_crc_check_value(self):
        self.assertEqual(self.c.crc16(b'123456789'), 0x31C3)

    def test_vector_frames_kept(self):
        f0 = self.assertKeep(FRAME0)
        f1 = self.assertKeep(FRAME1)
        self.assertEqual((f0['file_id'], f0['file_type'], f0['offset'], len(f0['data'])), (0x123, 0, 0, 40))
        self.assertEqual((f1['file_id'], f1['offset'], len(f1['data'])), (0x123, 40, 58))
        self.assertEqual(bytes(f1['data'])[-14:], b'Hallo PACSAT\r\n')

    def test_flipped_bit_dropped_crc_bad(self):
        for pos in (0, 1, 5, 7, 9, 30, len(FRAME1) - 3, len(FRAME1) - 2, len(FRAME1) - 1):
            bad = bytearray(FRAME1)
            bad[pos] ^= 0x04
            self.assertDrop(bytes(bad), 'crc_bad')

    def test_swapped_crc_dropped_and_counted(self):
        for frame in (FRAME0, FRAME1):
            self.assertNotEqual(frame[-1], frame[-2])
            self.assertDrop(frame[:-2] + frame[-1:] + frame[-2:-1], 'crc_swapped')

    def test_crc_over_header_too(self):
        # CRC computed over the data only (without the 9 header bytes) must not pass
        body = FRAME0[:-2]
        wrong = body + ref.crc16(body[9:]).to_bytes(2, 'big')
        self.assertDrop(wrong)

    # ---- 2. header [PB-3]..[PB-8]
    def test_version_not_zero_dropped(self):
        for vv in (0x04, 0x08, 0x0C):
            self.assertDrop(ref.encode_broadcast(0x123, 0, 0, b'x' * 20, flags=0x02 | vv))

    def test_bit4_dropped(self):
        self.assertDrop(ref.encode_broadcast(0x123, 0, 0, b'x' * 20, flags=0x02 | 0x10))

    def test_bits_5_to_7_kept(self):
        for high in (0x20, 0x40, 0x80, 0xE0):
            fields = self.assertKeep(ref.encode_broadcast(0x123, 0, 100, b'y' * 20, flags=0x02 | high))
            self.assertEqual((fields['offset'], bytes(fields['data'])), (100, b'y' * 20))

    def test_block_mode_dropped_and_counted(self):
        self.assertDrop(ref.encode_broadcast(0x123, 0, 3, b'z' * 20, flags=0x00), 'block_mode')

    def test_length_field_whole_bytes_kept(self):
        fields = self.assertKeep(ref.encode_broadcast(0x123, 0, 8, b'q' * 20, length=160))
        self.assertEqual((fields['offset'], bytes(fields['data'])), (8, b'q' * 20))

    def test_length_field_bit_granular_dropped(self):
        for length in (159, 161, 153, 4):
            self.assertDrop(ref.encode_broadcast(0x123, 0, 8, b'q' * 20, length=length))

    def test_length_field_not_matching_n_dropped(self):
        for length in (152, 168, 0):
            self.assertDrop(ref.encode_broadcast(0x123, 0, 8, b'q' * 20, length=length))

    def test_offset_24_bit(self):
        fields = self.assertKeep(ref.encode_broadcast(0x123, 0, 0x123456, b'a' * 10))
        self.assertEqual(fields['offset'], 0x123456)

    def test_offset_at_limit_kept_over_dropped(self):
        self.assertKeep(ref.encode_broadcast(0x123, 0, (1 << 24) - 10, b'a' * 10))
        self.assertDrop(ref.encode_broadcast(0x123, 0, (1 << 24) - 9, b'a' * 10))
        self.assertDrop(ref.encode_broadcast(0x123, 0, 0xFFFFFF, b'a' * 2))

    def test_empty_data_legal(self):
        fields = self.assertKeep(ref.encode_broadcast(0x123, 0, 98, b''))
        self.assertEqual(bytes(fields['data']), b'')

    def test_too_short_dropped(self):
        for n in range(0, 11):
            self.assertDrop(FRAME0[:n])

    def test_file_id_32_bit_le(self):
        fields = self.assertKeep(ref.encode_broadcast(0xA1B2C3D4, 0x0A, 0, b'k'))
        self.assertEqual((fields['file_id'], fields['file_type']), (0xA1B2C3D4, 0x0A))

    def test_many_bad_frames_no_logs(self):
        frames = [ref.encode_broadcast(i, 0, 0, b'x', flags=0x0E) for i in range(200)]
        frames += [ref.encode_broadcast(i, 0, 0, b'x', flags=0x00) for i in range(200)]
        with assert_no_logs(self, None, 'INFO'):
            for frame in frames:
                self.assertFalse(self.c.decode_broadcast(frame)[0])

    # ---- 3. envelope [PB-1] [PB-2] [PB-17]
    def test_envelope(self):
        self.assertEqual(self.c.classify('QST-1', 0xBB, True), 'broadcast')
        self.assertEqual(self.c.classify('qst-1', 0xBB, True), 'broadcast')
        self.assertEqual(self.c.classify('MD1ABC', 0xBB, True), 'request')
        self.assertEqual(self.c.classify('QST', 0xBB, True), 'request')
        self.assertEqual(self.c.classify('QST-2', 0xBB, True), 'request')
        self.assertIsNone(self.c.classify('QST-1', 0xBB, False))
        self.assertIsNone(self.c.classify('MD1ABC', 0xBB, False))
        self.assertIsNone(self.c.classify('QST-1', 0xBD, False))
        self.assertIsNone(self.c.classify('QST-1', 0xF0, True))
        self.assertEqual(self.c.classify('QST-1', 0xBD, True), 'dir')

    # ---- request frames [PB-16]
    def test_request_vector(self):
        req = self.c.decode_request(REQUEST)
        self.assertEqual((req['cc'], req['file_id'], req['block_size']), (2, 0x123, 200))
        self.assertEqual([tuple(p) for p in req['holes']], [(40, 58)])

    def test_request_encoder(self):
        self.assertEqual(self.c.encode_request(0x123, 200, [(40, 58)]), REQUEST)

    def test_request_start_stop_valid(self):
        for cc in (0, 1):
            req = self.c.decode_request(ref.encode_request(0x123, 200, cc=cc))
            self.assertIsNotNone(req)
            self.assertEqual(req['cc'], cc)

    def test_request_start_stop_extra_bytes_ignored(self):
        # PB-16 (PB-SPEC-5): CC = 0/1, bytes after block_size are ignored, the frame stays valid
        for cc in (0, 1):
            for tail in (b'\x00', b'\x01\x02\x03\x04\x05', REQUEST[7:]):
                req = self.c.decode_request(ref.encode_request(0x123, 200, cc=cc) + tail)
                self.assertIsNotNone(req, (cc, tail.hex()))
                self.assertEqual((req['cc'], req['file_id'], req['block_size']), (cc, 0x123, 200))

    def test_request_bits_5_to_7_ignored(self):
        # PB-16: bits 5-7 are ignored as in PB-4
        for high in (0x20, 0x40, 0x80, 0xE0):
            req = self.c.decode_request(bytes([REQUEST[0] | high]) + REQUEST[1:])
            self.assertIsNotNone(req, hex(high))
            self.assertEqual((req['cc'], req['file_id']), (2, 0x123))
            self.assertEqual([tuple(p) for p in req['holes']], [(40, 58)])
            for cc in (0, 1):
                self.assertIsNotNone(self.c.decode_request(ref.encode_request(0x123, 200, cc=cc, flags_extra=high)))

    def test_request_invalid(self):
        bad = [
            REQUEST[:6],                                            # < 7
            ref.encode_request(0x123, 200, cc=3),                   # CC 3
            bytes([REQUEST[0] & ~0x10]) + REQUEST[1:],              # bit 4 = 0
            bytes([REQUEST[0] | 0x04]) + REQUEST[1:],               # VV != 0
            ref.encode_request(0x123, 200, []),                     # CC 2 without pair
            REQUEST + b'\x00',                                      # 7 + 5k + 1
            REQUEST[:-1],                                           # 7 + 5k - 1
            ref.encode_request(0x123, 200, [(40, 0)]),              # length 0
            ref.encode_request(0x123, 200, [((1 << 24) - 5, 6)]),   # over 2^24
            ref.encode_request(0x123, 200, [(0, 10), (40, 0)]),     # second pair bad
        ]
        for info in bad:
            self.assertIsNone(self.c.decode_request(info), info.hex())

    def test_request_pairs_at_limit(self):
        req = self.c.decode_request(ref.encode_request(0x123, 200, [((1 << 24) - 5, 5), (0, 1)]))
        self.assertEqual([tuple(p) for p in req['holes']], [((1 << 24) - 5, 5), (0, 1)])


class OracleFrameTest(FrameRules, unittest.TestCase):
    SOURCE = 'ref'


@adapter.skip_unless('crc16', 'decode_broadcast', 'classify', 'decode_request', 'encode_request')
class ImplFrameTest(FrameRules, unittest.TestCase):
    SOURCE = 'impl'


@adapter.skip_unless('encode_broadcast')
class ImplEncoderTest(unittest.TestCase):
    """Stage 3 sender: byte mode, no L, no E (3.6.6), CRC high byte first; 2.7 byte for byte."""

    def test_vector_frames(self):
        enc = adapter.get('encode_broadcast')
        file_bytes = FRAME0[9:-2] + FRAME1[9:-2]
        self.assertEqual(bytes(enc(0x123, 0, 0, file_bytes[:40])), FRAME0)
        self.assertEqual(bytes(enc(0x123, 0, 40, file_bytes[40:])), FRAME1)

    def test_flags_byte_mode_only(self):
        enc = adapter.get('encode_broadcast')
        for off in (0, 1000, 0xFFFF00):
            frame = bytes(enc(7, 0, off, b'abc'))
            self.assertEqual(frame[0], 0x02)
            self.assertEqual(ref.decode_broadcast(frame)[2]['offset'], off)


if __name__ == '__main__':
    unittest.main()
