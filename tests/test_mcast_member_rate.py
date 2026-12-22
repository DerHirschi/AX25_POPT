"""Rate limit per MCast member (decision A, KOORDINATION>MULTICAST-13, 22.12.): mcast_member_max_pps frames per
second and member (token bucket refilled with the rate, holds max(rate, 64): a full modulo 128 window passes,
DEV-Plan-Protokoll MUSS 1; monotonic clock, SOLL 1), excess dropped, reported once per call in 10 min
(security evidence 'mcast_member_rate' + monitor line), 0 = off. Before, a flooding member was multiplied to
all members of its channel.

Example values only: RFC 5737 addresses, UDP ports 10093+n, calls MD<n>xxx.
"""
import logging
import unittest
from types import SimpleNamespace
from unittest import mock

from log_capture import LogCapture
from mcast_fake import McastEnv, make_frame, mcast_cfg, IP_A, IP_B, IP_C


def members():
    return mcast_cfg(members={'MD1AAA': (IP_A, 10093), 'MD2BBB': (IP_B, 10094), 'MD3CCC': (IP_C, 10095)})


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


class TestMemberRate(McastEnv):
    def setUp(self):
        self.make_server(members())
        self.wake_all()
        self.clock = Clock()
        self.srv._member_rate._clock = self.clock
        self.srv._rate_report._clock = self.clock
        self.monitor = []
        self.srv._mcast_port_handler.api = SimpleNamespace(sysmsg_to_gui=self.monitor.append)

    def flood(self, n, call='MD1AAA', ip=IP_A, port=10093, ssid=0):
        for i in range(n):
            self.rx(make_frame(call, ip, port, ssid=ssid, payload=f'{call}{ssid}-{i}-{self.clock.now}'))

    def rate_reports(self):
        return [(a, kw) for a, kw in self.reports if a[2] == 'mcast_member_rate']

    def test_default_is_20_per_second(self):
        self.assertEqual(self.store.cfg['mcast_member_max_pps'], 20)
        self.assertEqual(self.srv._member_rate.rate, 20)

    def test_flooding_member_is_not_multiplied(self):
        """ 100 frames at once: the burst of 64 is forwarded (to 2 members each), not 100 x 2 """
        self.flood(100)
        self.assertEqual(len(self.port.tx), 128)

    def test_rate_refills_over_time(self):
        self.flood(100)
        self.assertEqual(len(self.port.tx), 128)
        self.clock.now += 0.5                       # 10 tokens back
        self.flood(30)
        self.assertEqual(len(self.port.tx), 148)

    def test_full_modulo_128_window_passes(self):
        """ MUSS 1: k = 63 frames in one block (parm_eax_maxframe max.) lose nothing """
        self.flood(63)
        self.assertEqual(len(self.port.tx), 126)
        self.assertEqual(self.rate_reports(), [])

    def test_sustained_load_is_cut_to_the_rate(self):
        """ after the burst: 40 frames/s for 10 s -> about 20/s forwarded """
        self.flood(64)
        sent_before = len(self.port.tx)
        for _ in range(10):
            self.clock.now += 1.0
            self.flood(40)
        forwarded = (len(self.port.tx) - sent_before) // 2
        self.assertEqual(forwarded, 200)

    def test_clock_stepping_back_does_not_drain(self):
        """ SOLL 1: monotonic clock by default; a step back of the clock must not cost tokens """
        from ax25.ax25_ports.mcast.limits import MemberRateLimiter
        import time
        self.assertIs(MemberRateLimiter()._clock, time.monotonic)
        self.flood(10)
        self.clock.now -= 3600
        self.flood(54)
        self.assertEqual(len(self.port.tx), 128)

    def test_normal_traffic_untouched(self):
        for _ in range(50):
            self.flood(10)
            self.clock.now += 1.0
        self.assertEqual(len(self.port.tx), 1000)

    def test_other_members_keep_their_own_budget(self):
        self.flood(100)
        self.flood(5, call='MD2BBB', ip=IP_B, port=10094)
        self.assertEqual([c for c, _a in self.port.tx].count('MD2BBB'), 10)

    def test_ssids_share_the_limit_of_the_member(self):
        for ssid in range(1, 6):
            self.flood(20, ssid=ssid)
        self.assertEqual(len(self.port.tx), 128)

    def test_reported_once_per_call_in_ten_minutes(self):
        with LogCapture() as cap:
            self.flood(100)
            self.clock.now += 1
            self.flood(100)
        reports = self.rate_reports()
        self.assertEqual(len(reports), 1)
        args, kw = reports[0]
        self.assertEqual((args[0], args[1]), ('mcast', IP_A))
        self.assertEqual((kw['call'], kw['limit']), ('MD1AAA', 20))
        self.assertEqual(kw['dropped'], 1)          # the first frame over the limit triggers the report
        self.assertEqual(len(self.monitor), 1)
        self.assertIn('MD1AAA', self.monitor[0])
        warnings = cap.messages(logging.WARNING)
        self.assertEqual(len(warnings), 1)
        self.assertFalse(any(IP_A in m for m in cap.messages(logging.DEBUG)))
        # after 10 min: next report with the frames dropped meanwhile
        self.clock.now += 601
        self.flood(100)
        self.assertEqual(len(self.rate_reports()), 2)
        self.assertGreater(self.rate_reports()[1][1]['dropped'], 100)

    def test_zero_is_off(self):
        self.store.cfg['mcast_member_max_pps'] = 0
        self.srv.reinit_mcast_cfgs()
        self.flood(100)
        self.assertEqual(len(self.port.tx), 200)
        self.assertEqual(self.rate_reports(), [])

    def test_value_from_config_after_reinit(self):
        self.store.cfg['mcast_member_max_pps'] = 5
        self.srv.reinit_mcast_cfgs()
        self.srv._member_rate._clock = self.clock
        self.flood(100)                             # burst stays 64
        self.clock.now += 1.0
        self.flood(100)                             # then 5/s
        self.assertEqual(len(self.port.tx), 138)

    def test_invalid_value_falls_back_to_default(self):
        self.store.cfg['mcast_member_max_pps'] = 'viel'
        self.srv.reinit_mcast_cfgs()
        self.assertEqual(self.srv._member_rate.rate, 20)

    def test_non_members_are_not_counted(self):
        """ notices to non-members have their own limits (welcome); the rate limiter keeps no entry for them """
        self.flood(30, call='MD7XYZ', ip=IP_C, port=10099)
        self.assertNotIn('MD7XYZ', self.srv._member_rate._buckets)

    def test_monitor_error_does_not_break_the_server(self):
        self.srv._mcast_port_handler.api = SimpleNamespace(sysmsg_to_gui=mock.Mock(side_effect=RuntimeError))
        self.flood(100)
        self.assertEqual(len(self.port.tx), 128)
        self.assertEqual(len(self.rate_reports()), 1)


class TestClocks(unittest.TestCase):
    """ DEV-Security SOLL (SECURITY>MULTICAST-8): no limiter of the server may stall when the wall clock steps back """

    def test_server_limiters_use_the_monotonic_clock(self):
        import time
        from ax25.ax25_ports.mcast.limits import WelcomeLimiter, MemberRateLimiter, PartnerCache
        self.assertIs(WelcomeLimiter()._clock, time.monotonic)
        self.assertIs(MemberRateLimiter()._clock, time.monotonic)
        self.assertIs(PartnerCache(lambda: ((), (), ()))._clock, time.monotonic)

    def test_welcome_cap_and_cooldown_survive_a_step_back(self):
        from ax25.ax25_ports.mcast.limits import WelcomeLimiter
        clock = Clock()
        lim = WelcomeLimiter(interval=600, max_per_min=3, clock=clock)
        for n in range(3):
            self.assertTrue(lim.allow(f'MD5X{n}', IP_A))
        self.assertFalse(lim.allow('MD5X9', IP_A))                 # cap reached
        clock.now -= 3600                                          # clock jumps back one hour
        self.assertTrue(lim.allow('MD5X9', IP_A))                  # cap not stuck for an hour
        self.assertTrue(lim.allow('MD5X0', IP_A))                  # cooldown not stuck either


class TestMemberRateUnit(unittest.TestCase):
    def test_memory_bounded(self):
        from ax25.ax25_ports.mcast.limits import MemberRateLimiter, MEMBER_RATE_MEMORY
        clock = Clock()
        lim = MemberRateLimiter(rate=1, clock=clock)
        for n in range(3 * MEMBER_RATE_MEMORY):
            lim.allow(f'MD5Z{n}')
            lim.allow(f'MD5Z{n}')
        self.assertLessEqual(len(lim._buckets), MEMBER_RATE_MEMORY)
        self.assertLessEqual(len(lim._dropped), MEMBER_RATE_MEMORY)

    def test_schema_max_equals_limits_max(self):
        from ax25.ax25_ports.mcast.limits import MEMBER_MAX_PPS_MAX
        from cfg.schema import mcast
        self.assertEqual(mcast.MEMBER_MAX_PPS_MAX, MEMBER_MAX_PPS_MAX)


if __name__ == '__main__':
    unittest.main()
