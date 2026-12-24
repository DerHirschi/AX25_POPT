"""
PACSAT receiver piece store (doc/protokolle/PACSAT_BROADCAST.md 3.1, 3.3, 4, 5; section 10 point 5).
Against the implementation (contract make_receiver in tests/pacsat_spec_adapter.py; skipped until bound).
Expected bytes come from the Testwache oracle tests/pacsat_ref.py.
  - frames in random order (seed 53), duplicates and overlaps give the exact file [PB-18] [PB-19];
  - bytes beyond the file size ignored [PB-20]; differing piece after a checked PFH -> conflict, ignored [PB-18];
  - body checksum / SHA-256 wrong -> body collected again, key stays active [PB-19] [PB-15];
  - header checksum wrong -> PFH collected again [PB-13]; 3 invalid PFHs -> key dropped (5);
  - sparse part file [PB-22]; key = (source with SSID, port, file_id); own call and I frames ignored;
  - provisional budget and timeout, hole limit, keep days, later rotation of a complete file, same SHA-256 not
    stored twice, reused file_id with a new PFH, store survives a restart; nothing sent [PB-21];
  - a dropped key is forgotten at once (state None) and a later frame starts a new provisional key (section 4,
    PB-SPEC-5); a complete key is forgotten after pb_part_keep_days;
  - a conflicting piece is ignored as a whole, also where it covers a hole [PB-18];
  - pfh_max raised (a test-only limit, section 11): a longer PFH is used through to completion;
  - 0xBD directory frames (TNN layout of 2.6) counted, never stored [PB-17].
Counter names of the spec: crc_bad, crc_swapped, block_mode, conflict, duplicate. Names marked
"(DEV-FileTransfer)" in a test come from the implementer, not from the spec.
"""
import json
import os
import unittest

try:
    import pacsat_ref as ref
    import pacsat_spec_adapter as adapter
except ImportError:
    from tests import pacsat_ref as ref
    from tests import pacsat_spec_adapter as adapter

SERVER = adapter.SERVER
FID = 0x123
T0 = 1798070400


def make_file(size_body=5000, name=b'test.txt', file_number=FID, seed=1, sha=True, **kw):
    body = bytes(((i * 31) ^ (i >> 3) ^ seed) & 0xFF for i in range(size_body))
    extra = [(0x26, name)] if name else []
    if sha:
        extra.append((ref.ITEM_SHA256, b'\x00' * 32))
    kw.setdefault('create', T0)
    kw.setdefault('modified', T0)
    return ref.build_file(body, extra, file_number=file_number, **kw), body


def pfh_len(file_bytes):
    return ref.parse_pfh(file_bytes)['body_offset']


@adapter.skip_unless('make_receiver')
class StoreTest(adapter.RxBase):

    def test_random_order_duplicates_overlaps_exact(self):
        file_bytes, body = make_file(5000)
        pieces = [(off, 200) for off in range(0, len(file_bytes), 200)]
        pieces += [(off, 170) for off in range(35, len(file_bytes), 150)]          # overlaps
        pieces += pieces[:10]                                                       # duplicates
        self.rng.shuffle(pieces)
        self.feed_pieces(file_bytes, FID, pieces)
        self.assertEqual(self.state(FID), 'complete')
        self.assertEqual(self.quarantine(), {'test.txt': body})
        side = os.path.join(self.in_dir(), 'test.txt.pfh.json')
        self.assertTrue(os.path.isfile(side), 'PFH kept as <name>.pfh.json (3.4)')
        with open(side, encoding='utf-8') as fh:
            json.load(fh)
        self.assertEqual(self.rx.counters().get('conflict', 0), 0)

    def test_tiny_pieces_any_order(self):
        file_bytes, body = make_file(600)
        pieces = [(off, 3 + (off % 5)) for off in range(0, len(file_bytes), 3)]       # 3..7 bytes, overlapping
        self.rng.shuffle(pieces)
        self.feed_pieces(file_bytes, FID, pieces)
        self.assertEqual(self.quarantine(), {'test.txt': body})

    def test_empty_frames_do_nothing(self):
        file_bytes, _ = make_file(400)
        for off in (0, 50, len(file_bytes)):
            self.feed(ref.encode_broadcast(FID, 0, off, b''))
        self.assertNotIn(self.state(FID), ('active', 'complete'))

    def test_bytes_beyond_size_ignored(self):
        file_bytes, body = make_file(1000)
        size = len(file_bytes)
        self.feed_file(file_bytes, FID, 300)
        self.assertEqual(self.quarantine(), {'test.txt': body})
        file2, body2 = make_file(1000, file_number=0x124, seed=9)
        # last piece runs 40 bytes past the end, one piece lies wholly beyond
        self.feed(ref.encode_broadcast(0x124, 0, size + 100, b'Z' * 50))
        self.feed_pieces(file2, 0x124, [(0, 300), (300, 300), (600, 300)])
        self.feed(ref.encode_broadcast(0x124, 0, 900, file2[900:] + b'X' * 40))
        self.assertEqual(self.state(0x124), 'complete')
        files = self.quarantine()
        self.assertEqual(len(files), 2)
        self.assertIn(body2, files.values())

    def test_conflicting_piece_counted_and_ignored(self):
        file_bytes, body = make_file(2000)
        plen = pfh_len(file_bytes)
        self.feed_pieces(file_bytes, FID, [(0, plen), (plen, 500)])
        self.assertEqual(self.state(FID), 'active')
        bad = bytearray(file_bytes[plen + 100:plen + 300])
        bad[5] ^= 0xFF
        self.feed(ref.encode_broadcast(FID, 0, plen + 100, bytes(bad)))
        self.assertGreaterEqual(self.rx.counters().get('conflict', 0), 1)
        self.feed_file(file_bytes, FID, 250)
        self.assertEqual(self.quarantine(), {'test.txt': body})

    def test_conflicting_piece_ignored_also_over_a_hole(self):
        """PB-18: 'a piece whose bytes differ from bytes already stored ... is counted (conflict) and ignored' -
        the whole piece, not only its overlapping part: its bytes over a hole must not be stored."""
        file_bytes, body = make_file(2000)
        plen = pfh_len(file_bytes)
        self.feed_pieces(file_bytes, FID, [(0, plen + 500)])
        self.assertEqual(self.state(FID), 'active')
        # overlaps 100 stored bytes (one differs) and runs 200 bytes into the hole [plen+500, plen+700)
        bad = bytearray(file_bytes[plen + 400:plen + 700])
        bad[5] ^= 0xFF
        bad[100:] = b'X' * 200
        self.feed(ref.encode_broadcast(FID, 0, plen + 400, bytes(bad)))
        self.assertEqual(self.rx.counters().get('conflict'), 1)
        # every other byte of the file, but not the hole the conflicting piece claimed to fill
        self.feed_pieces(file_bytes, FID, [(plen + 700, len(file_bytes) - plen - 700)])
        self.assertEqual(self.state(FID), 'active', 'the hole is still open: the conflicting piece was ignored')
        self.assertEqual(self.rx.counters().get('body_bad', 0), 0, 'body_bad (DEV-FileTransfer)')
        self.feed_pieces(file_bytes, FID, [(plen + 500, 200)])
        self.assertEqual(self.state(FID), 'complete')
        self.assertEqual(self.quarantine(), {'test.txt': body})

    def test_pfh_max_raised_long_pfh_completes(self):
        """pfh_max is settable for tests (section 11); a valid PFH longer than 1024 bytes within the raised limit is
        used for the whole key, completion included (PB-9 with pfh_max, PB-19)."""
        self.rx = self.new_receiver(pfh_max=2048)
        body = make_file(3000)[1]
        extra = [(0x26, b'long.txt'), (0x22, b't' * 255), (0x23, b'k' * 255), (0x24, b'd' * 255),
                 (0x21, b'b' * 255), (ref.ITEM_SHA256, b'\x00' * 32)]
        file_bytes = ref.build_file(body, extra, file_number=FID, create=T0, modified=T0)
        plen = ref.parse_pfh(file_bytes, pfh_max=4096)['body_offset']
        self.assertTrue(1024 < plen <= 2048, plen)
        self.feed_file(file_bytes, FID, 200)
        self.assertEqual(self.state(FID), 'complete')
        self.assertEqual(self.quarantine(), {'long.txt': body})

    def test_body_checksum_wrong_body_collected_again(self):
        file_bytes, body = make_file(3000, sha=False)
        plen = pfh_len(file_bytes)
        broken = bytearray(file_bytes)
        broken[plen + 1234] = (broken[plen + 1234] + 1) & 0xFF                      # sum changes
        self.feed_file(bytes(broken), FID, 200)
        self.assertEqual(self.state(FID), 'active', 'PB-19: key stays active')
        self.assertEqual(self.quarantine(), {})
        self.feed_file(file_bytes, FID, 200)
        self.assertEqual(self.state(FID), 'complete')
        self.assertEqual(self.quarantine(), {'test.txt': body})

    def test_sha256_wrong_body_collected_again(self):
        file_bytes, body = make_file(3000, sha=True)
        plen = pfh_len(file_bytes)
        broken = bytearray(file_bytes)
        i = plen + 1000
        while broken[i] == broken[i + 1]:
            i += 1
        broken[i], broken[i + 1] = broken[i + 1], broken[i]                         # sum stays, SHA-256 not
        self.assertEqual(ref.check_pacsat_file(bytes(broken)), (False, 'sha256'))
        self.feed_file(bytes(broken), FID, 200)
        self.assertEqual(self.state(FID), 'active', 'PB-15/PB-19')
        self.assertEqual(self.quarantine(), {})
        self.feed_file(file_bytes, FID, 200)
        self.assertEqual(self.quarantine(), {'test.txt': body})

    def test_header_checksum_wrong_pfh_collected_again(self):
        body = make_file(1500)[1]
        items = ref.mandatory_items(file_number=FID, create=T0, modified=T0) + [(0x26, b'test.txt')]
        good = ref.fix_pfh(items, body) + body
        bad_pfh = ref.fix_pfh(items, body, header_sum=(ref.header_checksum(good[:len(good) - len(body)]) ^ 0x0101))
        plen = len(bad_pfh)
        self.feed(ref.encode_broadcast(FID, 0, 0, bad_pfh))
        self.feed_pieces(good, FID, [(off, 200) for off in range(plen, len(good), 200)])
        self.assertNotIn(self.state(FID), ('complete',))
        self.assertEqual(self.quarantine(), {})
        self.feed(ref.encode_broadcast(FID, 0, 0, good[:plen]))
        self.assertEqual(self.state(FID), 'complete', 'PB-13: body pieces kept, PFH collected again')
        self.assertEqual(self.quarantine(), {'test.txt': body})

    def test_three_invalid_pfhs_drop_key(self):
        body = make_file(800)[1]
        items = ref.mandatory_items(file_number=FID) + [(0x26, b'test.txt')]
        good = ref.fix_pfh(items, body) + body
        plen = len(good) - len(body)
        for n in range(2):
            bad = ref.fix_pfh(items, body, header_sum=(ref.header_checksum(good[:plen]) + 1 + n) & 0xFFFF)
            self.feed(ref.encode_broadcast(FID, 0, 0, bad))
        self.assertEqual(self.state(FID), 'provisional', 'two invalid PFHs: still collecting')
        bad = ref.fix_pfh(items, body, header_sum=(ref.header_checksum(good[:plen]) + 3) & 0xFFFF)
        self.feed(ref.encode_broadcast(FID, 0, 0, bad))
        self.assertIsNone(self.state(FID), 'section 4: dropped = forgotten at once (PB-SPEC-5)')
        self.assertEqual(self.rx.counters().get('pfh_bad'), 3, 'pfh_bad (DEV-FileTransfer)')
        # PB-SPEC-5: a later frame of the key starts a new provisional key, the file can still come
        self.feed_file(good, FID, 200)
        self.assertEqual(self.state(FID), 'complete')
        self.assertEqual(self.quarantine(), {'test.txt': body})

    def test_pfh_file_number_differs_kept_under_frame_id(self):
        file_bytes, body = make_file(900, file_number=0x999)
        self.feed_file(file_bytes, FID, 200)
        self.assertEqual(self.state(FID), 'complete', 'PB-12: kept under the file_id of the frames')
        self.assertEqual(self.quarantine(), {'test.txt': body})

    def test_sparse_part_file(self):
        probe = os.path.join(self.root, 'probe')
        with open(probe, 'wb') as fh:
            fh.truncate(4 * 1024 * 1024)
        sparse_fs = os.stat(probe).st_blocks * 512 < 1024 * 1024
        os.unlink(probe)
        if not sparse_fs or not hasattr(os.stat(self.root), 'st_blocks'):
            self.skipTest('file system without sparse files')
        file_bytes, _ = make_file(1500 * 1024, sha=False)
        plen = pfh_len(file_bytes)
        self.feed_pieces(file_bytes, FID, [(0, plen), (len(file_bytes) - 200, 200)])
        self.assertEqual(self.state(FID), 'active')
        part = os.path.join(self.data_dir, 'ft_pacsat', 'part')
        parts = [os.path.join(b, n) for b, _, fs in os.walk(part) for n in fs if not n.endswith('.json')]
        self.assertTrue(parts, 'a part file below data/ft_pacsat/part/ (3.3)')
        for path in parts:
            self.assertLess(os.stat(path).st_blocks * 512, 256 * 1024, 'PB-22: %s not sparse' % path)

    def test_key_includes_source_with_ssid(self):
        f1, b1 = make_file(700, name=b'one.txt', seed=1)
        f2, b2 = make_file(700, name=b'two.txt', seed=2)
        self.feed_file(f1, FID, 200, src='MD2ABC')
        self.feed_file(f2, FID, 200, src='MD3ABC')
        self.assertEqual(self.quarantine('MD2ABC'), {'one.txt': b1})
        self.assertEqual(self.quarantine('MD3ABC'), {'two.txt': b2})
        # other SSID = other key (half of a file from -1, other half from -2: not complete)
        f3, _ = make_file(700, name=b'three.txt', file_number=0x200, seed=3)
        half = len(f3) // 2
        self.feed_pieces(f3, 0x200, [(0, half)], src='MD4ABC-1')
        self.feed_pieces(f3, 0x200, [(half, len(f3) - half)], src='MD4ABC-2')
        self.assertNotEqual(self.rx.state('MD4ABC-1', '0', 0x200), 'complete')
        self.assertNotEqual(self.rx.state('MD4ABC-2', '0', 0x200), 'complete')

    def test_key_includes_port(self):
        self.rx = self.new_receiver(pb_rx_ports=['0', '1'])
        file_bytes, body = make_file(700)
        half = len(file_bytes) // 2
        self.feed_pieces(file_bytes, FID, [(0, half)], port='0')
        self.feed_pieces(file_bytes, FID, [(half, len(file_bytes) - half)], port='1')
        self.assertNotEqual(self.state(FID, port='0'), 'complete')
        self.assertNotEqual(self.state(FID, port='1'), 'complete')
        self.feed_pieces(file_bytes, FID, [(half, len(file_bytes) - half)], port='0')
        self.assertEqual(self.state(FID, port='0'), 'complete')
        self.assertEqual(self.quarantine(), {'test.txt': body})

    def test_own_call_ignored(self):
        file_bytes, _ = make_file(500)
        self.feed_file(file_bytes, FID, 200, src=adapter.MYCALL)
        self.assertIsNone(self.rx.state(adapter.MYCALL, '0', FID))
        self.assertEqual(self.quarantine(adapter.MYCALL), {})

    def test_i_frames_ignored(self):
        file_bytes, _ = make_file(500)
        for off, data in ref.split_file(file_bytes, 200):
            self.feed(ref.encode_broadcast(FID, 0, off, data), ui=False)
        self.assertIsNone(self.state(FID))
        self.assertEqual(self.quarantine(), {})

    def test_directory_frames_not_stored(self):
        file_bytes, _ = make_file(300)
        for off, data in ref.split_file(file_bytes, 200):
            self.feed(ref.encode_broadcast(FID, 0, off, data), pid=0xBD)
        self.assertIsNone(self.state(FID))
        self.assertEqual(self.quarantine(), {})

    def test_tnn_directory_frames_counted_not_stored(self):
        """PB-17 with the layout of 2.6: flags 0x20 (+0x40 newest) | file_id | offset 0 | t_old | t_new | PFH
        without the end item | CRC. Counted (counter 'dir', DEV-FileTransfer), never stored or answered."""
        import struct
        file_bytes, _ = make_file(400)
        plen = pfh_len(file_bytes)
        entry = file_bytes[:plen - 3]
        frames = []
        for flags in (0x20, 0x60):
            head = struct.pack('<BIIII', flags, FID, 0, T0, T0) + entry
            frames.append(head + ref.crc16(head).to_bytes(2, 'big'))
        for frame in frames * 3:
            self.feed(frame, pid=0xBD)
        self.assertEqual(self.rx.counters().get('dir'), 6)
        self.assertIsNone(self.state(FID))
        self.assertEqual(self.quarantine(), {})
        self.assertEqual([r for r in self.all_files() if os.sep + 'part' + os.sep in r and not r.endswith('.json')],
                         [], 'no part file from directory frames')

    def test_counters_crc_swapped_and_block_mode(self):
        frame = ref.encode_broadcast(FID, 0, 0, b'abcdef')
        self.feed(frame[:-2] + frame[-1:] + frame[-2:-1])
        self.feed(ref.encode_broadcast(FID, 0, 0, b'abcdef', flags=0x00))
        bad = bytearray(frame)
        bad[3] ^= 1
        self.feed(bytes(bad))
        counters = self.rx.counters()
        self.assertEqual(counters.get('crc_swapped'), 1)
        self.assertEqual(counters.get('block_mode'), 1)
        self.assertEqual(counters.get('crc_bad'), 1)
        self.assertIsNone(self.state(FID))

    def test_provisional_timeout(self):
        file_bytes, _ = make_file(3000)
        plen = pfh_len(file_bytes)
        self.feed_pieces(file_bytes, FID, [(plen + 200, 200)])
        self.assertEqual(self.state(FID), 'provisional')
        self.run_for(59 * 60, step=30)
        self.assertEqual(self.state(FID), 'provisional')
        self.run_for(2 * 60, step=30)
        self.assertIsNone(self.state(FID), 'rx_unknown_keep_min 60; dropped = forgotten')

    def test_provisional_budget_drops_oldest(self):
        self.rx = self.new_receiver(rx_unknown_budget=4096)
        fa, _ = make_file(5000, file_number=0xA)
        fb, _ = make_file(5000, file_number=0xB)
        self.feed_pieces(fa, 0xA, [(1000, 1000), (2000, 1000), (3000, 1000)])
        self.clock.advance(1)
        self.feed_pieces(fb, 0xB, [(1000, 1000), (2000, 1000)])
        self.assertIsNone(self.state(0xA), 'oldest provisional key dropped (forgotten)')
        self.assertEqual(self.state(0xB), 'provisional')

    def test_too_many_holes_drop_key(self):
        self.rx = self.new_receiver(pb_max_intervals=8)
        file_bytes, _ = make_file(4000)
        plen = pfh_len(file_bytes)
        self.feed_pieces(file_bytes, FID, [(0, plen)])
        self.assertEqual(self.state(FID), 'active')
        # PFH interval + 8 single bytes = 9 intervals > 8
        self.feed_pieces(file_bytes, FID, [(plen + 10 + 20 * i, 1) for i in range(8)])
        self.assertIsNone(self.state(FID), 'pb_max_intervals; dropped = forgotten (PB-SPEC-5)')
        self.assertEqual(self.rx.counters().get('too_many_holes'), 1, 'too_many_holes (DEV-FileTransfer)')
        # PB-SPEC-5: forgotten, a later frame starts a new provisional key
        self.feed_pieces(file_bytes, FID, [(plen + 200, 100)])
        self.assertEqual(self.state(FID), 'provisional')
        self.feed_pieces(file_bytes, FID, [(0, plen)])
        self.assertEqual(self.state(FID), 'active')

    def test_active_key_keep_days(self):
        file_bytes, _ = make_file(3000)
        self.feed_pieces(file_bytes, FID, [(0, 1000)])
        self.assertEqual(self.state(FID), 'active')
        self.run_for(2.9 * 86400, step=600)
        self.assertEqual(self.state(FID), 'active')
        self.run_for(0.2 * 86400, step=600)
        self.assertIsNone(self.state(FID), 'pb_part_keep_days 3; dropped = forgotten')

    def test_complete_key_forgotten_after_keep_days(self):
        """Section 4: complete -> forgotten after pb_part_keep_days; until then a later rotation is ignored."""
        file_bytes, body = make_file(800)
        self.feed_file(file_bytes, FID, 200)
        self.assertEqual(self.state(FID), 'complete')
        self.run_for(2.9 * 86400, step=600)
        self.feed_file(file_bytes, FID, 200)
        self.assertEqual(self.state(FID), 'complete', 'rotation inside the keep time ignored')
        self.run_for(0.2 * 86400 + 3600, step=600)
        self.assertIsNone(self.state(FID), 'complete key forgotten after pb_part_keep_days')
        # a later rotation collects it again; the same body is not stored twice (3.4, counter duplicate)
        self.feed_file(file_bytes, FID, 200)
        self.assertEqual(self.state(FID), 'complete')
        self.assertEqual(self.quarantine(), {'test.txt': body})
        self.assertEqual(self.rx.counters().get('duplicate'), 1)

    def test_later_rotation_of_complete_file_ignored(self):
        file_bytes, body = make_file(800)
        self.feed_file(file_bytes, FID, 200)
        self.feed_file(file_bytes, FID, 200, order='shuffle')
        self.feed_file(file_bytes, FID, 300)
        self.assertEqual(self.state(FID), 'complete')
        self.assertEqual(self.quarantine(), {'test.txt': body})

    def test_same_content_not_stored_twice(self):
        f1, body = make_file(800, file_number=0x301)
        f2, _ = make_file(800, file_number=0x302)
        self.feed_file(f1, 0x301, 200)
        self.feed_file(f2, 0x302, 200)
        self.assertEqual(list(self.quarantine().values()), [body], '3.1.8 same SHA-256 once')
        self.assertEqual(self.rx.counters().get('duplicate'), 1, '3.4 counter duplicate')
        self.assertEqual(self.state(0x302), 'complete')

    def test_same_content_other_source_not_stored_twice(self):
        """3.4: the SHA-256 index covers the whole quarantine, any source."""
        f1, body = make_file(800, file_number=0x301)
        self.feed_file(f1, 0x301, 200, src='MD2ABC')
        self.feed_file(f1, 0x301, 200, src='MD3ABC')
        self.assertEqual(self.quarantine('MD2ABC'), {'test.txt': body})
        self.assertEqual(self.quarantine('MD3ABC'), {})
        self.assertEqual(self.rx.counters().get('duplicate'), 1)

    def test_reused_file_id_new_pfh(self):
        old, _ = make_file(3000, seed=1, create=T0)
        new, body_new = make_file(2000, seed=7, create=T0 + 3600)
        self.feed_pieces(old, FID, [(0, 1500)])
        self.assertEqual(self.state(FID), 'active')
        self.feed_file(new, FID, 200)
        self.assertEqual(self.state(FID), 'complete')
        self.assertEqual(self.quarantine(), {'test.txt': body_new})

    def test_store_survives_restart(self):
        file_bytes, body = make_file(3000)
        half = len(file_bytes) // 2
        self.feed_pieces(file_bytes, FID, [(off, 200) for off in range(0, half, 200)])
        self.assertEqual(self.state(FID), 'active')
        self.rx = self.new_receiver()
        self.assertEqual(self.state(FID), 'active')
        self.feed_pieces(file_bytes, FID, [(off, 200) for off in range(0, len(file_bytes), 200) if off >= half - 200])
        self.assertEqual(self.state(FID), 'complete')
        self.assertEqual(self.quarantine(), {'test.txt': body})

    def test_nothing_written_outside_data(self):
        file_bytes, _ = make_file(500)
        self.feed_file(file_bytes, FID, 200)
        for rel in self.all_files():
            self.assertTrue(rel.startswith(os.path.join('data', 'ft_pacsat') + os.sep), rel)


if __name__ == '__main__':
    unittest.main()
