"""
Port group timing and health (PLAN_PROTOKOLL P8, idea.txt line 119 "Mesh-TNC", user decision P-12 a):
several remote KISS-TCP TNCs over WLAN on one channel. Measured per member: delay of copies and of own
echoes, copies/echoes AFTER the window (late: they went in as new frames). Suggestion for dedup_ms/echo_ms,
never applied by itself. Warnings: member down (port hook), silent, late copies/echoes.
Simulated WLAN latency 300/800 ms, TCP break and return; virtual clock, fixed random seed.
"""
import random
import unittest

from ax25.ax25_ports.port_group import (PortGroup, RX_NEW, RX_COPY, RX_ECHO, WARN_DOWN, WARN_SILENT,
                                        WARN_LATE_COPY, WARN_LATE_ECHO, SILENT_S, SILENT_MIN_FRAMES,
                                        TIMING_MIN_SAMPLES, LATE_MAX_S, SUGGEST_DEDUP_MAX_MS)


class Clock:
    def __init__(self, now=1000.0):
        self.now = now

    def __call__(self):
        return self.now


def warn_codes(group, port=None):
    return {(w['port'], w['code']) for w in group.snapshot()['warn'] if port is None or w['port'] == port}


class TestTiming(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.rng = random.Random(119)

    def group(self, **cfg):
        base = dict(primary=1, members=[1, 2, 3])
        base.update(cfg)
        return PortGroup(base, clock=self.clock)

    def air(self, g, n, delay_s, jitter_s=0.0, port_first=1, port_late=2, gap=3.0):
        """ n frames heard first on port_first, the copy on port_late delay_s (+ jitter) later """
        results = []
        for i in range(n):
            raw = b'frame-%d-%f' % (i, self.clock.now)
            results.append(g.rx_in(raw, port_first, call='MD2XYZ'))
            d = delay_s + self.rng.uniform(-jitter_s, jitter_s)
            self.clock.now += d
            results.append(g.rx_in(raw, port_late, call='MD2XYZ'))
            self.clock.now += gap
        return results

    def test_wlan_300ms_copies(self):
        g = self.group()
        res = self.air(g, 30, 0.3, jitter_s=0.05)
        self.assertEqual(res, [RX_NEW, RX_COPY] * 30)                 # filter behaviour as before
        m2 = g.timing()['members'][2]
        self.assertEqual(m2['copy_n'], 30)
        self.assertAlmostEqual(m2['copy_ms'], 300, delta=50)
        self.assertGreater(m2['jitter_ms'], 0)
        self.assertLessEqual(m2['jitter_ms'], 100)
        sug = g.timing()['suggest']
        # p95 <= 350 ms -> 350 * 1.5 + 200 = 725 -> 800 (100 ms steps)
        self.assertIn(sug['dedup_ms'], (700, 800))
        self.assertTrue(sug['differs'])
        self.assertEqual(g.cfg['dedup_ms'], 1500)                     # never applied by itself
        self.assertEqual(warn_codes(g, 2), set())

    def test_wlan_800ms_late_copies(self):
        """ window too short for the WLAN: the copies came as new frames (processed twice) """
        g = self.group(dedup_ms=500)
        res = self.air(g, 5, 0.8)
        self.assertEqual(res, [RX_NEW, RX_NEW] * 5)                   # as before: no change in filtering
        t = g.timing()
        self.assertEqual(t['members'][2]['late_copy'], 5)
        self.assertIn((2, WARN_LATE_COPY), warn_codes(g))
        self.assertGreaterEqual(t['suggest']['dedup_ms'], 1200)       # 800 * 1.2 + 200 = 1160 -> 1200
        self.assertGreaterEqual(t['suggest']['echo_ms'], t['suggest']['dedup_ms'])

    def test_repeat_on_same_member_is_no_late_copy(self):
        g = self.group(dedup_ms=500)
        g.rx_in(b'again', 1)
        self.clock.now += 2
        self.assertEqual(g.rx_in(b'again', 1), RX_NEW)                # the peer repeated it (T1)
        self.assertEqual(g.timing()['members'][1]['late_copy'], 0)

    def test_too_few_samples_no_suggestion(self):
        g = self.group()
        self.air(g, TIMING_MIN_SAMPLES - 1, 0.3)
        sug = g.timing()['suggest']
        self.assertEqual((sug['dedup_ms'], sug['echo_ms'], sug['differs']), (None, None, False))

    def test_echo_delay_and_suggestion(self):
        g = self.group()
        for i in range(25):
            raw = b'own-%d' % i
            self.assertTrue(g.tx_claim(1, raw, 1.0))                  # estimated end: +1.0 + guard 0.15
            self.clock.now += 1.3
            self.assertEqual(g.rx_in(raw, 2), RX_ECHO)
            self.clock.now += 5
        t = g.timing()
        self.assertAlmostEqual(t['members'][2]['echo_p95_ms'], 150, delta=5)
        # 150 * 1.5 + 500 = 725 -> 800, but echo_ms >= dedup_ms (1500)
        self.assertEqual(t['suggest']['echo_ms'], 1500)
        self.assertTrue(t['suggest']['differs'])                      # default echo_ms 4000

    def test_late_echo(self):
        g = self.group(dedup_ms=200, echo_ms=300)
        self.assertTrue(g.tx_claim(1, b'own', 1.0))
        self.clock.now += 1.15 + 2.0                                  # 2 s after the estimated end
        self.assertEqual(g.rx_in(b'own', 3), RX_NEW)                  # as before: taken as received
        t = g.timing()
        self.assertEqual(t['members'][3]['late_echo'], 1)
        self.assertIn((3, WARN_LATE_ECHO), warn_codes(g))
        self.assertGreaterEqual(t['suggest']['echo_ms'], 2900)        # 2000 * 1.2 + 500

    def test_silent_member(self):
        """ WLAN of member 3 dead: it hears nothing while the others do (only_here would fall to 0) """
        g = self.group()
        self.air(g, SILENT_MIN_FRAMES, 0.3, gap=60)
        self.assertGreaterEqual(self.clock.now - 1000.0, SILENT_S)
        self.assertIn((3, WARN_SILENT), warn_codes(g))
        self.assertNotIn((2, WARN_SILENT), warn_codes(g))
        g.rx_in(b'back', 3)
        self.assertNotIn((3, WARN_SILENT), warn_codes(g))

    def test_silent_needs_traffic(self):
        g = self.group()
        self.air(g, 3, 0.3)
        self.clock.now += SILENT_S * 4                                # quiet channel: nobody is silent
        self.assertEqual(warn_codes(g), set())

    def test_tcp_break_and_return(self):
        g = self.group()
        g.set_member_up(2, True)
        self.air(g, 3, 0.3)
        g.set_member_up(2, False)                                     # KISS-TCP socket lost
        self.assertIn((2, WARN_DOWN), warn_codes(g))
        res = [g.rx_in(b'while-down-%d' % i, 1) for i in range(3)]
        self.assertEqual(res, [RX_NEW] * 3)
        g.set_member_up(2, True)                                      # reconnected
        self.assertNotIn((2, WARN_DOWN), warn_codes(g))
        self.assertEqual(self.air(g, 2, 0.3), [RX_NEW, RX_COPY] * 2)
        self.assertEqual(g.timing()['members'][2]['down_n'], 1)
        g.set_member_up(9, False)                                     # not a member: ignored

    def test_reset_counters(self):
        g = self.group(dedup_ms=500)
        g.set_member_up(2, False)
        self.air(g, 3, 0.8)
        g.reset_counters()
        t = g.timing()
        self.assertEqual((t['members'][2]['late_copy'], t['members'][2]['copy_n']), (0, 0))
        self.assertEqual(warn_codes(g), {(2, WARN_DOWN)})            # link state is no counter

    # ---- review R19e P-S1: L2 repetitions (T1) are no late copies
    def test_t1_repetition_heard_by_both_is_no_late_copy(self):
        """ member 2 missed the frame and hears only the repetition of the sender (T1 = 3 s); member 1
            hears the repetition too: no late copy, the suggestion stays untouched """
        g = self.group()
        for i in range(5):
            raw = b'i-frame-%d' % i
            self.assertEqual(g.rx_in(raw, 1), RX_NEW)
            self.clock.now += 3.0                                     # T1, no answer: repeated
            self.assertEqual(g.rx_in(raw, 2), RX_NEW)                 # member 2 hears it first now
            self.clock.now += 0.3
            self.assertEqual(g.rx_in(raw, 1), RX_COPY)                # member 1 hears the repetition too
            self.clock.now += 10
        t = g.timing()
        self.assertEqual((t['members'][2]['late_copy'], t['members'][2]['repeat']), (0, 5))
        self.assertNotIn((2, WARN_LATE_COPY), warn_codes(g))
        self.assertEqual((t['suggest']['dedup_ms'], t['suggest']['differs']), (None, False))

    def test_long_t1_repetition_heard_only_once(self):
        """ member 1 does not hear the repetition: later than LATE_MAX_S it is no late copy either """
        g = self.group()
        g.rx_in(b'i-frame', 1)
        self.clock.now += LATE_MAX_S + 1
        self.assertEqual(g.rx_in(b'i-frame', 2), RX_NEW)
        self.clock.now += 10
        t = g.timing()
        self.assertEqual((t['members'][2]['late_copy'], t['members'][2]['repeat']), (0, 1))
        self.assertIsNone(t['suggest']['dedup_ms'])

    def test_repetition_heard_first_by_the_old_member(self):
        g = self.group()
        g.rx_in(b'i-frame', 1)
        self.clock.now += 3.0
        self.assertEqual(g.rx_in(b'i-frame', 1), RX_NEW)              # repetition, same member: nothing
        self.clock.now += 0.3
        self.assertEqual(g.rx_in(b'i-frame', 2), RX_COPY)
        self.assertEqual(g.timing()['members'][2]['late_copy'], 0)

    def test_suggestion_capped(self):
        """ real late copies of 4 s (no repetition): suggestion capped, flagged """
        g = self.group()
        self.air(g, 3, 4.0, gap=10)
        t = g.timing()
        self.assertEqual(t['members'][2]['late_copy'], 3)
        self.assertEqual(t['suggest']['dedup_ms'], SUGGEST_DEDUP_MAX_MS)
        self.assertTrue(t['suggest']['capped'])
        self.assertLessEqual(t['suggest']['echo_ms'], 8000)

    def test_new_member_after_update_cfg(self):
        g = PortGroup(dict(primary=1, members=[1, 2]), clock=self.clock)
        g.update_cfg(dict(primary=1, members=[1, 2, 4]))
        self.assertIn(4, g.timing()['members'])


if __name__ == '__main__':
    unittest.main()
