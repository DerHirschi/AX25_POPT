"""
PACSAT receiver against the TNN capture excerpt (doc/protokolle/PACSAT_BROADCAST.md section 9, 2.6, 3.1-3.4).

tests/replay_pacsat_tnn_excerpt.json.gz (DEV-TestBBS capture, 24.12.2026, node call MD3TNN): 23 different UI frames
(PID 0xBB file frames, PID 0xBD directory frames, requests of a test station) and the order of all 1577 heard.
Every frame is fed in the order heard, with the virtual clock following the capture times. Expectations come only
from the capture itself and the Testwache oracle (tests/pacsat_ref.py), never from the implementation:
  - no exception, no log line >= ERROR, nothing sent [PB-21];
  - every file the oracle can put together from the 0xBB frames (header and body sums right, PB-15/PB-19) is in
    the quarantine below MD3TNN, byte for byte, named by the last element of item 0x26 (section 9);
  - counters plausible: no crc_bad / crc_swapped / block_mode / conflict (section 9: TNN never uses block mode,
    CRC high byte first); the 0xBD frames counted, never stored [PB-17] (counter 'dir': DEV-FileTransfer).
"""
import gzip
import os
import unittest

try:
    import pacsat_ref as ref
    import pacsat_spec_adapter as adapter
    from log_assert import assert_no_logs
except ImportError:
    from tests import pacsat_ref as ref
    from tests import pacsat_spec_adapter as adapter
    from tests.log_assert import assert_no_logs

import json

HERE = os.path.dirname(os.path.abspath(__file__))
CAPTURE = os.path.join(HERE, 'replay_pacsat_tnn_excerpt.json.gz')
NODE = 'MD3TNN'
T_CAPTURE = 1798125600          # 2026-12-24 15:20 UTC, the capture afternoon (create times 1798121518 / ...533)


def load_capture():
    with gzip.open(CAPTURE, 'rt', encoding='utf-8') as fh:
        data = json.load(fh)
    frames = [dict(f, info=bytes.fromhex(f['info'])) for f in data['frames']]
    return frames, list(data['order']), list(data['t'])


def oracle_files(frames, order):
    """{file_id: file bytes} of every file the oracle puts together completely and checks right."""
    parts = {}
    for idx in order:
        f = frames[idx]
        if f['pid'] != ref.PID_FILE or ref.classify(f['dst'], f['pid']) != 'broadcast':
            continue
        ok, _, fields = ref.decode_broadcast(f['info'])
        if ok:
            parts.setdefault(fields['file_id'], {})[fields['offset']] = fields['data']
    out = {}
    for fid, pieces in parts.items():
        buf = bytearray()
        for off in sorted(pieces):
            data = pieces[off]
            if len(buf) < off + len(data):
                buf.extend(b'\0' * (off + len(data) - len(buf)))
            buf[off:off + len(data)] = data
        info = ref.parse_pfh(bytes(buf))
        if info is not None and ref.check_pacsat_file(bytes(buf)) == (True, None):
            out[fid] = bytes(buf)
    return out


@unittest.skipUnless(os.path.isfile(CAPTURE), 'capture excerpt missing')
class CaptureSelfTest(unittest.TestCase):
    """The excerpt itself, read with the oracle (runs without any implementation)."""

    def test_capture_shape(self):
        frames, order, times = load_capture()
        self.assertEqual(len(frames), 23)
        self.assertEqual(len(order), len(times))
        self.assertEqual(times, sorted(times))
        self.assertTrue(all(0 <= i < len(frames) for i in order))

    def test_oracle_puts_two_files_together(self):
        frames, order, _ = load_capture()
        files = oracle_files(frames, order)
        self.assertEqual(sorted(len(b) for b in files.values()), [289, 1920], 'section 9: two files')
        for fid, file_bytes in files.items():
            self.assertEqual(ref.parse_pfh(file_bytes)['file_number'], fid)

    def test_all_file_frames_crc_high_byte_first_byte_mode(self):
        frames, order, _ = load_capture()
        for f in frames:
            if ref.classify(f['dst'], f['pid']) in ('broadcast', 'dir'):
                self.assertEqual(ref.crc_verdict(f['info']), 'ok', f['info'][:9].hex())
            if ref.classify(f['dst'], f['pid']) == 'broadcast':
                self.assertEqual(f['info'][0], 0x02, 'section 9: flags 0x02 in every file frame')


@unittest.skipUnless(os.path.isfile(CAPTURE), 'capture excerpt missing')
@adapter.skip_unless('make_receiver')
class CaptureReplayTest(adapter.RxBase):

    def setUp(self):
        adapter.RxBase.setUp(self)
        self.clock.now = float(T_CAPTURE)

    def replay(self):
        frames, order, times = load_capture()
        start = self.clock.now
        with assert_no_logs(self, None, 'ERROR'):
            for idx, t in zip(order, times):
                while self.clock.now < start + t:
                    self.clock.advance(min(1.0, start + t - self.clock.now))
                    self.rx.housekeeping()
                f = frames[idx]
                self.feed(f['info'], src=f['src'], dest=f['dst'], pid=f['pid'])
            self.run_for(120)
        return frames, order

    def test_replay_puts_files_together(self):
        frames, order = self.replay()
        expected = oracle_files(frames, order)
        self.assertEqual(len(expected), 2)
        got = self.quarantine(NODE)
        want = {}
        for fid, file_bytes in expected.items():
            info = ref.parse_pfh(file_bytes)
            name = bytes(info['items'][0x26][0]).decode('latin-1').replace('\\', '/').split('/')[-1]
            want[name] = file_bytes[info['body_offset']:]
            self.assertEqual(self.rx.state(NODE, '0', fid), 'complete')
        self.assertEqual(got, want, 'bodies byte for byte, name = last element of item 0x26')
        self.assertEqual(self.sent.frames, [])

    def test_replay_counters_plausible(self):
        frames, order = self.replay()
        counters = self.rx.counters()
        for name in ('crc_bad', 'crc_swapped', 'block_mode', 'conflict', 'duplicate'):
            self.assertEqual(counters.get(name, 0), 0, name)
        dir_broadcasts = sum(1 for i in order if frames[i]['pid'] == ref.PID_DIR and
                             ref.classify(frames[i]['dst'], ref.PID_DIR) == 'dir')
        dir_all = sum(1 for i in order if frames[i]['pid'] == ref.PID_DIR)
        self.assertEqual(dir_broadcasts, 265, 'section 9: 265 directory frames')
        self.assertTrue(dir_broadcasts <= counters.get('dir', 0) <= dir_all, counters)
        parts = os.path.join(self.data_dir, 'ft_pacsat', 'part')
        leftovers = [n for b, _, fs in os.walk(parts) for n in fs if not n.endswith('.json')]
        self.assertEqual(leftovers, [], 'no part file left after both files are complete')

    def test_replay_twice_no_second_copy(self):
        self.replay()
        first = self.quarantine(NODE)
        self.rx = self.new_receiver()
        self.replay()
        self.assertEqual(self.quarantine(NODE), first, 'a second rotation stores nothing again')

    def test_replay_receiver_off_stores_nothing(self):
        self.rx = self.new_receiver(pb_rx_enabled=False)
        self.replay()
        self.assertEqual(self.quarantine(NODE), {})
        self.assertEqual(self.sent.frames, [])


if __name__ == '__main__':
    unittest.main()
