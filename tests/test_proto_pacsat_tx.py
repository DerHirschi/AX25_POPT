"""
PACSAT broadcast server, stage 3 (doc/protokolle/PACSAT_BROADCAST.md 3.6; section 10 point 9). Against the
implementation (contract make_server, skipped until bound in tests/pacsat_spec_adapter.py); virtual clock,
housekeeping every virtual second; every sent frame is checked with the Testwache oracle.
  - off by default; only regular files of data/ft_pacsat/out/ (no symlinks, size <= pb_tx_max_size);
  - frames: UI to QST-1, PID 0xBB, no path, byte mode, flags exactly 0x02 (no L, no E), data <= PACLEN - 13;
    the collected file is PFH + body with item 0x26, item 0x8050 and right sums, PFH item 0x01 = file_id;
  - PFH range again at least every pb_tx_pfh_every pieces;
  - quiet time, burst <= MaxFrame, pause >= 2 x pb_quiet_s [PB-26]; air time <= 20 % per 10 min (info bytes
    only, a lower bound of the real air time) and no baud rate -> no broadcast [PB-27];
  - hole requests served first; stop from a listener ignored; requests for unknown file ids ignored.
Not covered (spec leaves it open): request flood report (event kind with DEV-Security), file_id reuse over 30
days, side file for title/keywords.
"""
import hashlib
import os
import random
import tempfile
import unittest

try:
    import pacsat_ref as ref
    import pacsat_spec_adapter as adapter
except ImportError:
    from tests import pacsat_ref as ref
    from tests import pacsat_spec_adapter as adapter

MYCALL = adapter.MYCALL
TX_ON = {'pb_tx_enabled': True, 'pb_tx_ports': ['0'], 'pb_tx_max_size': 1024 * 1024}
PACLEN, BAUD, MAXFRAME, QUIET = 128, 1200, 4, 5


class TimedSend(adapter.SendLog):
    def __init__(self, clock):
        adapter.SendLog.__init__(self)
        self.clock = clock
        self.times = []

    def __call__(self, dest, pid, info, port='0', digis=()):
        adapter.SendLog.__call__(self, dest, pid, info, port, digis)
        self.times.append(self.clock())


@adapter.skip_unless('make_server')
class ServerTest(unittest.TestCase):
    CFG = TX_ON
    BAUD = {'0': BAUD}

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix='popt_pacsat_tx_')
        self.addCleanup(self._tmp.cleanup)
        self.data_dir = os.path.join(self._tmp.name, 'data')
        self.out = os.path.join(self.data_dir, 'ft_pacsat', 'out')
        os.makedirs(self.out)
        self.clock = adapter.FakeClock()
        self.sent = TimedSend(self.clock)
        self.body = bytes(random.Random(53).getrandbits(8) for _ in range(20000))
        with open(os.path.join(self.out, 'hello.txt'), 'wb') as fh:
            fh.write(self.body)
        self.srv = self.new_server()

    def new_server(self, cfg=None, baud=None):
        return adapter.get('make_server')(dict(self.CFG if cfg is None else cfg), self.clock, self.sent,
                                          self.data_dir, mycall=MYCALL, paclen={'0': PACLEN},
                                          baud=dict(self.BAUD) if baud is None else baud,
                                          maxframe={'0': MAXFRAME})

    def run_for(self, seconds, step=1.0):
        end = self.clock.now + seconds
        while self.clock.now < end:
            self.clock.advance(step)
            self.srv.housekeeping()

    def decoded(self):
        out = []
        for dest, pid, info, port, digis in self.sent.frames:
            ok, counter, fields = ref.decode_broadcast(info)
            self.assertTrue(ok, counter)
            out.append(fields)
        return out

    def assemble(self):
        files = {}
        for f in self.decoded():
            buf = files.setdefault(f['file_id'], {})
            for i, byte in enumerate(f['data']):
                buf[f['offset'] + i] = byte
        return {fid: bytes(buf[i] for i in range(len(buf))) for fid, buf in files.items()
                if sorted(buf) == list(range(len(buf)))}

    # ----------------------------------------------------------------------------------------------- tests
    def test_off_by_default(self):
        self.srv = self.new_server(cfg={})
        self.run_for(3600, step=5)
        self.assertEqual(self.sent.frames, [])

    def test_frames_and_file(self):
        self.run_for(4 * 3600, step=1)
        self.assertTrue(self.sent.frames)
        for dest, pid, info, port, digis in self.sent.frames:
            self.assertEqual((dest.upper(), pid, port, tuple(digis)), ('QST-1', 0xBB, '0', ()))
            self.assertEqual(info[0], 0x02, 'byte mode, no L, no E (3.6.6)')
            self.assertLessEqual(len(info) - 11, PACLEN - 13)
        files = self.assemble()
        self.assertEqual(len(files), 1)
        fid, file_bytes = files.popitem()
        self.assertEqual(ref.check_pacsat_file(file_bytes), (True, None))
        info = ref.parse_pfh(file_bytes)
        self.assertEqual(info['file_number'], fid)
        self.assertEqual([bytes(v) for v in info['items'][0x26]], [b'hello.txt'])
        self.assertEqual(bytes(info['items'][ref.ITEM_SHA256][0]), hashlib.sha256(self.body).digest())
        self.assertEqual(file_bytes[info['body_offset']:], self.body)

    def test_pfh_repeated(self):
        self.run_for(4 * 3600, step=1)
        offsets = [f['offset'] for f in self.decoded()]
        zeros = [i for i, off in enumerate(offsets) if off == 0]
        self.assertTrue(zeros)
        for a, b in zip(zeros, zeros[1:] + [len(offsets)]):
            self.assertLessEqual(b - a, 32 + 1, 'pb_tx_pfh_every 32')

    def test_quiet_time(self):
        for _ in range(600):
            self.srv.feed('MD5ABC', 'MD6ABC', 0xF0, b'chatter', port='0', ui=True, digis=())
            self.run_for(3)
        self.assertEqual(self.sent.frames, [], 'PB-26: only after pb_quiet_s without foreign frames')

    def test_bursts_and_pause(self):
        self.run_for(3600, step=1)
        times = self.sent.times
        self.assertTrue(times)
        burst = 1
        for a, b in zip(times, times[1:]):
            if b - a < 2 * QUIET:
                burst += 1
                self.assertLessEqual(burst, MAXFRAME, 'PB-26: burst <= MaxFrame, then pause >= 2 x pb_quiet_s')
            else:
                burst = 1

    def test_airtime_cap(self):
        self.run_for(2 * 3600, step=1)
        events = list(zip(self.sent.times, (len(f[2]) for f in self.sent.frames)))
        for start, _ in events:
            in_window = sum(n for t, n in events if start <= t < start + 600)
            self.assertLessEqual(in_window * 8.0 / BAUD, 0.20 * 600 + 1e-6, 'PB-27 air-time cap 20 %')

    def test_no_baud_no_broadcast(self):
        self.srv = self.new_server(baud={})
        self.run_for(1800, step=2)
        self.assertEqual(self.sent.frames, [])

    def test_connected_traffic_first(self):
        if not hasattr(self.srv, 'connected_pending'):
            self.skipTest('connected_pending not offered by the harness')
        self.srv.connected_pending('0', True)
        self.run_for(600)
        self.assertEqual(self.sent.frames, [])

    def test_symlink_and_oversize_not_sent(self):
        for name in os.listdir(self.out):
            os.unlink(os.path.join(self.out, name))
        target = os.path.join(self.data_dir, 'secret.txt')
        with open(target, 'wb') as fh:
            fh.write(b'secret ' * 50)
        try:
            os.symlink(target, os.path.join(self.out, 'link.txt'))
        except (OSError, NotImplementedError):
            self.skipTest('no symlinks')
        with open(os.path.join(self.out, 'big.bin'), 'wb') as fh:
            fh.write(b'b' * 2000)
        self.srv = self.new_server(cfg=dict(TX_ON, pb_tx_max_size=1000))
        self.run_for(1800)
        self.assertEqual(self.sent.frames, [])

    def test_hole_request_served_first(self):
        self.run_for(120)
        self.assertTrue(self.sent.frames, 'broadcast started within 120 s')
        fid = self.decoded()[0]['file_id']
        hole = (len(self.body) - 300, 100)          # inside the body whatever the PFH length
        self.srv.feed('MD3ABC', MYCALL, 0xBB, ref.encode_request(fid, PACLEN - 13, [hole]), port='0', ui=True,
                      digis=())
        mark = len(self.sent.frames)
        self.run_for(60)
        nxt = self.decoded()[mark:mark + MAXFRAME]
        self.assertTrue(any(f['offset'] <= hole[0] < f['offset'] + len(f['data']) for f in nxt),
                        'hole bytes in the first burst after the request')

    def test_stop_from_listener_ignored(self):
        self.run_for(120)
        self.assertTrue(self.sent.frames, 'broadcast started within 120 s')
        fid = self.decoded()[0]['file_id']
        self.srv.feed('MD3ABC', MYCALL, 0xBB, ref.encode_request(fid, 100, cc=ref.CC_STOP), port='0', ui=True,
                      digis=())
        mark = len(self.sent.frames)
        self.run_for(300)
        self.assertTrue(any(f['file_id'] == fid for f in self.decoded()[mark:]), 'CC = 1 from a listener ignored')

    def test_unknown_file_id_ignored(self):
        for cc, holes in ((ref.CC_START, ()), (ref.CC_HOLES, [(0, 100)])):
            self.srv.feed('MD3ABC', MYCALL, 0xBB, ref.encode_request(0xDEAD, 100, holes, cc=cc), port='0',
                          ui=True, digis=())
        self.run_for(600)
        self.assertNotIn(0xDEAD, {f['file_id'] for f in self.decoded()})


if __name__ == '__main__':
    unittest.main()
