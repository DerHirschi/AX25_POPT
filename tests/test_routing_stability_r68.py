"""
PRIO 96 stages A/B (ROUTING_STABILITAET.md), Core's own tests beside the spec tests of DEV-Testwache:
settings normalization, the hour record (flips top 50 + rest, no user data), FlexNet output check (a 7 character
destination was cut to 6 = another node), mode off. Calls made up (MD<n>xxx).
"""
import json
import unittest
from unittest import mock

import cli  # noqa: F401  (import order)
from ax25.ax25_flexnet import flexnet_l3
from core.routing import stability as st
from core.routing.config import getNew_routing_cfg, normalize_routing_cfg, normalize_stability_cfg
from core.routing.constants import FLEXNET, HORIZON
from core.routing.routing_db import Peer
from tests.l3_replay import Replay, rif, rip


class TestConfig(unittest.TestCase):
    def test_defaults(self):
        cfg = normalize_stability_cfg({})
        self.assertEqual((cfg['mode'], cfg['new_dest_max'], cfg['min_hop_tt'], cfg['jump_factor']),
                         ('observe', 200, 2, 8))
        self.assertIn('stability', getNew_routing_cfg())
        self.assertEqual(normalize_routing_cfg({})['stability'], cfg)

    def test_out_of_range_and_garbage_default_never_raise(self):
        for bad in (None, [], 'x', {'mode': 'loud'}, {'new_dest_max': 9}, {'new_dest_max': 5001},
                    {'new_dest_max': True}, {'new_dest_max': float('inf')}, {'jump_factor': '8'},
                    {'unknown': 1}, {'hyst_pct': 101}, {'echo_hold_s': 301}, {'trusted': 'MD2NBA'}):
            with self.subTest(bad=bad):
                cfg = normalize_stability_cfg(bad)
                self.assertEqual(cfg, normalize_stability_cfg({}) if not isinstance(bad, dict) or
                                 set(bad) - {'unknown'} else cfg)
                self.assertNotIn('unknown', cfg)
                self.assertEqual((cfg['hyst_pct'], cfg['echo_hold_s'], cfg['trusted']), (20, 60, []))
                self.assertIn(cfg['mode'], ('off', 'observe', 'active'))
                self.assertTrue(10 <= cfg['new_dest_max'] <= 5000)

    def test_boundaries_taken(self):
        cfg = normalize_stability_cfg({'mode': 'off', 'new_dest_max': 10, 'jump_factor': 100, 'min_hop_tt': 50})
        self.assertEqual({k: cfg[k] for k in ('mode', 'new_dest_max', 'jump_factor', 'min_hop_tt')},
                         dict(mode='off', new_dest_max=10, jump_factor=100, min_hop_tt=50))
        cfg = normalize_stability_cfg({'hyst_pct': 0, 'echo_hold_s': 300, 'demote_factor': 16, 'release_quiet': 1,
                                       'trusted': ['md2nba', 'MD2NBA', 7, '']})
        self.assertEqual((cfg['hyst_pct'], cfg['echo_hold_s'], cfg['demote_factor'], cfg['release_quiet']),
                         (0, 300, 16, 1))
        self.assertEqual(cfg['trusted'], ['MD2NBA'])


class TestHourRecord(unittest.TestCase):
    def test_flips_top50_and_rest(self):
        s = st.Stability(clock=lambda: 7200.0 + 10)
        for i in range(60):
            for _ in range(60 - i):
                s.best_changed(f'MD{4 + i // 20}D{i:02d}')
        rec = s.record_for(2)
        self.assertEqual(len([k for k in rec['flips'] if k != '...rest']), st.FLIPS_TOP)
        self.assertEqual(rec['flips']['...rest'], sum(60 - i for i in range(50, 60)))
        self.assertEqual(rec['flips']['MD4D00'], 60)

    def test_record_of_the_hour_just_finished_and_nothing_else(self):
        now = [3600.0 * 5 + 1]
        s = st.Stability(clock=lambda: now[0])
        peer = Peer(dict(call='MD2NBA', port_id=3))
        s.rx_rip(peer, 'MD4DST', 2, 1, 30)              # P3
        now[0] += 3600                                  # next hour
        s.rx_rip(peer, 'MD4DST', 2, 1, 30)
        rec = s.record_for(5)
        self.assertEqual(rec['nbr'], {'MD2NBA|3': dict(tnn64=0, p3=1, p4=0, p5=0, out_refused=0, flood=0,
                                                         hold_unreach=0, hold_s=0, demoted=0)})
        self.assertEqual(s.record_for(4), {})
        self.assertEqual(s.record_for(6)['nbr']['MD2NBA|3']['p3'], 1)

    def test_off_gives_no_record(self):
        s = st.Stability(clock=lambda: 3600.0)
        s.configure({'mode': 'off'})
        s.best_changed('MD4DST')
        self.assertEqual(s.record_for(1), {})

    def test_engine_hour_record_holds_only_node_calls(self):
        rp = Replay(node='MD1NOD', peers=[('MD2NBA', 'I')])
        rp.feed('MD2NBA', rif(rip('MD4DST', 1, 1), rip('MD5DST', 9, 3)), 'i')
        rec = rp.e._stability_hour()
        text = json.dumps(rec)
        self.assertIn('MD2NBA|0', text)
        for word in ('MD1NOD', '10.', '192.', 'payload'):
            self.assertNotIn(word, text)

    def test_close_hour_writes_it(self):
        rp = Replay(node='MD1NOD', peers=[('MD2NBA', 'I')])
        rp.feed('MD2NBA', rif(rip('MD4DST', 1, 1)), 'i')
        with mock.patch.object(rp.e.history, '_put') as put:
            rp.e.history.enabled = True
            rp.e._close_hour(partial=True)
        rec = put.call_args[0][1]
        self.assertEqual(rec['stability']['nbr']['MD2NBA|0']['p3'], 1)


class TestFlexOutput(unittest.TestCase):
    def setUp(self):
        self.rp = Replay(node='MD1NOD', peers=[('MD2NBA', 'I')])
        self.flex = Peer(dict(call='MD3FLX', port_id=0, typ=FLEXNET))
        self.flex.typ = FLEXNET
        self.flex.link_state = 'up'
        self.flex.quality = 100
        self.flex.maxtime = HORIZON
        self.rp.e.db.set_peers(self.rp.e.db.peers + [self.flex])
        self.sent = []
        self.rp.e.flex._send = lambda peer, text: self.sent.append(text) or True
        via = self.rp.peer('MD2NBA')
        via.options |= flexnet_l3.FLEX_MASK         # a way FlexNet may report
        for call in ('MD4DST', 'MD8DSTX', 'MD7DST-16'):
            self.rp.e.db.add_route(via, call, 300)
        self.assertTrue(self.rp.e.db.find_best('MD4DST', flexnet_l3.FLEX_MASK)[0])

    def test_bad_destinations_not_cut_and_sent(self):
        self.flex.token = 2                             # TOKEN_ICH: we report
        with self.assertLogs(level='WARNING'):
            self.rp.e.flex.tx_routes(self.flex)
        text = ''.join(self.sent)
        self.assertIn('MD4DST', text)
        self.assertNotIn('MD8DST', text, 'a 7 character call must not go out cut to 6')
        self.assertNotIn('MD7DST', text)
        self.assertEqual(self.rp.e.stability.count('MD3FLX', 0, 'out_refused'), 2)

    def test_mode_off_sends_as_before(self):
        self.rp.e.stability.configure({'mode': 'off'})
        self.flex.token = 2
        self.rp.e.flex.tx_routes(self.flex)
        self.assertIn('MD8DST', ''.join(self.sent))


class TestFailOpenCounting(unittest.TestCase):
    def test_a_broken_counter_never_drops_a_report(self):
        rp = Replay(node='MD1NOD', peers=[('MD2NBA', 'I')])
        with mock.patch.object(st.Stability, 'allow_new', side_effect=RuntimeError('broken')), \
                mock.patch.object(st.Stability, 'rx_rip', side_effect=RuntimeError('broken')):
            rp.feed('MD2NBA', rif(rip('MD4DST', 2, 300)), 'i')
        self.assertIn('MD4DST', rp.peer('MD2NBA').routes)


class TestSecurityCore56(unittest.TestCase):
    def test_full_table_gives_one_note_not_a_flood(self):
        s = st.Stability(clock=lambda: 3600.0 * 9 + 5)
        peers = [Peer(dict(call=f'MD2NB{c}', port_id=0)) for c in 'ABCDE']
        with mock.patch.object(st, 'ERR_KEYS_MAX', 3), self.assertLogs(level='WARNING') as cm:
            for i in range(50):
                s.out_ok(peers[i % 5], 'inp', f'MD4D{i:02d}-16', '', 300, 2)
        lines = [r.getMessage() for r in cm.records]
        self.assertEqual(len(lines), 4, lines)              # 3 pairs + 1 note
        self.assertIn('further refusals only counted', lines[-1])
        self.assertFalse([r for r in cm.records if r.levelno >= 40])
        self.assertEqual(sum(s.count(p.call, 0, 'out_refused') for p in peers), 50)

    def test_broken_flood_check_takes_and_warns(self):
        s = st.Stability()
        peer = Peer(dict(call='MD2NBA', port_id=0))
        with mock.patch.object(st.Stability, '_roll', side_effect=RuntimeError('x')), \
                mock.patch.object(st, 'log_throttled') as lt:
            self.assertTrue(s.allow_new(peer, 'MD4DST'))
        self.assertTrue(lt.called)


class TestSecurityCore58(unittest.TestCase):
    """ Security SOLL (CORE-58): route_lost is O(1) per destination - a big neighbour lost (2000 destinations at
    once, under db.lock) is no scan of the choice table. Measured against the same machine (KOORDINATION>CORE-170:
    a fixed 50 ms was red on a Pi 2 at 108 ms although O(1); the host takes ~10 ms): 2000 losses with a table of
    20000 destinations may take at most LINEAR_FACTOR times as long as with a table of 2000 - a scan would take
    about 10 times as long. The absolute cap only catches a hang """
    LOSSES = 2000
    LINEAR_FACTOR = 3.0
    ABSOLUTE_CAP_S = 2.0

    def test_many_losses_with_a_full_choice_table_are_fast(self):
        for mode in ('active', 'observe'):          # route_lost runs in observe too (counters of 6.2)
            with self.subTest(mode=mode):
                small = self._best(mode, self.LOSSES)
                full = self._best(mode, 10 * self.LOSSES)
                self.assertLess(full, self.ABSOLUTE_CAP_S)
                self.assertLess(full, self.LINEAR_FACTOR * small + 0.005,
                                f'{full * 1000:.1f} ms with 20000 destinations, {small * 1000:.1f} ms with 2000')

    def _best(self, mode, table, rounds=3):
        """ the fastest of rounds runs (the least disturbed by the machine) """
        return min(self._many_losses(mode, table) for _ in range(rounds))

    def _many_losses(self, mode, table):
        import time as _t
        from types import SimpleNamespace
        s = st.Stability()
        s.configure(dict(mode=mode))
        db = SimpleNamespace(peers=[])
        peer = Peer(dict(call='MD2NBA', port_id=0))
        s._cur = {f'MD{i % 9}D{i:05d}': {1: 'MD2NBA'} for i in range(table)}
        t0 = _t.perf_counter()
        for i in range(self.LOSSES):
            s.route_lost(db, peer, f'MD{i % 9}D{i:05d}')
        took = _t.perf_counter() - t0
        self.assertEqual(len(s._cur), table - self.LOSSES)
        self.assertEqual(len(s._hold), self.LOSSES)
        return took


if __name__ == '__main__':
    unittest.main()
