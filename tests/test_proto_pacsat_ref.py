"""
PACSAT broadcast (doc/protokolle/PACSAT_BROADCAST.md): self-test of the Testwache oracle tests/pacsat_ref.py
against the vectors of spec 2.7 and the source paper (CNC 1990, appendix A). Runs without any implementation.

A failing test whose name starts with test_spec_ is a finding in the spec itself (PB-SPEC-n), not in the oracle:
it stays red until the spec is corrected. PB-SPEC-1 (abbreviated frame 1) and PB-SPEC-2 (PFH item 0x01 != frame
file_id) were corrected in ac0c9e43e; the vectors below are the corrected 2.7, recomputed by the Testwache with the
oracle and, for the CRC, a second time with binascii.crc_hqx (stdlib, CRC-CCITT/XMODEM with start value 0).
"""
import binascii
import datetime
import struct
import unittest

try:
    import pacsat_ref as ref
except ImportError:
    from tests import pacsat_ref as ref

# spec 2.7, copied byte for byte
PFH_HEX = ('aa55 010004 23010000 020008 5445535420202020 030003 545854 040004 62000000 050004 80602c6b '
           '060004 80602c6b 070001 00 080001 00 090002 e303 0a0002 4e0c 0b0002 5400 260008 746573742e747874 000000')
BODY_HEX = '48616c6c6f205041435341540d0a'
FRAME0_HEX = ('022301000000000000aa550100042301000002000854455354202020200300035458540400046200000005000480602c6b'
              'a07e')
FRAME1_HEX = ('02230100000028000006000480602c6b0700010008000100090002e3030a00024e0c0b00025400260008746573742e747874'
              '00000048616c6c6f205041435341540d0a55c4')
# the abbreviated lines of 2.7: header | first two data bytes ... last two data bytes | crc
FRAME0_SHORT = ('02 23010000 00 0000 00', 'aa55', '2c6b', 40, 0, 39, 'a07e')
FRAME1_SHORT = ('02 23010000 00 2800 00', '0600', '0d0a', 58, 40, 97, '55c4')
HEADER_SUM = 0x0C4E
BODY_SUM = 0x03E3
REQUEST_HEX = '12 23010000 c800 2800 00 3a00'
T_2026_12_24 = 1798070400


def h(text):
    return bytes.fromhex(text.replace(' ', ''))


PFH = h(PFH_HEX)
BODY = h(BODY_HEX)
FILE = PFH + BODY
FRAME0 = h(FRAME0_HEX)
FRAME1 = h(FRAME1_HEX)


class CrcTest(unittest.TestCase):
    def test_check_value(self):
        self.assertEqual(ref.crc16(b'123456789'), 0x31C3)

    def test_paper_routine_equals_oracle(self):
        for data in (b'', b'\x00', b'123456789', FRAME0[:-2], FRAME1[:-2], bytes(range(256))):
            reg = 0
            for byte in data:
                reg = ref.paper_gen_crc(reg, byte)
            self.assertEqual(reg, ref.crc16(data))

    def test_vector_frames_give_register_zero(self):
        for frame, crc in ((FRAME0, 0xA07E), (FRAME1, 0x55C4)):
            self.assertEqual(ref.paper_check(frame), 0)
            self.assertEqual(ref.crc16(frame[:-2]), crc)
            self.assertEqual(frame[-2:], struct.pack('>H', crc), 'CRC high byte first (2.4)')

    def test_vector_crc_second_oracle(self):
        # binascii.crc_hqx is CRC-CCITT with poly 0x1021, no reflection: with start 0 it is CRC-16/XMODEM
        self.assertEqual(binascii.crc_hqx(b'123456789', 0), 0x31C3)
        for frame, crc in ((FRAME0, 0xA07E), (FRAME1, 0x55C4)):
            self.assertEqual(binascii.crc_hqx(frame[:-2], 0), crc)
            self.assertEqual(binascii.crc_hqx(frame, 0), 0, 'register 0 over the whole frame (2.4)')

    def test_le_order_does_not_give_zero(self):
        # 2.4: the paper's check holds only for high byte first
        for frame in (FRAME0, FRAME1):
            swapped = frame[:-2] + frame[-1:] + frame[-2:-1]
            self.assertNotEqual(ref.paper_check(swapped), 0)
            self.assertEqual(ref.crc_verdict(swapped), 'swapped')

    def test_one_flipped_bit_is_bad(self):
        for frame in (FRAME0, FRAME1):
            for pos in range(len(frame)):
                for bit in (0, 3, 7):
                    bad = bytearray(frame)
                    bad[pos] ^= 1 << bit
                    self.assertNotEqual(ref.crc_verdict(bytes(bad)), 'ok', (pos, bit))


class VectorFrameTest(unittest.TestCase):
    def test_file_lengths(self):
        self.assertEqual(len(PFH), 84)
        self.assertEqual(len(BODY), 14)
        self.assertEqual(len(FILE), 98)
        self.assertEqual(BODY, b'Hallo PACSAT\r\n')

    def test_frames_carry_file_slices(self):
        for frame, off, n in ((FRAME0, 0, 40), (FRAME1, 40, 58)):
            ok, counter, f = ref.decode_broadcast(frame)
            self.assertTrue(ok, counter)
            self.assertEqual((f['file_id'], f['file_type'], f['offset'], f['flags']), (0x123, 0, off, 0x02))
            self.assertEqual(len(f['data']), n)
            self.assertEqual(f['data'], FILE[off:off + n])
            self.assertEqual(len(frame) - n, 11, 'overhead 9 + 2 (2.2)')

    def test_oracle_encoder_reproduces_frames(self):
        self.assertEqual(ref.encode_broadcast(0x123, 0, 0, FILE[:40]), FRAME0)
        self.assertEqual(ref.encode_broadcast(0x123, 0, 40, FILE[40:]), FRAME1)

    def test_abbreviated_frame0_matches(self):
        self._check_short(FRAME0, FRAME0_SHORT)

    def test_spec_abbreviated_frame1_matches(self):
        """PB-SPEC-1 (corrected): frame 1 data starts with file byte 40 = 06 00 04 -> '0600…0d0a'."""
        self._check_short(FRAME1, FRAME1_SHORT)

    def _check_short(self, frame, short):
        head, first, last, n, lo, hi, crc = short
        self.assertEqual(frame[:9], h(head))
        self.assertEqual(n, hi - lo + 1)
        self.assertEqual(frame[-2:], h(crc))
        self.assertEqual(frame[-4:-2], h(last))
        self.assertEqual(frame[9:11], h(first),
                         'SPEC-FUND PB-SPEC-1: abbreviated data start %s != frame bytes %s'
                         % (first, frame[9:11].hex()))


class VectorPfhTest(unittest.TestCase):
    def test_parses_to_given_values(self):
        info = ref.parse_pfh(FILE)
        self.assertIsNotNone(info)
        self.assertEqual(info['file_number'], 0x123)
        self.assertEqual(info['name'], b'TEST    ')
        self.assertEqual(info['ext'], b'TXT')
        self.assertEqual(info['file_size'], 98)
        self.assertEqual(info['body_offset'], 84)
        self.assertEqual(info['body_checksum'], BODY_SUM)
        self.assertEqual(info['header_checksum'], HEADER_SUM)
        self.assertTrue(info['header_sum_ok'])
        self.assertEqual((info['seu'], info['file_type']), (0, 0))
        self.assertEqual(info['create_time'], T_2026_12_24)
        self.assertEqual(info['modified_time'], T_2026_12_24)
        self.assertEqual(info['items'][0x26], [b'test.txt'])
        self.assertEqual(ref.check_pacsat_file(FILE), (True, None))

    def test_time_is_2026_12_24_utc(self):
        epoch = datetime.datetime(1970, 1, 1, tzinfo=datetime.timezone.utc)
        self.assertEqual(epoch + datetime.timedelta(seconds=T_2026_12_24),
                         datetime.datetime(2026, 12, 24, tzinfo=datetime.timezone.utc))

    def test_sums(self):
        self.assertEqual(ref.body_checksum(BODY), BODY_SUM)
        self.assertEqual(sum(BODY) & 0xFFFF, BODY_SUM)
        self.assertEqual(ref.header_checksum(PFH), HEADER_SUM)
        # independent: all PFH bytes minus the two stored sum bytes (4e 0c)
        self.assertEqual((sum(PFH) - 0x4E - 0x0C) & 0xFFFF, HEADER_SUM)
        # the sum is NOT over the PFH with the stored sum bytes
        self.assertNotEqual(sum(PFH) & 0xFFFF, HEADER_SUM)

    def test_oracle_builder_reproduces_pfh(self):
        built = ref.build_pfh(BODY, extra=[(0x26, b'test.txt')], file_number=0x123, name=b'TEST', ext=b'TXT',
                              create=T_2026_12_24, modified=T_2026_12_24)
        self.assertEqual(built, PFH)

    def test_spec_pfh_file_number_equals_frame_file_id(self):
        """PB-SPEC-2 (corrected): PFH item 0x01 = 0x123 = the file_id of the frames (PB-12)."""
        info = ref.parse_pfh(FILE)
        ok, _, f = ref.decode_broadcast(FRAME0)
        self.assertTrue(ok)
        self.assertEqual(info['file_number'], f['file_id'],
                         'SPEC-FUND PB-SPEC-2: PFH item 0x01 = %#x, frame file_id = %#x' %
                         (info['file_number'], f['file_id']))


class VectorRequestTest(unittest.TestCase):
    def test_decodes(self):
        req = ref.decode_request(h(REQUEST_HEX))
        self.assertEqual(req['cc'], ref.CC_HOLES)
        self.assertEqual(req['file_id'], 0x123)
        self.assertEqual(req['block_size'], 200)
        self.assertEqual(req['holes'], [(40, 58)])
        self.assertEqual(40 + 58, len(FILE), 'bytes 40..97 = the hole of frame 1')

    def test_encodes(self):
        self.assertEqual(ref.encode_request(0x123, 200, [(40, 58)]), h(REQUEST_HEX))

    def test_flags_bit4_set_cc2(self):
        self.assertEqual(h(REQUEST_HEX)[0], 0x10 | 0x02)


class AssemblyTest(unittest.TestCase):
    """Oracle round trip: build_file -> frames -> decode -> placed bytes == file."""

    def test_round_trip(self):
        body = bytes((i * 7) & 0xFF for i in range(3000))
        file_bytes = ref.build_file(body, extra=[(ref.ITEM_SHA256, b'\x00' * 32)], file_number=0x4711,
                                    name=b'DATA', ext=b'BIN', file_type=0)
        out = bytearray(len(file_bytes))
        for frame in ref.broadcast_frames(file_bytes, 0x4711, 243):
            ok, counter, f = ref.decode_broadcast(frame)
            self.assertTrue(ok, counter)
            out[f['offset']:f['offset'] + len(f['data'])] = f['data']
        self.assertEqual(bytes(out), file_bytes)
        self.assertEqual(ref.check_pacsat_file(bytes(out)), (True, None))
        info = ref.parse_pfh(file_bytes)
        self.assertEqual(info['file_number'], 0x4711)

    def test_sha_item_detects_change_sums_miss(self):
        body = b'AB' * 100
        file_bytes = bytearray(ref.build_file(body, extra=[(ref.ITEM_SHA256, b'\x00' * 32)]))
        # swap two body bytes: sum stays, SHA-256 differs
        file_bytes[-1], file_bytes[-2] = file_bytes[-2], file_bytes[-1]
        self.assertEqual(ref.check_pacsat_file(bytes(file_bytes)), (False, 'sha256'))


if __name__ == '__main__':
    unittest.main()
