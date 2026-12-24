"""
PACSAT file header (doc/protokolle/PACSAT_BROADCAST.md 2.3; section 10 point 4), parser rules [PB-9]..[PB-11]
and the header checksum flag of [PB-13]. Runs against the oracle (today) and the implementation (skipped until
bound in tests/pacsat_spec_adapter.py).
  - the 2.7 header parses to the values given;
  - each mandatory item missing, doubled, out of order or with a wrong length -> invalid;
  - item running past the end (of the received bytes or of pfh_max) -> invalid, no exception (an IndexError or
    struct.error from a read beyond the received bytes fails the test);
  - unknown system and user-defined items skipped after the mandatory block; an unknown item between the mandatory
    items -> invalid (PB-9/PB-11 after PB-SPEC-4);
  - body offset != end of PFH, file size < body offset, file size > 2^24 -> invalid; the configured largest file
    (pb_rx_max_size) is no parse rule (PB-SPEC-3, refusal tested in test_proto_pacsat_rules.py);
  - header checksum wrong -> header_sum_ok False.
"""
import struct
import unittest

try:
    import pacsat_ref as ref
    import pacsat_spec_adapter as adapter
    from log_assert import assert_no_logs
except ImportError:
    from tests import pacsat_ref as ref
    from tests import pacsat_spec_adapter as adapter
    from tests.log_assert import assert_no_logs

T0 = 1798070400
BODY = b'Hallo PACSAT\r\n'
PFH_HEX = ('aa55 010004 23010000 020008 5445535420202020 030003 545854 040004 62000000 050004 80602c6b '
           '060004 80602c6b 070001 00 080001 00 090002 e303 0a0002 4e0c 0b0002 5400 260008 746573742e747874 000000')
VECTOR = bytes.fromhex(PFH_HEX.replace(' ', '')) + BODY          # spec 2.7


def items_ok(extra=()):
    return ref.mandatory_items(file_number=0x123, name=b'TEST', ext=b'TXT', create=T0, modified=T0) + list(extra)


class PfhRules:
    SOURCE = 'ref'

    def setUp(self):
        if self.SOURCE == 'ref':
            self.parse_raw = ref.parse_pfh
        else:
            self.parse_raw = adapter.get('parse_pfh')

    def parse(self, data, **kw):
        with assert_no_logs(self, None, 'WARNING'):
            return self.parse_raw(data, **kw)

    def assertInvalid(self, data, **kw):
        self.assertIsNone(self.parse(data, **kw), bytes(data)[:120].hex())

    def file_from(self, items, body=BODY, **fix):
        return ref.fix_pfh(items, body, **fix) + body

    # ---- 2.7 vector
    def test_vector(self):
        info = self.parse(VECTOR)
        self.assertIsNotNone(info)
        self.assertEqual((info['file_number'], bytes(info['name']), bytes(info['ext'])),
                         (0x123, b'TEST    ', b'TXT'))
        self.assertEqual((info['file_size'], info['body_offset']), (98, 84))
        self.assertEqual((info['body_checksum'], info['header_checksum']), (0x03E3, 0x0C4E))
        self.assertEqual((info['create_time'], info['modified_time']), (T0, T0))
        self.assertEqual((info['seu'], info['file_type']), (0, 0))
        self.assertTrue(info['header_sum_ok'])
        self.assertEqual([bytes(v) for v in info['items'][0x26]], [b'test.txt'])

    def test_vector_pfh_only(self):
        # the PFH bytes alone (body not yet received) are enough
        self.assertIsNotNone(self.parse(VECTOR[:84]))

    def test_built_ok(self):
        self.assertIsNotNone(self.parse(self.file_from(items_ok())))

    # ---- mandatory items [PB-9]
    def test_bad_magic(self):
        for magic in (b'\x55\xAA', b'\xAA\x54', b'\x00\x00'):
            self.assertInvalid(magic + VECTOR[2:])

    def test_each_mandatory_missing(self):
        for item_id, _ in ref.MANDATORY:
            items = [it for it in items_ok() if it[0] != item_id]
            self.assertInvalid(self.file_from(items))

    def test_each_mandatory_doubled(self):
        for idx, (item_id, _) in enumerate(ref.MANDATORY):
            items = items_ok()
            items.insert(idx + 1, items[idx])
            self.assertInvalid(self.file_from(items))
            # doubled at the end, after the optional items
            items = items_ok([(0x22, b'title')])
            items.append(items[idx])
            self.assertInvalid(self.file_from(items))

    def test_mandatory_out_of_order(self):
        for idx in range(len(ref.MANDATORY) - 1):
            items = items_ok()
            items[idx], items[idx + 1] = items[idx + 1], items[idx]
            self.assertInvalid(self.file_from(items))
        items = items_ok()
        self.assertInvalid(self.file_from(items[::-1]))

    def test_each_mandatory_wrong_length(self):
        for idx, (item_id, ln) in enumerate(ref.MANDATORY):
            for new_len in (ln - 1, ln + 1):
                if new_len < 0:
                    continue
                items = items_ok()
                items[idx] = (item_id, (items[idx][1] + b'\x00\x00')[:new_len])
                self.assertInvalid(self.file_from(items))

    def test_body_offset_wrong(self):
        for delta in (-1, 1, -84):
            data = self.file_from(items_ok(), body_offset=84 + delta)
            self.assertInvalid(data)

    def test_file_size_below_body_offset(self):
        pfh_len = len(ref.fix_pfh(items_ok(), BODY))
        self.assertInvalid(self.file_from(items_ok(), file_size=pfh_len - 1))
        # file size == body offset (empty body) is legal
        self.assertIsNotNone(self.parse(ref.fix_pfh(items_ok(), b''), ))

    def test_file_size_limit_is_2_24(self):
        """PB-9 (PB-SPEC-3): file size <= 2^24 is the parse rule; larger than pb_rx_max_size (2 MiB) parses."""
        for size in (2 * 1024 * 1024, 2 * 1024 * 1024 + 1, 16 * 1024 * 1024 - 1, 1 << 24):
            info = self.parse(self.file_from(items_ok(), file_size=size))
            self.assertIsNotNone(info, 'file size %d is valid for the parser' % size)
            self.assertEqual(info['file_size'], size)
            self.assertTrue(info['header_sum_ok'])
        for size in ((1 << 24) + 1, 0xFFFFFFFF):
            self.assertInvalid(self.file_from(items_ok(), file_size=size))

    # ---- end item, lengths, limits [PB-9] [PB-10]
    def test_no_end_item(self):
        pfh = ref.fix_pfh(items_ok(), BODY)
        self.assertInvalid(bytes(pfh[:-3]))
        self.assertInvalid(bytes(pfh[:-1]))

    def test_truncated_anywhere_invalid_never_raises(self):
        pfh = ref.fix_pfh(items_ok([(0x22, b'x' * 40)]), BODY)
        for cut in range(0, len(pfh)):
            self.assertInvalid(bytes(pfh[:cut]))

    def test_item_past_end(self):
        items = items_ok()
        pfh = bytearray(ref.fix_pfh(items, b''))
        # append an optional item whose length claims 200 bytes, only 10 follow
        broken = bytes(pfh[:-3]) + struct.pack('<HB', 0x22, 200) + b't' * 10
        self.assertInvalid(bytes(broken))
        self.assertInvalid(bytes(broken + b'\x00\x00\x00'))

    def test_pfh_max(self):
        big = items_ok([(0x22, b't' * 255), (0x23, b'k' * 255), (0x24, b'd' * 255), (0x21, b'b' * 255)])
        data = self.file_from(big)
        pfh_len = struct.unpack('<H', ref.parse_pfh(data, pfh_max=4096)['items'][0x0B][0])[0]
        self.assertGreater(pfh_len, 1024)
        self.assertInvalid(data)                                   # default pfh_max 1024
        self.assertIsNotNone(self.parse(data, pfh_max=pfh_len))
        self.assertInvalid(data, pfh_max=pfh_len - 1)

    def test_unknown_item_between_mandatory_items(self):
        """PB-9/PB-11 (PB-SPEC-4): the mandatory block comes first, nothing between its items."""
        for pos in range(1, len(ref.MANDATORY) + 1):
            for foreign in ((0x26, b'test.txt'), (0x7F, b'\x01'), (0x8050, b'\x00' * 32), (0x10, b'MD2ABC')):
                items = items_ok()
                items.insert(pos, foreign)
                data = self.file_from(items)
                if pos == len(ref.MANDATORY):
                    self.assertIsNotNone(self.parse(data), 'after the block: skipped (PB-11)')
                else:
                    self.assertInvalid(data)

    def test_unknown_item_before_mandatory_block(self):
        self.assertInvalid(self.file_from([(0x7F, b'\x01')] + items_ok()))
        self.assertInvalid(self.file_from([(0x26, b'x.txt')] + items_ok()))

    # ---- unknown items [PB-11]
    def test_unknown_items_skipped(self):
        extra = [(0x7F, b'\x01\x02'), (0x8001, b'user'), (0x8050, b'\x00' * 32), (0x7FFF, b''), (0xFFFF, b'z' * 255),
                 (0x26, b'test.txt'), (0x0C, b'\x05')]
        info = self.parse(self.file_from(items_ok(extra)))
        self.assertIsNotNone(info)
        self.assertEqual(info['file_number'], 0x123)
        self.assertEqual([bytes(v) for v in info['items'][0x26]], [b'test.txt'])

    def test_unknown_item_doubled_ok(self):
        self.assertIsNotNone(self.parse(self.file_from(items_ok([(0x8001, b'a'), (0x8001, b'b')]))))

    def test_extended_header(self):
        ext = [(0x10, b'MD2ABC'), (0x11, b'MD2ABC'), (0x12, struct.pack('<I', T0)), (0x13, b'\x00'),
               (0x14, b'ALL'), (0x15, b'      '), (0x16, b'\x00' * 4), (0x17, struct.pack('<I', T0 + 86400)),
               (0x18, b'\x00')]
        info = self.parse(self.file_from(items_ok(ext)))
        self.assertIsNotNone(info)
        self.assertEqual(struct.unpack('<I', bytes(info['items'][0x17][0]))[0], T0 + 86400)

    # ---- header checksum [PB-13]
    def test_header_checksum_wrong_flagged(self):
        good = self.file_from(items_ok())
        bad = self.file_from(items_ok(), header_sum=(ref.header_checksum(good[:len(good) - len(BODY)]) + 1) & 0xFFFF)
        info = self.parse(bad)
        self.assertTrue(info is None or info['header_sum_ok'] is False)
        self.assertTrue(self.parse(good)['header_sum_ok'])

    def test_header_checksum_covers_unknown_items(self):
        data = bytearray(self.file_from(items_ok([(0x22, b'title')])))
        pos = bytes(data).index(b'title')
        data[pos] ^= 0x01
        info = self.parse(bytes(data))
        self.assertTrue(info is None or info['header_sum_ok'] is False)


class OraclePfhTest(PfhRules, unittest.TestCase):
    SOURCE = 'ref'


@adapter.skip_unless('parse_pfh')
class ImplPfhTest(PfhRules, unittest.TestCase):
    SOURCE = 'impl'


class OracleCrossTest(unittest.TestCase):
    """The oracle's own encoder and parser agree on random headers (fixed seed)."""

    def test_random_headers(self):
        import random
        rnd = random.Random(53)
        for _ in range(200):
            body = bytes(rnd.getrandbits(8) for _ in range(rnd.randrange(0, 300)))
            extra = [(rnd.choice((0x19, 0x20, 0x22, 0x23, 0x8001, 0x8050)), bytes(rnd.getrandbits(8)
                                                                                 for _ in range(rnd.randrange(0, 40))))
                     for _ in range(rnd.randrange(0, 4))]
            extra = [(i, d if i != 0x8050 else b'\x00' * 32) for i, d in extra]
            file_bytes = ref.build_file(body, extra, file_number=rnd.getrandbits(32), file_type=rnd.randrange(256))
            self.assertEqual(ref.check_pacsat_file(file_bytes), (True, None))


if __name__ == '__main__':
    unittest.main()
