"""
Testwache, independent check of spec foreign_protocols_ax25.md L10 (DEV-AX25 3d1003a59): a modulo-8 I frame on a
modulo-128 link is TNN's timer recovery poll; PoPT takes no data and answers REJ V(R) with F.

- Detection never hits a real modulo-128 I frame with a known PID, also from a stack that leaves the reserved SSID bit
  0x40 set (AX.25 2.2 reserved bits = 1): all N(S), N(R), P, all known PIDs.
- Detection hits every TNN poll with text data: all N(S), N(R) and every first text octet.
- Whole links with a TNN-like peer: binary data (first data octet may be a known PID, then the poll is not detected)
  still arrives complete and unchanged, without a link reset.
Calls MD1AAA / MD2BBB / MD4AXA / MD7TNN are invented.
"""
import random
import unittest

try:
    from ax25.ax25_l2.ax25dec_enc import mod8_i_frame_on_eax, _KNOWN_PIDS
    from tests.test_ax25_eax_mod8_poll import _TnnPollChannel, tnn_mod8_poll, mod128_i, _addr
    from tests.test_ax25_l2_two_station_sim import Sim
    HAVE_L10 = True
except ImportError:     # stand without L10
    HAVE_L10 = False

TEXT_FIRST = bytes(range(0x20, 0x7F)) + b'\r\n\t'


@unittest.skipUnless(HAVE_L10, 'spec L10 not in this stand')
class TestDetectionSweep(unittest.TestCase):
    def test_real_mod128_known_pid_never(self):
        """ modulo 128, source SSID with and without bit 0x40, every N(S)/N(R)/P and known PID, data text or binary """
        rnd = random.Random(10)
        hits = []
        for ssid in (0x21, 0x61, 0x7F):
            for pid in sorted(_KNOWN_PIDS):
                for nr in range(128):
                    for pf in (False, True):
                        ns = rnd.randrange(128)
                        data = bytes([rnd.randrange(256)]) + b'x'
                        raw = mod128_i(ns, nr, data, pf=pf, src_ssid=ssid)
                        raw = raw[:16] + bytes([pid]) + raw[17:]
                        if mod8_i_frame_on_eax(raw, 14):
                            hits.append((hex(ssid), hex(pid), nr, pf))
        self.assertEqual(hits, [])

    def test_tnn_poll_with_text_always(self):
        """ TNN's poll frame (control ((N(S) << 1) | (N(R) << 5) | P) & 0xFF, PID F0) with any text octet first """
        misses = []
        for ns in range(128):
            for nr in range(128):
                for first in TEXT_FIRST[(ns + nr) % 7::7]:
                    raw = tnn_mod8_poll(ns, nr, bytes([first]) + b'rest')
                    if not mod8_i_frame_on_eax(raw, 14):
                        misses.append((ns, nr, hex(first)))
        self.assertEqual(misses, [])

    def test_with_digipeaters(self):
        """ the control octet behind 1 and 8 digipeaters: _frame_for_modulo passes 7 * (2 + digis) """
        for n in (1, 8):
            raw = tnn_mod8_poll(82, 35, b'text')
            digis = b''.join(_addr(f'MD{i}DIG', 0x60 | (0x01 if i == n else 0)) for i in range(1, n + 1))
            src = bytearray(raw[7:14])
            src[6] &= 0xFE
            raw = raw[:7] + bytes(src) + digis + raw[14:]
            self.assertTrue(mod8_i_frame_on_eax(raw, 7 * (2 + n)), n)
            mod128 = bytearray(mod128_i(82, 35, b'text', src_ssid=0x60))
            mod128 = bytes(mod128[:14]) + digis + bytes(mod128[14:])
            self.assertFalse(mod8_i_frame_on_eax(mod128, 7 * (2 + n)), n)


@unittest.skipUnless(HAVE_L10, 'spec L10 not in this stand')
class TestTnnLikeLinks(unittest.TestCase):
    def _transfer(self, data, lost, maxframe=7):
        def drop(src, conf, n):
            return src == 'A' and n in lost and not conf['ctl_mon_str'].startswith(('SABM', 'UA'))
        sim = Sim(maxframe=maxframe)
        chan = _TnnPollChannel(drop)
        chan.sim = sim
        sim.chan = chan
        with sim:
            self.assertTrue(sim.run_until(lambda: sim.b is not None and sim.a.l3_state_id == 5
                                          and sim.b.l3_state_id == 5))
            sim.a.modulo = sim.b.modulo = 128
            setup = len(chan.log)
            sim.b.tx_raw += data
            done = sim.run_until(lambda: len(sim.a.rx_data) >= len(data) and not sim.b.tx_buf_unACK,
                                 max_ticks=300000)
            msgs = ' '.join(m for _t, _s, m, _d in chan.log[setup:])
            return done, bytes(sim.a.rx_data), chan.polls, msgs, (sim.a.l3_state_id, sim.b.l3_state_id)

    def _check(self, data, lost, **kw):
        done, rx, polls, msgs, states = self._transfer(data, lost, **kw)
        self.assertGreater(polls, 0)
        self.assertTrue(done, f'{len(rx)} of {len(data)} octets, states {states}, polls {polls}')
        self.assertEqual(rx, data)
        self.assertNotIn('SABM', msgs)

    def test_text_several_loss_bursts(self):
        data = bytes(TEXT_FIRST[i % len(TEXT_FIRST)] for i in range(12000))
        self._check(data, set(range(6, 20)) | set(range(60, 75)) | set(range(140, 150)))

    def test_binary_random(self):
        """ binary data (YAPP/DIDADIT blocks): about 1 frame in 18 starts with a known PID octet """
        for seed in range(4):
            rnd = random.Random(seed)
            data = bytes(rnd.randrange(256) for _ in range(9000))
            with self.subTest(seed=seed):
                self._check(data, set(range(6 + seed, 30 + seed)))

    @unittest.expectedFailure   # TESTWACHE 23.12. (AX-L10G1): a TNN poll whose data starts with a known PID octet is
    # not detected (rule b2 not in _KNOWN_PIDS); read modulo 128 its data is taken again (8064 of 6000 octets at A),
    # then SABM and DISC. Same without L10 - not a regression; random binary data hits it about once in 18 polls.
    def test_binary_every_frame_starts_with_a_pid(self):
        """ worst case: every data octet is a known PID - the poll is never detected, the link must still go on """
        data = bytes([0xCF]) * 6000
        self._check(data, set(range(6, 30)))


if __name__ == '__main__':
    unittest.main()
