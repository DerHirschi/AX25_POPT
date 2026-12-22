"""
R41 TX confirmation, stage 1 (core/ext_process/tx_confirm.py): Dire Wolf's '-d o' lines -> end of sending per frame.
The lines are as Dire Wolf 1.6 and 1.7 wrote them in the measurement (berichte/R41_TX_BESTAETIGUNG_SKIZZE.md).
"""
import unittest

from core.ext_process.tx_confirm import (TxConfirm, FrameKey, key_from_bytes, parse_line, attach, SOURCE_PTT,
                                         SOURCE_NONE)


def addr(call: str, last: bool, c_bit: bool = False, h_bit: bool = False) -> bytes:
    base, _, ssid = call.partition('-')
    return (bytes(ord(c) << 1 for c in base.ljust(6))
            + bytes([0x60 | (0x80 if (c_bit or h_bit) else 0) | (int(ssid or 0) << 1) | (0x01 if last else 0)]))


def frame(ctl: int, info: bytes = b'', cmd: bool = True, src='MD1TST', dst='MD2TST', via=(), pid=True) -> bytes:
    calls = addr(dst, False, c_bit=cmd) + addr(src, not via, c_bit=not cmd)
    calls += b''.join(addr(v, i == len(via) - 1) for i, v in enumerate(via))
    return calls + bytes([ctl]) + (b'\xf0' if pid else b'') + info


SABM = frame(0x3F, pid=False)
I0 = frame(0x00, b'I zero')                             # n(s)=0 n(r)=0 p=0
I1 = frame(0x32, b'I poll ns1 nr1')                     # n(s)=1 n(r)=1 p=1
RR = frame(0x61, pid=False, cmd=False)                  # RR res n(r)=3 f=0
REJ = frame(0x29, pid=False, cmd=False)                 # REJ res n(r)=1 f=0
DISC = frame(0x53, pid=False)
UI = frame(0x03, b'hello', cmd=True)
VIA = frame(0x00, b'via digi', via=('MD9DW',))

LINES = {
    SABM: '[0L] MD1TST>MD2TST:(SABM cmd, p=1)',
    I0: '[0L] MD1TST>MD2TST:(I cmd, n(s)=0, n(r)=0, p=0, pid=0xf0)I zero',
    I1: '[0L] MD1TST>MD2TST:(I cmd, n(s)=1, n(r)=1, p=1, pid=0xf0)I poll ns1 nr1',
    RR: '[0L] MD1TST>MD2TST:(RR res, n(r)=3, f=0)',
    REJ: '[0L] MD1TST>MD2TST:(REJ res, n(r)=1, f=0)',
    DISC: '[0L] MD1TST>MD2TST:(DISC cmd, p=1)',
    UI: '[0L] MD1TST>MD2TST:hello',
    VIA: '[0L] MD1TST>MD2TST,MD9DW:(I cmd, n(s)=0, n(r)=0, p=0, pid=0xf0)via digi',
}


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


class TestKeys(unittest.TestCase):
    def test_bytes_and_line_match(self):
        """ the key PoPT builds from its bytes matches the line Dire Wolf prints for them """
        for raw, line in LINES.items():
            with self.subTest(line=line):
                parsed = parse_line(line)
                self.assertEqual(parsed[:2], ('tx', 0))
                self.assertTrue(key_from_bytes(raw).matches(parsed[2]), (key_from_bytes(raw), parsed[2]))

    def test_different_frames_do_not_match(self):
        keys = [parse_line(line)[2] for line in LINES.values()]
        own = [key_from_bytes(raw) for raw in LINES]
        for i, k in enumerate(own):
            for j, line_key in enumerate(keys):
                if i != j:
                    self.assertFalse(k.matches(line_key), (k, line_key))

    def test_other_lines(self):
        self.assertEqual(parse_line('PTT 0 = 1'), ('ptt', 0, True))
        self.assertEqual(parse_line('PTT 1 = 0'), ('ptt', 1, False))
        self.assertIsNone(parse_line('[0H] MD1TST>MD2TST,MD9DW*:(I cmd, n(s)=0, n(r)=0, p=0, pid=0xf0)x'))
        self.assertIsNone(parse_line('[0.3] MD1TST>MD2TST:hello'))           # received, not sent
        self.assertIsNone(parse_line('KISS protocol set TXDELAY = 30 (*10mS units = 300 mS), chan 0'))
        self.assertIsNone(parse_line(''))

    def test_ssid_and_short_frames(self):
        raw = frame(0x00, b'x', src='MD1TST-7', dst='MD2TST-15')
        self.assertEqual(key_from_bytes(raw)[:2], ('MD1TST-7', 'MD2TST-15'))
        self.assertIsNone(key_from_bytes(b'\x00' * 10))
        self.assertIsNone(key_from_bytes(addr('A', False) + addr('B', False)))    # no end of address field

    def test_modulo_128(self):
        raw = addr('MD2TST', False, c_bit=True) + addr('MD1TST', True) + bytes([100 << 1, (90 << 1) | 1, 0xF0])
        key = key_from_bytes(raw, modulo=128)
        self.assertEqual((key.ftype, key.ns, key.nr, key.pf), ('I', 100, 90, 1))
        line = parse_line('[0L] MD1TST>MD2TST:(I cmd, n(s)=100, n(r)=90, p=1, pid=0xf0)')
        self.assertTrue(key.matches(line[2]))


class TestTracker(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.tc = TxConfirm(channel=0, name='t', clock=self.clock)

    def feed(self, line, dt=0.0):
        self.clock.t += dt
        self.tc.feed(line, self.clock.t)

    def test_one_burst(self):
        """ measured: frames 1 and 2 go into one transmission, PTT off is the end of both """
        for fid, raw in ((1, I0), (2, I1)):
            self.assertTrue(self.tc.expect(fid, raw, airtime_s=1.0))
        self.feed('PTT 0 = 1', 0.5)
        self.feed(LINES[I0], 0.01)
        self.feed(LINES[I1], 0.001)
        self.assertEqual(self.tc.pop_confirms(), [])                    # on air, not yet ended
        self.feed('PTT 0 = 0', 2.2)
        t_end = self.clock.t
        self.assertEqual(self.tc.pop_confirms(), [(1, t_end, SOURCE_PTT), (2, t_end, SOURCE_PTT)])
        self.assertEqual(self.tc.pending(), 0)

    def test_two_bursts(self):
        for fid, raw in ((1, SABM), (2, I0)):
            self.tc.expect(fid, raw)
        self.feed('PTT 0 = 1')
        self.feed(LINES[SABM])
        self.feed('PTT 0 = 0', 0.5)
        first = self.tc.pop_confirms()
        self.feed('PTT 0 = 1', 0.0)
        self.feed(LINES[I0])
        self.feed('PTT 0 = 0', 0.7)
        self.assertEqual([c.frame_id for c in first], [1])
        second = self.tc.pop_confirms()
        self.assertEqual([(c.frame_id, c.source) for c in second], [(2, SOURCE_PTT)])
        self.assertGreater(second[0].t_end, first[0].t_end)

    def test_foreign_lines_ignored(self):
        """ frames of another KISS client, Dire Wolf's own digipeats, other channel: not ours """
        self.tc.expect(1, I0)
        self.feed('PTT 0 = 1')
        self.feed('[0L] MD5XYZ>MD6XYZ:beacon text')
        self.feed('[0H] MD1TST>MD2TST,MD9DW*:(I cmd, n(s)=0, n(r)=0, p=0, pid=0xf0)I zero')
        self.feed('[1L] MD1TST>MD2TST:(I cmd, n(s)=0, n(r)=0, p=0, pid=0xf0)I zero')
        self.feed(LINES[I0])
        self.feed('PTT 1 = 0')
        self.assertEqual(self.tc.pop_confirms(), [])
        self.feed('PTT 0 = 0', 1.0)
        self.assertEqual([c.source for c in self.tc.pop_confirms()], [SOURCE_PTT])
        self.assertEqual(self.tc.stats['foreign'], 1)            # only the beacon: [0H] and [1L] never count

    def test_same_frame_twice_is_two_confirmations(self):
        """ a repeated frame is a new write: each one is confirmed on its own (Karn stays with the caller) """
        self.tc.expect('a', RR)
        self.tc.expect('b', RR)
        self.feed('PTT 0 = 1')
        self.feed(LINES[RR])
        self.feed('PTT 0 = 0', 0.4)
        self.assertEqual([c.frame_id for c in self.tc.pop_confirms()], ['a'])
        self.feed('PTT 0 = 1')
        self.feed(LINES[RR])
        self.feed('PTT 0 = 0', 0.4)
        self.assertEqual([c.frame_id for c in self.tc.pop_confirms()], ['b'])

    def test_out_of_order_is_never_guessed(self):
        """ a waiting frame that is overtaken gets no confirmation (today's T1), the others go on """
        self.tc.expect(1, I0)
        self.tc.expect(2, I1)
        self.feed('PTT 0 = 1')
        self.feed(LINES[I1])
        self.feed('PTT 0 = 0', 1.0)
        self.assertEqual([(c.frame_id, c.source) for c in self.tc.pop_confirms()],
                         [(1, SOURCE_NONE), (2, SOURCE_PTT)])

    def test_time_limit(self):
        """ no line comes (Dire Wolf without -d o, lines lost): SOURCE_NONE after the limit, never hang """
        self.tc.expect(1, I0, airtime_s=1.0)
        self.clock.t += 6.9
        self.assertEqual(self.tc.pop_confirms(), [])
        self.clock.t += 0.2
        self.assertEqual(self.tc.pop_confirms(), [(1, None, SOURCE_NONE)])

    def test_limit_grows_with_the_frames_before(self):
        for fid in range(1, 5):
            self.tc.expect(fid, I0, airtime_s=1.5)
        self.clock.t += 8.5
        self.assertEqual([c.frame_id for c in self.tc.pop_confirms()], [1])
        self.clock.t += 3.0
        self.assertEqual([c.frame_id for c in self.tc.pop_confirms()], [2])

    def test_switches_off_after_failures_and_reset(self):
        with self.assertLogs(level='INFO') as logs:
            for fid in range(1, 5):
                self.tc.expect(fid, I0)
            self.clock.t += 60
            out = self.tc.pop_confirms()
        self.assertEqual([c.source for c in out], [SOURCE_NONE] * 4)
        self.assertFalse(self.tc.enabled)
        self.assertIn('off until the port restarts', '\n'.join(logs.output))
        self.assertFalse(self.tc.expect(5, I0))                         # caller: today's behaviour
        self.tc.reset()
        self.assertTrue(self.tc.enabled)
        self.assertTrue(self.tc.expect(6, I0))

    def test_success_resets_the_failure_count(self):
        for _ in range(3):
            self.tc.expect('lost', I0)
            self.clock.t += 60
            self.tc.pop_confirms()
            if not self.tc.enabled:
                break
            self.tc.expect('ok', I0)
            self.feed('PTT 0 = 1')
            self.feed(LINES[I0])
            self.feed('PTT 0 = 0')
            self.tc.pop_confirms()
        self.assertTrue(self.tc.enabled)

    def test_line_without_ptt_waits_for_the_limit(self):
        self.tc.expect(1, I0)
        self.feed(LINES[I0])
        self.clock.t += 10
        self.assertEqual([c.source for c in self.tc.pop_confirms()], [SOURCE_NONE])

    def test_undecodable_frame(self):
        self.assertFalse(self.tc.expect(1, b'short'))
        self.assertEqual(self.tc.pending(), 0)


class TestAttach(unittest.TestCase):
    def test_listener_per_instance(self):
        class Mgr:
            def __init__(self):
                self.cbs = []

            def add_log_listener(self, cb):
                self.cbs.append(cb)

            def remove_log_listener(self, cb):
                self.cbs.remove(cb)
        mgr = Mgr()
        tc = TxConfirm()
        detach = attach(mgr, 'dw1', tc)
        tc.expect(1, I0)
        for line in ('PTT 0 = 1', LINES[I0]):
            mgr.cbs[0]('dw1', line)
        mgr.cbs[0]('dw2', 'PTT 0 = 0')                  # another instance
        self.assertEqual(tc.pop_confirms(), [])
        mgr.cbs[0]('dw1', 'PTT 0 = 0')
        self.assertEqual([c.source for c in tc.pop_confirms()], [SOURCE_PTT])
        detach()
        self.assertEqual(mgr.cbs, [])


if __name__ == '__main__':
    unittest.main()
