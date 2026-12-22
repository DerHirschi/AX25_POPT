"""
R41 TX confirmation against a real Dire Wolf (integration test, ws/ws2 via suite.sh; skipped without Dire Wolf/ALSA).
Two instances on the simulated radio channel of tests/direwolf_live.py (real sending time, audio held back like a
sound card). Station A sends over KISS, its '-d o' lines feed the tracker; the end of sending it reports must lie
just before the moment station B has decoded the frame (B decodes at the end of the frame).
"""
import time
import unittest

from core.ext_process.tx_confirm import TxConfirm, SOURCE_PTT
from tests.direwolf_live import DireWolfNet, HAS_AIR, NO_AIR
from tests.test_direwolf_live_net import KissClient, ui_frame
from tests.test_tx_confirm import frame, addr

FAST_ACCESS = b'\xc0\x01\x1e\xc0\xc0\x02\xff\xc0\xc0\x03\x00\xc0\xc0\x04\x02\xc0'   # TXD 300 ms, P 255, slot 0


@unittest.skipUnless(HAS_AIR, NO_AIR)
class TestTxConfirmDireWolf(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.net = DireWolfNet(calls=('MD1DW', 'MD2DW'), extra_args=('-d', 'o'))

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


if __name__ == '__main__':
    unittest.main()
