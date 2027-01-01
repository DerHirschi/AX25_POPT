"""
TW-243 (DEV-Testwache, blind): PACSAT server, bad requests (req_bad) and the digipeater path (pb_tx_path).

doc/protokolle/PACSAT_BROADCAST.md:
- [PB-16] a request frame is valid only with VV = 0, bit 4 = 1, CC != 3, length >= 7, for CC = 2 a length of
  7 + 5k with k >= 1, every pair length >= 1 and offset + length <= 2^24; anything else is dropped and counted
  (stage 3 counter `req_bad`, section 11). CC = 0/1: bytes after block_size are ignored; bits 5-7 are ignored.
  A dropped request serves nothing.
- 3.6.8 / 11: the server sends without a path unless the sysop sets `pb_tx_path` (at most 2 calls); then every
  broadcast frame (file and directory frames) goes over that path.

The server is the contract server of tests/pacsat_spec_adapter.py (virtual clock, nothing on the air).
"""
import os
import struct
import unittest

try:
    import pacsat_ref as ref
    import pacsat_spec_adapter as adapter
    import tw243_pacsat_chan as chan
except ImportError:
    from tests import pacsat_ref as ref
    from tests import pacsat_spec_adapter as adapter
    from tests import tw243_pacsat_chan as chan

SERVER, ASKER = 'MD2ABC', 'MD3ABC'
PACLEN = 128


def request(flags, fid, block=PACLEN - 13, pairs=(), tail=b''):
    out = struct.pack('<BIH', flags, fid, block)
    for off, ln in pairs:
        out += struct.pack('<HBH', off & 0xFFFF, (off >> 16) & 0xFF, ln)
    return out + tail


@adapter.skip_unless('make_server')
class _Server(unittest.TestCase):
    CFG = {}

    def setUp(self):
        self.ch = chan.Channel(self)
        self.body = chan.random_body(6000, 7)
        self.srv = self.ch.add_server(SERVER, {'md1file.bin': self.body}, cfg=self.CFG, paclen=PACLEN, baud=1200,
                                      maxframe=4)
        self.ch.run(120)
        frames = self.ch.broadcasts(SERVER)
        self.assertTrue(frames, 'broadcast started within 120 s')
        self.fid = frames[0]['file_id']

    def ask(self, info, src=ASKER, dest=SERVER, digis=()):
        self.srv.feed(src, dest, 0xBB, info, port='0', ui=True, digis=digis)

    def counter(self, name):
        return self.srv.counters().get(name, 0)


class TestReqBad(_Server):
    HOLE = (4000, 100)

    def bad_frames(self):
        fid, hole = self.fid, [self.HOLE]
        return {
            'version 1': request(0x10 | 0x04 | 2, fid, pairs=hole),
            'version 3': request(0x10 | 0x0C | 2, fid, pairs=hole),
            'bit 4 clear': request(0x02, fid, pairs=hole),
            'cc 3': request(0x10 | 3, fid, pairs=hole),
            'too short': request(0x10 | 2, fid, pairs=hole)[:6],
            'holes without a pair': request(0x10 | 2, fid),
            'pair cut': request(0x10 | 2, fid, pairs=hole)[:-2],
            'pair plus junk': request(0x10 | 2, fid, pairs=hole, tail=b'\x00\x01'),
            'pair length 0': request(0x10 | 2, fid, pairs=[(4000, 0)]),
            'pair beyond 2^24': request(0x10 | 2, fid, pairs=[((1 << 24) - 10, 100)]),
            'good pair, then length 0': request(0x10 | 2, fid, pairs=[self.HOLE, (100, 0)]),
        }

    def test_each_bad_request_is_counted_and_serves_nothing(self):
        for name, info in self.bad_frames().items():
            with self.subTest(name):
                bad, holes = self.counter('req_bad'), self.counter('req_holes')
                self.ask(info)
                self.assertEqual(self.counter('req_bad'), bad + 1, 'req_bad counted')
                self.assertEqual(self.counter('req_holes'), holes, 'nothing served')

    def test_good_requests_are_not_bad(self):
        fid = self.fid
        good = {
            'holes': request(0x10 | 2, fid, pairs=[self.HOLE]),
            'start with tail': request(0x10 | 0, fid, tail=b'\x01\x02\x03'),
            'stop with tail': request(0x10 | 1, fid, tail=b'\xff'),
            'bits 5-7 set': request(0xE0 | 0x10 | 2, fid, pairs=[self.HOLE]),
            'pair up to 2^24': request(0x10 | 2, fid, pairs=[((1 << 24) - 100, 100)]),
            '32 pairs': request(0x10 | 2, fid, pairs=[(n * 10, 5) for n in range(32)]),
        }
        for name, info in good.items():
            with self.subTest(name):
                bad = self.counter('req_bad')
                self.ask(info, src='MD%dABC' % (3 + list(good).index(name)))
                self.assertEqual(self.counter('req_bad'), bad, f'{name} counted as bad')

    def test_valid_hole_after_bad_ones_still_served(self):
        for info in self.bad_frames().values():
            self.ask(info)
        mark = len(self.ch.broadcasts(SERVER))
        self.ask(request(0x10 | 2, self.fid, pairs=[self.HOLE]))
        self.ch.run(60)
        nxt = self.ch.broadcasts(SERVER)[mark:mark + 4]
        self.assertTrue(any(f['offset'] <= self.HOLE[0] < f['offset'] + len(f['data']) for f in nxt),
                        'a good request after bad ones is served first')

    def test_bad_request_with_bits_5_7_and_bad_version(self):
        """bits 5-7 must not hide a bad version"""
        bad = self.counter('req_bad')
        self.ask(request(0xE0 | 0x10 | 0x04 | 2, self.fid, pairs=[self.HOLE]))
        self.assertEqual(self.counter('req_bad'), bad + 1)


class TestPathDefault(_Server):
    def test_no_path_by_default(self):
        self.assertTrue(all(f[5] == () for f in self.ch.sent(src=SERVER)))


class TestPathOne(_Server):
    CFG = {'pb_tx_path': 'MD7DIG', 'pb_tx_dir': True}

    def test_every_frame_over_the_path(self):
        self.ch.run(600)
        frames = self.ch.sent(src=SERVER)
        self.assertTrue(frames)
        self.assertEqual({f[5] for f in frames}, {('MD7DIG',)})
        self.assertTrue([f for f in frames if f[3] == 0xBD], 'directory frames sent (pb_tx_dir on)')

    def test_served_holes_over_the_path(self):
        mark = len(self.ch.log)
        self.ask(request(0x10 | 2, self.fid, pairs=[(4000, 100)]))
        self.ch.run(60)
        self.assertTrue(self.ch.log[mark:])
        self.assertEqual({f[5] for f in self.ch.log[mark:] if f[1] == SERVER}, {('MD7DIG',)})


class TestPathTwo(_Server):
    CFG = {'pb_tx_path': 'MD7DIG MD8DIG-2'}

    def test_both_calls_in_order(self):
        self.ch.run(300)
        self.assertEqual({f[5] for f in self.ch.sent(src=SERVER)}, {('MD7DIG', 'MD8DIG-2')})

    def test_path_costs_air_time(self):
        """the path bytes count against the air-time cap (PB-27 is computed from frame bytes)"""
        self.ch.run(2 * 3600)
        with_path = len(self.ch.sent(src=SERVER))
        plain = chan.Channel(self)
        plain.add_server(SERVER, {'md1file.bin': self.body}, cfg={}, paclen=PACLEN, baud=1200, maxframe=4)
        plain.run(120 + 2 * 3600)
        self.assertLessEqual(with_path, len(plain.sent(src=SERVER)))


@unittest.skipUnless(os.environ.get('POPT_TW243_OFFEN'), 'TW-243 open: pb_tx_path with 3 calls (spec: at most 2)')
class TestPathThree(_Server):
    CFG = {'pb_tx_path': 'MD7DIG MD8DIG MD9DIG'}

    def test_never_more_than_two_digis(self):
        self.ch.run(300)
        self.assertTrue(all(len(f[5]) <= 2 for f in self.ch.sent(src=SERVER)))


if __name__ == '__main__':
    unittest.main()
