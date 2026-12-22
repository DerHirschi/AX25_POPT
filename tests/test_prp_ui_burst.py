"""
PRIO 76 U1: burst planner for PRP over UI (prp/prp_ui/burst.py). Channel quiet, burst size, gap between
bursts, frames per minute, hard limits above any setting, fail closed.
"""
import unittest
from unittest import mock

from prp.prp_ui import burst
from prp.prp_ui.burst import BurstPlanner, limits


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


class LimitsTest(unittest.TestCase):
    def test_modes(self):
        self.assertEqual(limits()['mode'], 'normal')
        self.assertEqual(limits({'mode': 'passive'})['quiet_s'], 30.0)
        self.assertEqual(limits({'mode': 'aggressive'})['burst'], 7)
        self.assertEqual(limits({'mode': 'unbekannt'})['mode'], 'normal')

    def test_settings_within_hard_limits(self):
        lim = limits({'mode': 'aggressive', 'quiet_s': 0, 'burst': 50, 'per_min': 500})
        self.assertEqual((lim['quiet_s'], lim['burst'], lim['per_min']),
                         (burst.HARD_QUIET_MIN_S, burst.HARD_BURST_MAX, burst.HARD_PER_MIN_MAX))
        lim = limits({'quiet_s': 60, 'burst': 0, 'per_min': -3})
        self.assertEqual((lim['quiet_s'], lim['burst'], lim['per_min']), (60.0, 1, 1))
        self.assertEqual(limits({'burst': 'x', 'quiet_s': None})['burst'], 4)
        self.assertEqual(limits('kaputt')['mode'], 'normal')


class PlannerTest(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.quiet = 100.0
        self.sent = []

    def _planner(self, cfg=None, **kw):
        return BurstPlanner(lambda: self.quiet, self.sent.append, cfg=cfg or {'mode': 'normal'}, clock=self.clock,
                            name='T', **kw)

    def test_waits_for_quiet_channel(self):
        p = self._planner()
        p.put('a')
        self.quiet = 9.9
        self.assertEqual(p.tick(), 0)
        self.quiet = 10.0
        self.assertEqual(p.tick(), 1)
        self.assertEqual(self.sent, ['a'])

    def test_burst_size_and_gap(self):
        p = self._planner()
        for i in range(10):
            p.put(i)
        self.assertEqual(p.tick(), 4)
        self.clock.now += 9.9
        self.assertEqual(p.tick(), 0)          # our own frames do not count: the gap does
        self.clock.now += 0.1
        self.assertEqual(p.tick(), 4)
        self.assertEqual(self.sent, list(range(8)))

    def test_gap_counts_from_estimated_end(self):
        p = self._planner(airtime=lambda item: 1.0)
        for i in range(8):
            p.put(i)
        p.tick()
        self.clock.now += 13.9                 # 4 frames x 1 s + 10 s quiet
        self.assertEqual(p.tick(), 0)
        self.clock.now += 0.1
        self.assertEqual(p.tick(), 4)

    def test_frames_per_minute(self):
        p = self._planner({'mode': 'aggressive', 'quiet_s': 3, 'per_min': 10})
        for i in range(30):
            p.put(i)
        total = 0
        for _ in range(10):
            total += p.tick()
            self.clock.now += 3
        self.assertEqual(total, 10)             # 30 s: at most 10
        self.clock.now += 31
        self.assertEqual(p.tick(), 7)

    def test_prio_first(self):
        p = self._planner()
        p.put('daten')
        p.put('ack', prio=True)
        p.tick()
        self.assertEqual(self.sent, ['ack', 'daten'])

    def test_queue_full_refused(self):
        p = self._planner()
        for i in range(burst.QUEUE_MAX):
            self.assertTrue(p.put(i))
        self.assertFalse(p.put('zuviel'))
        self.assertEqual(p.waiting, burst.QUEUE_MAX)

    def test_quiet_error_does_not_send(self):
        def broken():
            raise OSError('port')
        p = BurstPlanner(broken, self.sent.append, clock=self.clock, name='T')
        p.put('a')
        with mock.patch.object(burst, 'log_throttled') as log:
            self.assertEqual(p.tick(), 0)
        self.assertEqual(log.call_count, 1)
        self.assertEqual(self.sent, [])

    def test_send_error_drops_frame_and_goes_on(self):
        out = []

        def send(item):
            if item == 'b':
                raise OSError('tx')
            out.append(item)
        p = BurstPlanner(lambda: 100.0, send, clock=self.clock, name='T')
        for item in 'abc':
            p.put(item)
        with mock.patch.object(burst, 'log_throttled') as log:
            self.assertEqual(p.tick(), 2)
        self.assertEqual((out, log.call_count, p.waiting), (['a', 'c'], 1, 0))

    def test_airtime_error_makes_gap_longer(self):
        def broken(item):
            raise ValueError
        p = self._planner(airtime=broken)
        for i in range(8):
            p.put(i)
        with mock.patch.object(burst, 'log_throttled'):
            p.tick()
        self.clock.now += 10.0
        self.assertEqual(p.tick(), 0)

    def test_set_cfg(self):
        p = self._planner()
        p.set_cfg({'mode': 'passive'})
        self.assertEqual(p.limits['quiet_s'], 30.0)


if __name__ == '__main__':
    unittest.main()
