"""
TW-243 (DEV-Testwache, blind): PACSAT files larger than 64 KiB.

The byte offset of a broadcast frame and of a hole pair is 24 bits: offset_lo (16 bits, LE) plus offset_hi (bits
16..23) (doc/protokolle/PACSAT_BROADCAST.md 2.2, 2.5; PB-7 allows up to 2^24). A file of more than 65536 bytes must
therefore arrive whole: the server puts offset_hi into its frames, the receiver places the pieces by the full 24-bit
offset, hole requests name holes above 64 KiB with offset_hi, and the server serves them there.

Frames are checked with the Testwache oracle tests/pacsat_ref.py (written from the spec, not from the code).
"""
import unittest

try:
    import pacsat_ref as ref
    import pacsat_spec_adapter as adapter
    import tw243_pacsat_chan as chan
except ImportError:
    from tests import pacsat_ref as ref
    from tests import pacsat_spec_adapter as adapter
    from tests import tw243_pacsat_chan as chan

SERVER, LISTENER = 'MD2ABC', 'MD1XYZ'
SIZE = 80000                # body: the file (PFH + body) crosses 65536 by far
FID = 0x4711


@adapter.skip_unless('make_receiver')
class TestReceiverOver64k(adapter.RxBase):
    def big_file(self):
        return ref.build_file(chan.random_body(SIZE, 1), [(0x26, b'big.bin')], file_number=FID)

    def test_pieces_placed_by_24_bit_offset(self):
        data = self.big_file()
        self.assertGreater(len(data), 65536)
        self.feed_file(data, FID, piece=244, order='shuffle')
        self.assertEqual(self.state(FID), 'complete')
        self.assertEqual(list(self.quarantine().values()), [data[ref.parse_pfh(data)['body_offset']:]])

    def test_piece_across_the_64k_border(self):
        """pieces cut so that one starts below 65536 and ends above it"""
        data = self.big_file()
        pieces = [(0, 65500), (65500, 100), (65600, len(data) - 65600)]
        cut = []
        for off, ln in pieces:
            for sub in range(off, off + ln, 240):
                cut.append((sub, min(240, off + ln - sub)))
        self.feed_pieces(data, FID, list(reversed(cut)))
        self.assertEqual(self.state(FID), 'complete')

    def test_same_low_16_bits_are_different_places(self):
        """a piece at 65536 + x must not land at x (offset_hi ignored)"""
        data = self.big_file()
        pieces = [(off, 200) for off in range(0, len(data), 200)]
        low = [p for p in pieces if p[0] < 65536]
        high = [p for p in pieces if p[0] >= 65536]
        self.feed_pieces(data, FID, high)
        self.assertNotEqual(self.state(FID), 'complete')
        self.feed_pieces(data, FID, low)
        self.assertEqual(self.state(FID), 'complete')
        self.assertEqual(self.rx.counters().get('conflict', 0), 0)


@adapter.skip_unless('make_receiver', 'requests')
class TestRequestOver64k(adapter.RxBase):
    SENDS_ALLOWED = True
    CFG = {'pb_req_enabled': True, 'pb_req_ports': ['0']}

    def test_hole_above_64k_requested_with_offset_hi(self):
        data = ref.build_file(chan.random_body(SIZE, 2), [(0x26, b'big.bin')], file_number=FID)
        hole = (70000, 70400)
        pieces = [(off, 200) for off in range(0, len(data), 200) if not (hole[0] <= off < hole[1])]
        pieces = [(off, min(ln, len(data) - off)) for off, ln in pieces]
        self.feed_pieces(data, FID, pieces)
        self.assertEqual(self.state(FID), 'active')
        self.run_for(400)
        reqs = [ref.decode_request(info) for _d, _p, info, _port, _digis in self.sent.frames]
        self.assertTrue(reqs, 'no request for the hole')
        holes = [h for r in reqs for h in r['holes']]
        self.assertTrue(any(off <= hole[0] and hole[1] <= off + ln for off, ln in holes),
                        f'hole {hole} not asked for: {holes}')
        self.assertTrue(all(off + ln <= len(data) for off, ln in holes))


@adapter.skip_unless('make_server', 'make_receiver')
class TestEndToEndOver64k(unittest.TestCase):
    def setUp(self):
        self.ch = chan.Channel(self)
        self.body = chan.random_body(SIZE, 3)
        self.srv = self.ch.add_server(SERVER, {'md1big.bin': self.body}, cfg=dict(pb_tx_airtime_pct=50))

    def done(self):
        return chan.sha(self.body) in self.ch.bodies(LISTENER, SERVER)

    def test_lossless(self):
        self.ch.add_receiver(LISTENER)
        hit = self.ch.run(4 * 3600, until=self.done)
        self.assertIsNotNone(hit, 'file over 64 KiB not complete after 4 h')
        offsets = [f['offset'] for f in self.ch.broadcasts(SERVER)]
        self.assertTrue(any(off >= 65536 for off in offsets), 'no frame with offset_hi > 0')
        self.assertLessEqual(max(offsets), SIZE + 1024)

    def test_server_frames_cover_the_file(self):
        self.ch.run(3 * 3600)
        buf = {}
        for f in self.ch.broadcasts(SERVER):
            for i, byte in enumerate(f['data']):
                buf.setdefault(f['offset'] + i, byte)
        size = len(buf)
        self.assertEqual(sorted(buf), list(range(size)), 'holes in one full rotation')
        file_bytes = bytes(buf[i] for i in range(size))
        self.assertEqual(ref.check_pacsat_file(file_bytes), (True, None))
        self.assertEqual(file_bytes[ref.parse_pfh(file_bytes)['body_offset']:], self.body)

    def test_losses_above_64k_requested_and_served(self):
        self.ch.add_receiver(LISTENER, cfg=dict(pb_req_enabled=True, pb_req_ports=['0']))
        seen = set()

        def loss(src, dest, frame):
            _d, pid, info = frame
            if src != SERVER or pid != 0xBB:
                return False
            ok, _c, fields = ref.decode_broadcast(info)
            off = fields['offset'] if ok else 0
            if 66000 <= off < 72000 and off not in seen:
                seen.add(off)               # the first copy of these pieces is lost
                return True
            return False
        self.ch.loss = loss
        hit = self.ch.run(6 * 3600, until=self.done)
        self.assertTrue(seen, 'nothing above 64 KiB was lost - test did not bite')
        self.assertIsNotNone(hit, 'file not complete after 6 h')
        holes = [h for _d, r, _digis in self.ch.requests(LISTENER) if r for h in r['holes']]
        self.assertTrue(any(off >= 65536 for off, _ln in holes), f'no hole above 64 KiB requested: {holes}')

    def test_server_serves_a_hole_above_64k(self):
        self.ch.run(120)
        fid = self.ch.broadcasts(SERVER)[0]['file_id']
        mark = len(self.ch.broadcasts(SERVER))
        hole = (70000, 300)
        self.srv.feed('MD3ABC', SERVER, 0xBB, ref.encode_request(fid, 243, [hole]), port='0', ui=True, digis=())
        self.ch.run(60)
        nxt = self.ch.broadcasts(SERVER)[mark:mark + 7]
        self.assertTrue(any(f['offset'] <= hole[0] < f['offset'] + len(f['data']) for f in nxt),
                        f'hole {hole} not in the first burst: {[f["offset"] for f in nxt]}')


if __name__ == '__main__':
    unittest.main()
