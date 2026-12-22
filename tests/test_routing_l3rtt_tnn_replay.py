"""
L3RTT against TNN 1.79: constants backed by the S1 capture (22.12.2026, 4 h of a PoPT test instance on a TNN test
node, AXIP). Fixture: tests/data/l3_replay/tnn_l3rtt_s1.json (numbers only, anonymised).

- RTT_BETA = 3: the first value after a link (re)start is 3 x the measurement - every one TNN sent is a multiple of 3.
- RTT_ALPHA1/ALPHA2 = 7/8: one constant measurement explains TNN's whole quiet decay with PoPT's formula
  ((old + 1) * 7 - 1 + new) // 8; 3/4, 15/16, 5/6 explain it with none.
- L3_RTT_TIME: TNN probes every 181 s on a quiet link (PoPT: 180 s; plus its own fast phase, a PoPT deviation).
- After a (re)start TNN sends a probe with 0 and the next one as soon as the echo is back (about 1 s).
- The text layout of TNN's probe is what codec.encode_l3rtt builds.
- PoPT's number in the probe is random per neighbour, not a memory address (id(peer)) any more.
"""
import json
import os
import unittest

from ax25.ax25_netrom import codec
from core.routing.constants import L3_RTT_TIME, RTT_ALPHA1, RTT_ALPHA2, RTT_BETA
from core.routing.engine import RoutingEngine
from core.routing.routing_db import Peer, _smooth

FIXTURE = os.path.join(os.path.dirname(__file__), 'data', 'l3_replay', 'tnn_l3rtt_s1.json')
with open(FIXTURE, encoding='utf-8') as _file:
    DATA = json.load(_file)
PROBES = DATA['probes']
STEADY = [(105, 96), (96, 88), (88, 81), (81, 75), (75, 70), (70, 65), (65, 61)]     # quiet hour, echo 41-44


def common_measurement(pairs, smooth):
    common = set(range(1, 300))
    for old, new in pairs:
        common &= {m for m in range(1, 300) if smooth(old, m) == new}
    return common


class TestTnnConstants(unittest.TestCase):
    def test_fixture_numbers_only(self):
        with open(FIXTURE, encoding='utf-8') as file:
            text = file.read()
        for word in ('TEST0', 'MD5NRT', '192.168', '10.91'):
            self.assertNotIn(word, text)
        self.assertGreater(len(PROBES), 30)

    def test_beta_3_first_value_after_restart(self):
        firsts = [b['reported'] for a, b in zip(PROBES, PROBES[1:]) if a['reported'] == 0 and b['reported']]
        self.assertGreaterEqual(len(firsts), 8)
        self.assertEqual(RTT_BETA, 3)
        self.assertTrue(all(v % RTT_BETA == 0 for v in firsts), firsts)
        self.assertEqual(_smooth(0, 69), 207)                      # e.g. TNN 207 = 3 x 69

    def test_steady_pairs_are_in_the_capture(self):
        values = [p['reported'] for p in PROBES]
        for old, new in STEADY:
            self.assertIn((old, new), list(zip(values, values[1:])))

    def test_alpha_7_8_explains_tnn_decay(self):
        self.assertEqual((RTT_ALPHA1, RTT_ALPHA2), (7, 8))
        found = common_measurement(STEADY, _smooth)
        self.assertTrue(found)
        self.assertLessEqual(max(found) - min(found), 3)

    def test_other_factors_do_not(self):
        for a1, a2 in ((3, 4), (15, 16), (5, 6), (6, 8)):
            with self.subTest(alpha=f'{a1}/{a2}'):
                self.assertEqual(common_measurement(STEADY, lambda o, n: max(1, ((o + 1) * a1 - 1 + n) // a2)), set())

    def test_probe_interval(self):
        gaps = [b['tic'] - a['tic'] for a, b in zip(PROBES, PROBES[1:])]
        quiet = [g for g in gaps if 17000 < g < 19000]
        self.assertGreaterEqual(len(quiet), 15)
        self.assertEqual(sorted(quiet)[len(quiet) // 2], 18100)                  # 181 s
        self.assertGreaterEqual(sum(abs(g - 18100) <= 70 for g in quiet), len(quiet) - 1, quiet)   # one restart
        self.assertLessEqual(abs(L3_RTT_TIME - 181), 1)

    def test_second_probe_right_after_restart(self):
        for a, b in zip(PROBES, PROBES[1:]):
            if a['reported'] == 0:
                self.assertLess(b['tic'] - a['tic'], 150)                        # < 1.5 s


class TestTextLayout(unittest.TestCase):
    def test_encode_matches_tnn_layout(self):
        sample = DATA['text_sample']
        fields = codec.parse_l3rtt_text(sample.encode('ascii'))
        self.assertEqual((fields['tic10'], fields['srtt'], fields['rtt'], fields['alias']), (1000, 136, 136, 'MD7TA'))
        frame = codec.encode_l3rtt('MD7POP', 1000, 136, 136, 12345678901234, 'MD7TA', version='TNN179')
        text = frame[20:].decode('ascii').rstrip(' ')
        self.assertEqual(text, sample)


class TestOwnIdent(unittest.TestCase):
    def test_random_stable_no_address(self):
        a = Peer(dict(call='MD7AAA', port_id=0, typ=0))
        b = Peer(dict(call='MD7BBB', port_id=0, typ=0))
        ident = RoutingEngine.peer_ident(a)
        self.assertEqual(RoutingEngine.peer_ident(a), ident)
        self.assertNotEqual(ident, id(a) & 0xFFFFFFFFFFFF)
        self.assertNotEqual(RoutingEngine.peer_ident(b), ident)
        self.assertTrue(0 < ident < 1 << 47)


if __name__ == '__main__':
    unittest.main()
