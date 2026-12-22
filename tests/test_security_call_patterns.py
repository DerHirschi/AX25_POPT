"""
R41 S6: wildcards in the call block list per port (core/security/calls.py over core/call_pattern.py).
Exact entries stay a dict lookup, patterns are precompiled, a pattern never hits an own call.
Example calls only MD<n>xxx; ports 0/1.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)

import time
import unittest
from unittest import mock

from core.security.calls import CallBlockList, IGNORE, REJECT, MAX_PATTERNS, REBUILD_SEC, norm_call


class Clock:
    def __init__(self, now=1_800_000_000.0):
        self.now = now

    def __call__(self):
        return self.now

    def add(self, sec):
        self.now += sec


class Env(unittest.TestCase):
    def setUp(self):
        self.cfg = {}
        self.clock = Clock()
        self.own = ['MD1OWN', 'MD1OWN-7', 'MD9NOD-2']
        self.own_reads = 0

        def own():
            self.own_reads += 1
            return list(self.own)

        def cfg_set(new):
            self.cfg = new

        self.calls = CallBlockList(lambda: self.cfg, cfg_set, port_ids=lambda: [0, 1], clock=self.clock,
                                   own_calls=own)


class TestPatterns(Env):
    def test_norm_call_keeps_patterns(self):
        self.assertEqual(norm_call('md1abc-7'), 'MD1ABC')
        self.assertEqual(norm_call('md*'), 'MD*')
        self.assertEqual(norm_call('*-15'), '*-15')
        self.assertEqual(norm_call('*'), '')                   # only wildcards: refused
        self.assertEqual(norm_call('MD1[A]*'), '')             # other characters: refused

    def test_pattern_blocks_and_returns_the_entry(self):
        self.assertEqual(self.calls.block('MD2*', REJECT, [0]), [0])
        self.assertEqual(self.calls.match(0, 'MD2ABC-3'), (REJECT, 'MD2*'))
        self.assertEqual(self.calls.state(0, 'MD2ABC'), REJECT)
        self.assertEqual(self.calls.state(1, 'MD2ABC'), 0)     # other port
        self.assertEqual(self.calls.state(0, 'MD3ABC'), 0)

    def test_ssid_pattern(self):
        self.calls.block('*-15', IGNORE, [0])
        self.assertEqual(self.calls.match(0, 'MD2ABC-15'), (IGNORE, '*-15'))
        self.assertEqual(self.calls.state(0, 'MD2ABC-14'), 0)
        self.assertEqual(self.calls.state(0, 'MD2ABC'), 0)

    def test_exact_entry_wins(self):
        self.calls.block('MD2*', REJECT, [0])
        self.calls.block('MD2ABC', IGNORE, [0])
        self.assertEqual(self.calls.match(0, 'MD2ABC-1'), (IGNORE, 'MD2ABC'))
        self.assertEqual(self.calls.match(0, 'MD2XYZ'), (REJECT, 'MD2*'))

    def test_most_specific_pattern_wins(self):
        self.calls.block('MD*', IGNORE, [0])
        self.calls.block('MD2A*', REJECT, [0])
        self.assertEqual(self.calls.match(0, 'MD2ABC'), (REJECT, 'MD2A*'))
        self.assertEqual(self.calls.match(0, 'MD3ABC'), (IGNORE, 'MD*'))

    def test_own_calls_never_hit_by_a_pattern(self):
        """ Auflage: 'MD*' must not lock out the sysop (every SSID of an own base call) or the node """
        self.calls.block('MD*', REJECT, [0])
        for call in ('MD1OWN', 'MD1OWN-3', 'MD1OWN-15', 'MD9NOD', 'MD9NOD-2'):
            self.assertEqual(self.calls.match(0, call), (0, ''), call)
        self.assertEqual(self.calls.state(0, 'MD5ABC'), REJECT)

    def test_counter_check_own_calls_without_protection(self):
        """ Gegenprobe: without own calls the same pattern does hit them, so the protection above is real """
        self.own = []
        self.calls.block('MD*', REJECT, [0])
        self.assertEqual(self.calls.state(0, 'MD1OWN-3'), REJECT)

    def test_exact_entry_of_an_own_call_still_hits(self):
        self.calls.block('MD1OWN', IGNORE, [0])
        self.assertEqual(self.calls.match(0, 'MD1OWN-7'), (IGNORE, 'MD1OWN'))

    def test_own_calls_unknown_patterns_hit_nothing(self):
        def broken():
            raise RuntimeError('boom')
        calls = CallBlockList(lambda: {0: {'MD*': REJECT, 'MD2ABC': IGNORE}}, lambda c: None, clock=self.clock,
                              own_calls=broken)
        with mock.patch('core.security.calls.log_throttled') as log:    # own mock: the global throttle stays
            self.assertEqual(calls.state(0, 'MD5ABC'), 0)      # pattern: nothing (own calls unknown)
        self.assertTrue(log.called)
        self.assertEqual(calls.state(0, 'MD2ABC'), IGNORE)     # exact entries: as before

    def test_new_own_call_is_protected_after_rebuild(self):
        self.calls.block('MD*', REJECT, [0])
        self.assertEqual(self.calls.state(0, 'MD4NEW'), REJECT)
        self.own.append('MD4NEW-1')
        self.clock.add(REBUILD_SEC + 1)
        self.assertEqual(self.calls.state(0, 'MD4NEW'), 0)

    def test_pattern_from_outside_is_seen(self):
        """ changes not made here (config import, PRP) count after REBUILD_SEC """
        self.calls.state(0, 'MD2ABC')
        self.cfg = {0: {'MD2*': REJECT}}
        self.clock.add(REBUILD_SEC + 1)
        self.assertEqual(self.calls.state(0, 'MD2ABC'), REJECT)

    def test_invalid_pattern_in_cfg_hits_nothing(self):
        self.cfg = {0: {'*': REJECT, '?*': REJECT, 'MD2ABC': IGNORE}}
        self.assertEqual(self.calls.state(0, 'MD5ABC'), 0)
        self.assertEqual(self.calls.state(0, 'MD2ABC'), IGNORE)

    def test_block_refuses_bad_patterns(self):
        for bad in ('*', '?*', '*-*', 'MD1ABCDEFGH*', 'MD-1-2*', 'MD1Ä*'):
            self.assertEqual(self.calls.block(bad, REJECT, [0]), [], bad)
        self.assertEqual(self.cfg, {})

    def test_at_most_max_patterns_per_port(self):
        for i in range(MAX_PATTERNS):
            self.assertEqual(self.calls.block(f'MD{i:03d}*', IGNORE, [0]), [0])
        self.assertEqual(self.calls.block('MDX*', IGNORE, [0]), [])            # full
        self.assertEqual(self.calls.block('MD000*', REJECT, [0]), [0])         # change of an existing one: ok
        self.assertEqual(self.calls.block('MD2ABC', IGNORE, [0]), [0])         # exact entries: no limit

    def test_unblock_pattern(self):
        self.calls.block('MD2*', REJECT, [0, 1])
        self.assertEqual(self.calls.unblock('md2*', 'all'), [0, 1])
        self.assertEqual(self.calls.state(0, 'MD2ABC'), 0)

    def test_hit_counts_on_the_pattern(self):
        self.calls.block('MD2*', REJECT, [0])
        self.calls.hit(0, 'MD2ABC', '203.0.113.7', entry='MD2*')
        ent = [e for e in self.calls.list() if e['call'] == 'MD2*'][0]
        self.assertEqual(ent['hits'], 1)

    def test_long_or_odd_input_never_matches(self):
        self.calls.block('MD*', REJECT, [0])
        for call in ('MD' + 'A' * 50, None, '', 123):
            self.assertEqual(self.calls.state(0, call), 0, repr(call))

    def test_broken_list_never_raises(self):
        calls = CallBlockList(lambda: {0: None}, lambda c: None, clock=self.clock, own_calls=lambda: [])
        with mock.patch('core.security.calls.log_throttled') as log:    # own mock: the global throttle stays
            self.assertEqual(calls.match(0, 'MD2ABC'), (0, ''))
        self.assertTrue(log.called)


class TestApi(unittest.TestCase):
    def test_null_and_api(self):
        from core.security.api import NullSecurity
        self.assertEqual(NullSecurity().call_match(0, 'MD2ABC'), (0, ''))


class TestSpeed(Env):
    def test_without_patterns_no_rebuild_work_per_frame(self):
        """ no pattern on the port: exact lookup, the own-call providers are read at most once per REBUILD_SEC """
        self.cfg = {0: {f'MD{i:03d}X': IGNORE for i in range(500)}}
        for _ in range(5000):
            self.calls.state(0, 'MD2ABC')
        self.assertLessEqual(self.own_reads, 1)

    def test_many_patterns_bad_case_fast(self):
        for i in range(MAX_PATTERNS - 1):
            self.calls.block(f'*?*?{i:03d}*', IGNORE, [0])
        self.calls.block('*?*?*?*?*?', IGNORE, [0])
        start = time.monotonic()
        for i in range(2000):
            self.calls.state(0, f'MD{i % 100}XYZ-{i % 16}')
        self.assertLess(time.monotonic() - start, 5.0)


if __name__ == '__main__':
    unittest.main()
