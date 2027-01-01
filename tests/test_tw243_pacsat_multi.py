"""
TW-243 (DEV-Testwache, blind): PACSAT reception over a digipeater and from several servers at once.

doc/protokolle/PACSAT_BROADCAST.md:
- 2.1: broadcasts are evaluated whatever path they came over; 3.1.2: the key of a file is (source call with SSID,
  port, file_id): the path is not part of it, the same file_id of another source is another file;
- 3.5.4/3.5.6: a hole request goes to the source call of the key's frames, without digipeater path;
- section 5: frames of our own call (echo over a digipeater) are ignored;
- 3.5.2 [PB-24]: servers that interleave their files do not keep a key from asking for its holes.

Receiver and servers are the contract objects of tests/pacsat_spec_adapter.py, frames are built and checked with the
Testwache oracle tests/pacsat_ref.py.
"""
import os
import random
import unittest

try:
    import pacsat_ref as ref
    import pacsat_spec_adapter as adapter
    import tw243_pacsat_chan as chan
except ImportError:
    from tests import pacsat_ref as ref
    from tests import pacsat_spec_adapter as adapter
    from tests import tw243_pacsat_chan as chan

SRV_A, SRV_B, LISTENER, DIGI = 'MD2ABC', 'MD3ABC', 'MD1XYZ', 'MD7DIG'
FID = 0x123


def make_file(seed, fid=FID, size=3000, name=b'multi.bin'):
    return ref.build_file(chan.random_body(size, seed), [(0x26, name)], file_number=fid)


def body_of(file_bytes):
    return file_bytes[ref.parse_pfh(file_bytes)['body_offset']:]


@adapter.skip_unless('make_receiver')
class TestViaDigi(adapter.RxBase):
    def feed_via(self, file_bytes, pieces, digis, src=adapter.SERVER, fid=FID):
        for off, ln in pieces:
            self.rx.feed(src, 'QST-1', 0xBB, ref.encode_broadcast(fid, 0, off, file_bytes[off:off + ln]),
                         port='0', ui=True, digis=digis)

    def pieces(self, data, piece=200):
        return [(off, min(piece, len(data) - off)) for off in range(0, len(data), piece)]

    def test_whole_file_over_a_digi(self):
        data = make_file(1)
        self.feed_via(data, self.pieces(data), (DIGI,))
        self.assertEqual(self.state(FID), 'complete')
        self.assertEqual(list(self.quarantine().values()), [body_of(data)])

    def test_two_digis(self):
        data = make_file(2)
        self.feed_via(data, self.pieces(data), (DIGI, 'MD8DIG-3'))
        self.assertEqual(self.state(FID), 'complete')

    def test_direct_and_via_digi_are_one_file(self):
        data = make_file(3)
        parts = self.pieces(data)
        self.feed_via(data, parts[0::2], ())
        self.feed_via(data, parts[1::2], (DIGI,))
        self.assertEqual(self.state(FID), 'complete')
        self.assertEqual(list(self.quarantine().values()), [body_of(data)])

    def test_the_same_piece_twice_over_two_ways(self):
        """the digi repeats what we heard direct: a duplicate, no conflict"""
        data = make_file(4)
        for off, ln in self.pieces(data):
            self.feed_via(data, [(off, ln)], ())
            self.feed_via(data, [(off, ln)], (DIGI,))
        self.assertEqual(self.state(FID), 'complete')
        self.assertEqual(self.rx.counters().get('conflict', 0), 0)
        self.assertEqual(len(self.quarantine()), 1)

    def test_own_echo_over_a_digi_ignored(self):
        data = make_file(5)
        self.feed_via(data, self.pieces(data), (DIGI,), src=adapter.MYCALL)
        self.assertIsNone(self.rx.state(adapter.MYCALL, '0', FID))
        self.assertEqual(self.quarantine(adapter.MYCALL), {})

    def test_own_echo_with_other_ssid_ignored(self):
        """own call = own station: an echo of our call with another SSID (second port) is ours too"""
        if not os.environ.get('POPT_TW243_OFFEN'):
            self.skipTest('TW-243 open: is MD1XYZ-5 "our own call" for the echo rule (section 5)?')
        data = make_file(6)
        self.feed_via(data, self.pieces(data), (DIGI,), src=adapter.MYCALL + '-5')
        self.assertIsNone(self.rx.state(adapter.MYCALL + '-5', '0', FID))


@adapter.skip_unless('make_receiver', 'requests')
class TestRequestToServerHeardViaDigi(adapter.RxBase):
    SENDS_ALLOWED = True
    CFG = {'pb_req_enabled': True, 'pb_req_ports': ['0']}

    def test_request_to_the_source_without_path(self):
        data = make_file(7)
        for n, off in enumerate(range(0, len(data), 200)):
            if n == 5:
                continue
            self.rx.feed(adapter.SERVER, 'QST-1', 0xBB, ref.encode_broadcast(FID, 0, off, data[off:off + 200]),
                         port='0', ui=True, digis=(DIGI,))
        self.assertEqual(self.state(FID), 'active')
        self.run_for(400)
        self.assertTrue(self.sent.frames, 'no request')
        for dest, pid, info, port, digis in self.sent.frames:
            self.assertEqual((dest.upper(), pid, digis), (adapter.SERVER, 0xBB, ()))
            self.assertEqual(ref.decode_request(info)['file_id'], FID)


@adapter.skip_unless('make_receiver', 'requests')
class TestTwoServersOneListener(adapter.RxBase):
    """two servers broadcast different files under the SAME file_id, interleaved, each with its own holes"""
    SENDS_ALLOWED = True
    CFG = {'pb_req_enabled': True, 'pb_req_ports': ['0']}
    SKIP_A, SKIP_B = {2, 9}, {4, 5, 11}

    def setUp(self):
        super().setUp()
        self.files = {SRV_A: make_file(11, name=b'a.bin'), SRV_B: make_file(12, name=b'b.bin')}
        parts = {src: [(off, min(200, len(d) - off)) for off in range(0, len(d), 200)]
                 for src, d in self.files.items()}
        skip = {SRV_A: self.SKIP_A, SRV_B: self.SKIP_B}
        for n in range(max(len(p) for p in parts.values())):
            for src in (SRV_A, SRV_B):
                if n < len(parts[src]) and n not in skip[src]:
                    off, ln = parts[src][n]
                    self.feed(ref.encode_broadcast(FID, 0, off, self.files[src][off:off + ln]), src=src)
        for src in (SRV_A, SRV_B):
            self.assertEqual(self.rx.state(src, '0', FID), 'active')
        self.missing = {src: [parts[src][n] for n in sorted(skip[src])] for src in (SRV_A, SRV_B)}

    def asked(self):
        out = {}
        for dest, _pid, info, _port, _digis in self.sent.frames:
            req = ref.decode_request(info)
            out.setdefault(dest.upper(), []).extend(req['holes'])
        return out

    def covers(self, holes, missing):
        return all(any(o <= m_off and m_off + m_ln <= o + ln for o, ln in holes) for m_off, m_ln in missing)

    def test_each_server_is_asked_for_its_own_holes(self):
        self.run_for(900)
        asked = self.asked()
        self.assertEqual(set(asked), {SRV_A, SRV_B})
        for src in (SRV_A, SRV_B):
            self.assertTrue(self.covers(asked[src], self.missing[src]), (src, asked[src], self.missing[src]))
            other = SRV_B if src == SRV_A else SRV_A
            for hole in self.missing[other]:
                self.assertFalse(self.covers(asked[src], [hole]), f'{src} asked for a hole of {other} only: {hole}')

    def test_both_complete_after_the_holes_come(self):
        for src in (SRV_A, SRV_B):
            for off, ln in self.missing[src]:
                self.feed(ref.encode_broadcast(FID, 0, off, self.files[src][off:off + ln]), src=src)
        for src in (SRV_A, SRV_B):
            self.assertEqual(self.rx.state(src, '0', FID), 'complete')
            self.assertEqual(list(self.quarantine(src).values()), [body_of(self.files[src])])

    def test_pieces_of_the_other_server_fill_nothing(self):
        """B's piece at A's hole offset (same file_id) must not complete A"""
        for off, ln in self.missing[SRV_A]:
            self.feed(ref.encode_broadcast(FID, 0, off, self.files[SRV_B][off:off + ln]), src=SRV_B)
        self.assertEqual(self.rx.state(SRV_A, '0', FID), 'active')
        self.assertEqual(self.quarantine(SRV_A), {})


@adapter.skip_unless('make_receiver', 'requests')
class TestOneServerInterleavedFiles(adapter.RxBase):
    SENDS_ALLOWED = True
    CFG = {'pb_req_enabled': True, 'pb_req_ports': ['0']}

    def test_each_file_asked_by_its_id(self):
        files = {fid: make_file(20 + fid, fid=fid, name=b'f%d.bin' % fid) for fid in (1, 2, 3)}
        skip = {1: {3}, 2: {0}, 3: {7, 8}}          # file 2 misses its PFH start
        parts = {fid: [(o, min(200, len(d) - o)) for o in range(0, len(d), 200)] for fid, d in files.items()}
        for n in range(max(len(p) for p in parts.values())):
            for fid in files:
                if n < len(parts[fid]) and n not in skip[fid]:
                    off, ln = parts[fid][n]
                    self.feed(ref.encode_broadcast(fid, 0, off, files[fid][off:off + ln]))
        self.run_for(1200)
        asked = {}
        for _dest, _pid, info, _port, _digis in self.sent.frames:
            req = ref.decode_request(info)
            asked.setdefault(req['file_id'], []).extend(req['holes'])
        self.assertEqual(set(asked), {1, 2, 3}, f'not every file asked: {sorted(asked)}')
        for fid, holes in asked.items():
            for n in skip[fid]:
                off, ln = parts[fid][n]
                self.assertTrue(any(o <= off and off + ln <= o + l2 for o, l2 in holes), (fid, n, holes))


@adapter.skip_unless('make_server', 'make_receiver', 'requests')
class TestTwoPoptServersEndToEnd(unittest.TestCase):
    """two PoPT servers on one channel (their file ids start alike), one listener, lossy channel"""

    def run_channel(self, seed):
        ch = chan.Channel(self)
        want = {}
        for n, call in enumerate((SRV_A, SRV_B)):
            files = {'md%dfile%d.bin' % (n + 1, k): chan.random_body(3000 + 500 * k, seed * 10 + n * 3 + k)
                     for k in range(2)}
            ch.add_server(call, files, paclen=128, baud=1200, maxframe=4)
            want[call] = {chan.sha(b) for b in files.values()}
        ch.add_receiver(LISTENER, cfg=dict(pb_req_enabled=True, pb_req_ports=['0']), paclen=128, seed=seed)
        lossy = random.Random(seed)
        ch.loss = lambda src, dest, frame: dest == LISTENER and src != LISTENER and lossy.random() < 0.25
        hit = ch.run(6 * 3600, until=lambda: all(ch.bodies(LISTENER, c) == want[c] for c in want), every=30)
        return ch, want, hit

    def test_all_files_of_both_servers(self):
        ch, want, hit = self.run_channel(seed=4)
        self.assertIsNotNone(hit, {c: len(ch.bodies(LISTENER, c)) for c in want})
        ids = {c: {f['file_id'] for f in ch.broadcasts(c)} for c in want}
        self.assertTrue(ids[SRV_A] & ids[SRV_B], 'the servers used different ids - test did not bite')

    def test_requests_reach_only_the_asked_server(self):
        ch, want, _hit = self.run_channel(seed=5)
        reqs = ch.requests(LISTENER)
        self.assertTrue(reqs, 'no request sent')
        served = {c: ch.stations[c].counters().get('req_holes', 0) for c in want}
        asked = {c: len([r for r in reqs if r[0].upper() == c]) for c in want}
        for call in want:
            self.assertLessEqual(served[call], asked[call],
                                 f'{call} served requests addressed to the other server ({served} vs {asked})')


if __name__ == '__main__':
    unittest.main()
