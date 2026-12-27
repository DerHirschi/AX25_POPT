"""
PACSAT hole requests, stage 2 (doc/protokolle/PACSAT_BROADCAST.md 3.5, 2.5; section 10 point 8).
Against the implementation (contract make_receiver plus the stage 2 gate 'requests' in
tests/pacsat_spec_adapter.py: skipped while 'requests' is None - stage 1 has no pb_req);
virtual clock, random delay from random.Random(53), housekeeping every virtual second.
  - first request only after pb_req_idle_s + pb_req_delay_min, then exactly one: UI to the source call, PID 0xBB,
    no path, CC = 2, block size PACLEN - 13, holes ascending and covering the missing bytes;
  - NAK suppression [PB-24]: covering foreign request to the same server cancels, a non-covering one or one to
    another server does not; new pieces of the key cancel;
  - limits [PB-25]: one request per key per pb_req_min_gap_s, at most pb_req_max_per_hour per port in any 3600 s
    (sliding window, PB-SPEC-5), hole list cut to PACLEN (7 + 5k <= paclen, k <= 32) lowest offsets first;
    neighbouring holes merged when one is < pb_req_min_hole and the bytes between are < pb_req_min_hole
    (counted in bytes, PB-SPEC-5);
  - never CC = 0 / CC = 1 (checked on every sent frame); off / port not listed -> nothing; pb_req_dest; quiet
    time; provisional key: PFH range only while the server was heard within pb_req_server_seen_min;
    pb_req_dest looked up with the call as heard (SSID) first, then the base call (PB-SPEC-5).
"""
import unittest

try:
    import pacsat_ref as ref
    import pacsat_spec_adapter as adapter
except ImportError:
    from tests import pacsat_ref as ref
    from tests import pacsat_spec_adapter as adapter

SERVER = adapter.SERVER
OTHER = 'MD3ABC'
FID = 0x123
IDLE, DMIN, DMAX, QUIET, GAP = 120, 10, 60, 5, 300


def make_file(size_body=4000, file_number=FID, seed=5):
    body = bytes(((i * 17) ^ seed) & 0xFF for i in range(size_body))
    return ref.build_file(body, [(0x26, b'req.bin')], file_number=file_number)


def merge(intervals):
    out = []
    for lo, hi in sorted(intervals):
        if out and lo <= out[-1][1]:
            out[-1][1] = max(out[-1][1], hi)
        else:
            out.append([lo, hi])
    return [tuple(x) for x in out]


def holes_of(size, pieces):
    have = merge([(off, off + ln) for off, ln in pieces])
    out, pos = [], 0
    for lo, hi in have:
        if lo > pos:
            out.append((pos, lo))
        pos = max(pos, hi)
    if pos < size:
        out.append((pos, size))
    return out


@adapter.skip_unless('make_receiver', 'requests')
class _ReqBase(adapter.RxBase):
    SENDS_ALLOWED = True
    CFG = {'pb_req_enabled': True, 'pb_req_ports': ['0']}

    def tearDown(self):
        for dest, pid, info, port, digis in getattr(self, 'sent', adapter.SendLog()).frames:
            self.assertEqual(pid, 0xBB)
            self.assertNotEqual(dest.upper(), 'QST-1')
            self.assertEqual(digis, (), '3.5.4 without digipeater path')
            req = ref.decode_request(info)
            self.assertIsNotNone(req, 'invalid request frame %s' % info.hex())
            self.assertEqual(req['cc'], ref.CC_HOLES, 'PB-25 never start/stop')

    def requests(self):
        return [(dest, port, ref.decode_request(info)) for dest, _, info, port, _ in self.sent.frames]

    def with_holes(self, file_bytes=None, skip=(3, 7, 8, 15), piece=200, file_id=FID, src=SERVER, port='0'):
        file_bytes = file_bytes or make_file(file_number=file_id)
        pieces = [(off, piece) for i, off in enumerate(range(0, len(file_bytes), piece)) if i not in skip]
        pieces = [(off, min(ln, len(file_bytes) - off)) for off, ln in pieces]
        self.feed_pieces(file_bytes, file_id, pieces, src=src, port=port)
        self.assertEqual(self.rx.state(src, port, file_id), 'active')
        return file_bytes, holes_of(len(file_bytes), pieces)

    def assertCovers(self, req_holes, missing, size):
        covered = merge([(off, off + ln) for off, ln in req_holes])
        for lo, hi in missing:
            self.assertTrue(any(c_lo <= lo and hi <= c_hi for c_lo, c_hi in covered), (lo, hi, covered))
        for off, ln in req_holes:
            self.assertLessEqual(off + ln, size)
        offs = [off for off, _ in req_holes]
        self.assertEqual(offs, sorted(offs), 'lowest offsets first')


class RequestTimingTest(_ReqBase):
    def test_one_request_after_idle_and_delay(self):
        file_bytes, missing = self.with_holes()
        self.run_for(IDLE + DMIN - 1)
        self.assertEqual(self.sent.frames, [], 'not before idle + minimum delay')
        self.run_for(DMAX - DMIN + QUIET + 5)
        reqs = self.requests()
        self.assertEqual(len(reqs), 1)
        dest, port, req = reqs[0]
        self.assertEqual((dest.upper(), port), (SERVER, '0'))
        self.assertEqual(req['file_id'], FID)
        self.assertEqual(req['block_size'], 256 - 13, '3.5.5 block size = PACLEN - 13')
        self.assertCovers(req['holes'], missing, len(file_bytes))

    def test_disabled_sends_nothing(self):
        self.rx = self.new_receiver(pb_req_enabled=False)
        self.with_holes()
        self.run_for(2 * 3600, step=5)
        self.assertEqual(self.sent.frames, [])

    def test_port_not_listed_sends_nothing(self):
        self.rx = self.new_receiver(pb_rx_ports=['0', '1'], pb_req_ports=['1'])
        self.with_holes()
        self.run_for(2 * 3600, step=5)
        self.assertEqual(self.sent.frames, [])

    def test_complete_file_no_request(self):
        self.feed_file(make_file(), FID, 200)
        self.assertEqual(self.state(FID), 'complete')
        self.run_for(3600, step=2)
        self.assertEqual(self.sent.frames, [])

    def test_refused_key_no_request(self):
        self.rx = self.new_receiver(pb_rx_deny_calls=[SERVER])
        file_bytes = make_file()
        self.feed_pieces(file_bytes, FID, [(0, 400)])
        self.run_for(3600, step=2)
        self.assertEqual(self.sent.frames, [])

    def test_dest_mapping(self):
        self.rx = self.new_receiver(pb_req_dest={SERVER: SERVER + '-11'})
        self.with_holes()
        self.run_for(IDLE + DMAX + QUIET + 10)
        self.assertEqual([d.upper() for d, _, _ in self.requests()], [SERVER + '-11'])

    def test_dest_mapping_ssid_first_then_base_call(self):
        src = SERVER + '-3'
        # base call only: applies to the source with SSID
        self.rx = self.new_receiver(pb_req_dest={SERVER: 'MD7ABC-11'})
        self.with_holes(src=src)
        self.run_for(IDLE + DMAX + QUIET + 10)
        self.assertEqual([d.upper() for d, _, _ in self.requests()], ['MD7ABC-11'])
        # both: the key with SSID wins
        self.sent.frames.clear()
        self.rx = self.new_receiver(pb_req_dest={SERVER: 'MD7ABC-11', src: 'MD8ABC-11'})
        self.with_holes(make_file(file_number=FID + 1, seed=9), src=src, file_id=FID + 1)
        self.run_for(IDLE + DMAX + QUIET + 10)
        self.assertIn('MD8ABC-11', [d.upper() for d, _, _ in self.requests()])
        self.assertNotIn('MD7ABC-11', [d.upper() for d, _, _ in self.requests()])

    def test_quiet_time(self):
        self.with_holes()
        for _ in range(int((IDLE + DMAX + 60) / 3)):
            self.feed(b'chatter', src='MD5ABC', dest='MD6ABC', pid=0xF0)
            self.run_for(3)
        self.assertEqual(self.sent.frames, [], 'never sent while foreign frames come every 3 s (pb_quiet_s 5)')
        self.run_for(DMAX + QUIET + 5)
        self.assertEqual(len(self.sent.frames), 1)

    def test_connected_traffic_first(self):
        if not hasattr(self.rx, 'connected_pending'):
            self.skipTest('connected_pending not offered by the harness')
        self.with_holes()
        self.rx.connected_pending('0', True)
        self.run_for(IDLE + DMAX + QUIET + 30)
        self.assertEqual(self.sent.frames, [])
        self.rx.connected_pending('0', False)
        self.run_for(QUIET + 5)
        self.assertEqual(len(self.sent.frames), 1)

    def test_provisional_pfh_range(self):
        file_bytes = make_file()
        plen = ref.parse_pfh(file_bytes)['body_offset']
        self.feed_pieces(file_bytes, FID, [(off, 200) for off in range(400, len(file_bytes), 200)])
        self.assertEqual(self.state(FID), 'provisional')
        self.run_for(IDLE + DMAX + QUIET + 10)
        reqs = self.requests()
        self.assertEqual(len(reqs), 1)
        self.assertEqual(reqs[0][2]['holes'][0][0], 0, 'PFH range from offset 0')
        self.assertLessEqual(plen, 400)

    def test_provisional_server_silent_no_request(self):
        # idle 700 s > pb_req_server_seen_min 10 min: when the planner could start, the server is silent too long
        self.rx = self.new_receiver(pb_req_idle_s=700)
        file_bytes = make_file()
        self.feed_pieces(file_bytes, FID, [(2000, 200), (2200, 200)])
        self.assertEqual(self.state(FID), 'provisional')
        self.run_for(1500, step=2)
        self.assertEqual(self.sent.frames, [])


class SuppressionTest(_ReqBase):
    """PB-24: the foreign request is heard 1 s after the idle time, i.e. inside the random delay (>= 10 s)."""

    def test_covering_foreign_request_cancels(self):
        file_bytes, _ = self.with_holes()
        self.run_for(IDLE + 1)
        self.assertEqual(self.sent.frames, [])
        self.feed(ref.encode_request(FID, 200, [(0, len(file_bytes))]), src=OTHER, dest=SERVER)
        self.run_for(IDLE + DMIN - 2)
        self.assertEqual(self.sent.frames, [], 'cancelled, waits as if it had asked itself')

    def test_exactly_covering_foreign_request_cancels(self):
        file_bytes, missing = self.with_holes()
        self.run_for(IDLE + 1)
        self.feed(ref.encode_request(FID, 200, [(lo, hi - lo) for lo, hi in missing]), src=OTHER, dest=SERVER)
        self.run_for(IDLE + DMIN - 2)
        self.assertEqual(self.sent.frames, [])

    def test_partial_foreign_request_does_not_cancel(self):
        file_bytes, missing = self.with_holes()
        self.run_for(IDLE + 1)
        lo, hi = missing[0]
        self.feed(ref.encode_request(FID, 200, [(lo, hi - lo)]), src=OTHER, dest=SERVER)
        self.run_for(DMAX + QUIET + 5)
        self.assertEqual(len(self.sent.frames), 1)

    def test_foreign_request_other_file_or_server_does_not_cancel(self):
        file_bytes, _ = self.with_holes()
        self.run_for(IDLE + 1)
        self.feed(ref.encode_request(FID + 1, 200, [(0, len(file_bytes))]), src=OTHER, dest=SERVER)
        self.feed(ref.encode_request(FID, 200, [(0, len(file_bytes))]), src=OTHER, dest='MD4ABC')
        self.run_for(DMAX + QUIET + 5)
        self.assertEqual(len(self.sent.frames), 1)

    def test_foreign_start_or_stop_does_not_cancel(self):
        self.with_holes()
        self.run_for(IDLE + 1)
        self.feed(ref.encode_request(FID, 200, cc=0), src=OTHER, dest=SERVER)
        self.feed(ref.encode_request(FID, 200, cc=1), src=OTHER, dest=SERVER)
        self.run_for(DMAX + QUIET + 5)
        self.assertEqual(len(self.sent.frames), 1)

    def test_already_held_piece_does_not_cancel(self):
        """ [PB-24] new (KOORDINATION after FILETRANSFER>KOORDINATION-159): only a piece with NEW bytes counts; an
            interleaving server rotating bytes we hold does not cancel the planned request """
        file_bytes, _ = self.with_holes()
        self.run_for(IDLE + 1)
        self.feed_pieces(file_bytes, FID, [(0, 200)])            # the server rotates again (already-held bytes)
        self.run_for(DMAX + QUIET + 5)
        self.assertEqual(len(self.sent.frames), 1, 'held bytes do not cancel')

    def test_new_bytes_cancel(self):
        """ counter-case: a piece that fills part of a hole cancels the planned request """
        file_bytes, missing = self.with_holes()
        self.run_for(IDLE + 1)
        lo, _hi = missing[0]
        self.feed_pieces(file_bytes, FID, [(lo, 200)])           # new bytes of the first hole
        self.run_for(IDLE + DMIN - 2)
        self.assertEqual(self.sent.frames, [], 'new bytes cancel, the idle time starts again')

    def test_idle_counts_from_the_last_new_bytes(self):
        """ held bytes arriving all the time do not push the request out: the idle time counts from new bytes """
        file_bytes, _ = self.with_holes()
        waited = 0
        while not self.sent.frames and waited < IDLE + DMAX + QUIET + 10:
            if waited % 20 == 0:
                self.feed_pieces(file_bytes, FID, [(0, 200)])
            self.run_for(1)
            waited += 1
        self.assertEqual(len(self.sent.frames), 1, 'request despite a server rotating held bytes')
        self.assertGreaterEqual(waited, IDLE + DMIN - 1)


class LimitTest(_ReqBase):
    def test_gap_per_key(self):
        self.with_holes()
        waited = 0
        while not self.sent.frames and waited < IDLE + DMAX + QUIET + 30:
            self.run_for(1)
            waited += 1
        self.assertEqual(len(self.sent.frames), 1)
        self.run_for(GAP - 2)
        self.assertEqual(len(self.sent.frames), 1, 'pb_req_min_gap_s 300 per key')

    def test_hourly_limit_per_port(self):
        for n in range(8):
            fid = 0x400 + n
            self.with_holes(make_file(file_number=fid, seed=n), skip=(2, 9), file_id=fid)
        self.run_for(3600, step=1)
        reqs = self.requests()
        self.assertGreaterEqual(len(reqs), 1)
        self.assertLessEqual(len(reqs), 6, 'pb_req_max_per_hour 6')

    def test_hourly_limit_sliding_window(self):
        """PB-25 (PB-SPEC-5): at most 6 requests in ANY 3600 s, not per clock hour."""
        # start 50 min into a clock hour: a per-clock-hour counter would allow 6 + 6 around the hour boundary
        self.clock.advance(50 * 60)
        for n in range(16):
            fid = 0x500 + n
            self.with_holes(make_file(file_number=fid, seed=n), skip=(2, 9), file_id=fid)
        times = []
        sent = 0
        for _ in range(3 * 3600):
            self.run_for(1)
            if len(self.sent.frames) > sent:
                times += [self.clock.now] * (len(self.sent.frames) - sent)
                sent = len(self.sent.frames)
        self.assertGreater(len(times), 6, 'the limit is per hour, not for ever')
        for i, start in enumerate(times):
            in_window = [t for t in times[i:] if t - start < 3600]
            self.assertLessEqual(len(in_window), 6, 'more than 6 requests within 3600 s from %s' % start)

    def test_hole_list_cut_to_paclen(self):
        self.PACLEN = {'0': 64}
        self.rx = self.new_receiver()
        file_bytes = make_file(4000)
        skip = set(range(5, 95, 2))                              # PFH (< 250 bytes) complete
        file_bytes, missing = self.with_holes(file_bytes, skip=skip, piece=50)
        self.assertGreater(len(missing), 11)
        self.run_for(IDLE + DMAX + QUIET + 5)
        self.assertEqual(len(self.sent.frames), 1)
        info = self.sent.frames[0][2]
        self.assertLessEqual(len(info), 64)
        req = ref.decode_request(info)
        self.assertLessEqual(len(req['holes']), (64 - 7) // 5)
        self.assertEqual(req['block_size'], 64 - 13)
        self.assertEqual(req['holes'][0][0], missing[0][0], 'lowest offsets first')
        last_req_end = max(off + ln for off, ln in req['holes'])
        self.assertLessEqual(last_req_end, missing[11][0], 'only the lowest holes')

    def test_at_most_32_pairs(self):
        self.PACLEN = {'0': 256}
        self.rx = self.new_receiver()
        file_bytes = make_file(6000)
        file_bytes, missing = self.with_holes(file_bytes, skip=set(range(5, 200, 2)), piece=50)
        self.assertGreater(len(missing), 32)
        self.run_for(IDLE + DMAX + QUIET + 5)
        self.assertEqual(len(self.sent.frames), 1)
        req = ref.decode_request(self.sent.frames[0][2])
        self.assertLessEqual(len(req['holes']), 32)
        self.assertLessEqual(len(self.sent.frames[0][2]), 7 + 5 * 32)

    def test_small_holes_merged_not_lost(self):
        # 21 holes of 2 bytes, 3 bytes apart: each hole < 32 and each gap < 32 bytes -> one pair (PB-SPEC-5)
        file_bytes = make_file(3000)
        plen = ref.parse_pfh(file_bytes)['body_offset']
        base = plen + 100
        pieces = [(0, base)] + [(base + 5 * i + 2, 3) for i in range(20)] + \
                 [(base + 102, len(file_bytes) - base - 102)]
        self.feed_pieces(file_bytes, FID, pieces)
        missing = holes_of(len(file_bytes), pieces)
        self.assertEqual(len(missing), 21)
        self.run_for(IDLE + DMAX + QUIET + 5)
        self.assertEqual(len(self.sent.frames), 1)
        req = ref.decode_request(self.sent.frames[0][2])
        self.assertCovers(req['holes'], missing, len(file_bytes))
        self.assertLess(len(req['holes']), len(missing), 'holes < pb_req_min_hole merged')
        self.assertEqual([tuple(p) for p in req['holes']], [(base, 102)], 'all merged into one pair, in bytes')

    def test_large_holes_or_large_gaps_not_merged(self):
        """PB-25: merge only if one hole < pb_req_min_hole AND the bytes between < pb_req_min_hole."""
        file_bytes = make_file(3000)
        plen = ref.parse_pfh(file_bytes)['body_offset']
        b = plen + 100
        # holes: [b, b+40) and [b+50, b+90): both >= 32, gap 10 -> two pairs
        #        [b+200, b+202) and [b+240, b+242): small holes, gap 38 >= 32 -> two pairs
        pieces = [(0, b), (b + 40, 10), (b + 90, 110), (b + 202, 38), (b + 242, len(file_bytes) - b - 242)]
        self.feed_pieces(file_bytes, FID, pieces)
        missing = holes_of(len(file_bytes), pieces)
        self.assertEqual(missing, [(b, b + 40), (b + 50, b + 90), (b + 200, b + 202), (b + 240, b + 242)])
        self.run_for(IDLE + DMAX + QUIET + 5)
        self.assertEqual(len(self.sent.frames), 1)
        req = ref.decode_request(self.sent.frames[0][2])
        self.assertEqual([tuple(p) for p in req['holes']], [(lo, hi - lo) for lo, hi in missing])


if __name__ == '__main__':
    unittest.main()
