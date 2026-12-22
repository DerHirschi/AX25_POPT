"""
R41 TX confirmation against a real Dire Wolf (integration test, ws/ws2 via suite.sh; skipped without Dire Wolf/ALSA).
Two instances on the simulated radio channel of tests/direwolf_live.py (real sending time, audio held back like a
sound card). Station A sends over KISS, its '-d o' lines feed the tracker; the end of sending it reports must lie
just before the moment station B has decoded the frame (B decodes at the end of the frame).
"""
import time
import unittest

from core.ext_process.direwolf import DW_TX_CONFIRM_ARGS
from core.ext_process.tx_confirm import TxConfirm, SOURCE_PTT
from tests.direwolf_live import DireWolfNet, HAS_AIR, NO_AIR
from tests.test_direwolf_live_net import KissClient, ui_frame
from tests.test_tx_confirm import frame, addr

FAST_ACCESS = b'\xc0\x01\x1e\xc0\xc0\x02\xff\xc0\xc0\x03\x00\xc0\xc0\x04\x02\xc0'   # TXD 300 ms, P 255, slot 0


@unittest.skipUnless(HAS_AIR, NO_AIR)
class TestTxConfirmDireWolf(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.net = DireWolfNet(calls=('MD1DW', 'MD2DW'), extra_args=tuple(DW_TX_CONFIRM_ARGS))

    @classmethod
    def tearDownClass(cls):
        cls.net.close()

    def setUp(self):
        self.a = KissClient(self.net.dw[0].kiss_port)
        self.b = KissClient(self.net.dw[1].kiss_port)
        self.addCleanup(self.a.close)
        self.addCleanup(self.b.close)
        self.a.sock.sendall(FAST_ACCESS)
        self.tc = TxConfirm(channel=0, name='A')
        self.mark = self.net.dw[0].mark()

    def feed_a(self):
        dw = self.net.dw[0]
        lines, times = dw.snapshot(), list(dw.times)
        for line, t in zip(lines[self.mark:], times[self.mark:]):
            self.tc.feed(line, t)
        self.mark = len(lines)

    def wait_confirms(self, n, timeout=20.0):
        got, end = [], time.monotonic() + timeout
        while len(got) < n and time.monotonic() < end:
            self.feed_a()
            got += self.tc.pop_confirms()
            time.sleep(0.05)
        return got

    def test_burst_of_three(self):
        frames = [frame(0x00 | (i << 1), bytes([65 + i]) * 120) for i in range(3)]      # I frames n(s)=0..2
        for i, raw in enumerate(frames):
            self.assertTrue(self.tc.expect(i, raw, airtime_s=1.0))
            self.a.send(raw)
        got = self.wait_confirms(3)
        self.assertEqual([(c.frame_id, c.source) for c in got], [(0, SOURCE_PTT), (1, SOURCE_PTT), (2, SOURCE_PTT)],
                         (self.net.dw[0].snapshot()[-15:], self.net.stats))
        last_rx = self.b.wait(bytes([67]) * 120)
        # air stats in the message: 'short' above one per transmission = a gap in the audio (host too slow)
        self.assertTrue(last_rx, (self.net.dw[1].snapshot()[-10:], self.net.stats))
        # the burst that holds the last frame ends when B has it (decode a few ms after the last bit)
        self.assertLess(abs(last_rx[0][0] - got[-1].t_end), 0.15, (last_rx[0][0], got, self.net.stats))

    def test_connected_mode_frames(self):
        """ SABM, I, RR, DISC as PoPT sends them: each one matched, none mixed up """
        frames = [frame(0x3F, pid=False), frame(0x10, b'hello'), frame(0x41, pid=False, cmd=False),
                  frame(0x53, pid=False)]
        for i, raw in enumerate(frames):
            self.tc.expect(i, raw, airtime_s=0.5)
            self.a.send(raw)
        got = self.wait_confirms(4)
        self.assertEqual(sorted(c.frame_id for c in got), [0, 1, 2, 3])
        self.assertEqual({c.source for c in got}, {SOURCE_PTT}, self.net.dw[0].snapshot()[-15:])

    def test_busy_channel(self):
        """ B holds the channel ~10 s (5 UI frames of 250 bytes in one go); A's frames wait for it. Before the
            carrier hold (DCD lines of '-d o') they got 'none' after 5 s + 2x air time (AX25>DIREWOLF-7) """
        self.b.sock.sendall(FAST_ACCESS)
        for i in range(5):
            self.b.send(ui_frame('MD9TST', 'MD2DW', bytes([97 + i]) * 250))
        self.assertTrue(self.net.dw[1].wait_for('PTT 0 = 1', timeout=10), self.net.dw[1].snapshot()[-8:])
        time.sleep(0.5)
        frames = [frame(0x00 | (i << 1), bytes([75 + i]) * 40) for i in range(2)]
        for i, raw in enumerate(frames):
            self.assertTrue(self.tc.expect(i, raw, airtime_s=0.6))
            self.a.send(raw)
        got = self.wait_confirms(2, timeout=40)
        self.assertEqual([(c.frame_id, c.source) for c in got], [(0, SOURCE_PTT), (1, SOURCE_PTT)],
                         (self.tc.stats, self.net.dw[0].snapshot()[-15:]))
        self.assertGreater(self.tc.stats['ptt'], 0)
        self.assertTrue(any(line.startswith('DCD 0 = 1') for line in self.net.dw[0].snapshot()))

    def test_via_digi_path(self):
        raw = frame(0x00, b'path', via=('MD9DW',))
        self.assertEqual(raw[14:21], addr('MD9DW', True))
        self.tc.expect('v', raw, airtime_s=0.5)
        self.a.send(raw)
        got = self.wait_confirms(1)
        self.assertEqual([(c.frame_id, c.source) for c in got], [('v', SOURCE_PTT)], self.net.dw[0].snapshot()[-8:])

    def test_text_from_the_air_is_no_log_line(self):
        """ SECURITY>DIREWOLF-1: B sends APRS packets whose text is a PTT line or a frame line of A (status,
            position comment, object: Dire Wolf without '-q d' shows each as a line of its own). With
            DW_TX_CONFIRM_ARGS A shows only the raw packet line: nothing for the tracker, A's frame still waits """
        self.tc.expect(1, frame(0x00, b'I zero', src='MD1DW', dst='MD7XX'))
        self.b.sock.sendall(FAST_ACCESS)
        for text in (b'>PTT 0 = 0', b'!5230.00N/01320.00E-PTT 0 = 1', b';PTT 0 = 0*111111z5230.00N/01320.00E-x',
                     b'>[0L] MD1DW>MD7XX:(I cmd, n(s)=0, n(r)=0, p=0)', b'>PTT 0 = 0'):
            self.b.send(ui_frame('APRS', 'MD2DW', text))
        dw = self.net.dw[0]
        self.assertTrue(dw.wait_for('MD2DW>APRS:>PTT 0 = 0', timeout=30.0, n=2, since=self.mark), dw.snapshot()[-10:])
        time.sleep(0.5)                                 # a decoded line would follow its raw line at once
        lines = dw.snapshot()[self.mark:]
        self.feed_a()
        self.assertFalse([ln for ln in lines if ln.startswith(('PTT', '[0L]'))], lines)
        self.assertEqual((self.tc.stats['stray'], self.tc.is_waiting(1), self.tc.pop_confirms()), (0, True, []))


if __name__ == '__main__':
    unittest.main()
