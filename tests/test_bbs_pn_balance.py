"""
PRIO 58d stage 2 (PN only, off by default): among the matching partners with 'fwd_balance_pn' the fastest one
that is not down for 'fwd_balance_fail_h' takes a private mail. Calls invented (MD<n>xxx).
"""
import logging
import time
import unittest
from unittest import mock

import cli  # noqa: F401  (import order)
from bbs import bbs_status as bs
from bbs.bbs_main import BBS

A, B, C = 'MD2BBS', 'MD3BBS', 'MD4BBS'
NOW = 1_800_000_000.0


class Base(unittest.TestCase):
    def setUp(self):
        logging.disable(logging.CRITICAL)
        self.addCleanup(logging.disable, logging.NOTSET)
        p = mock.patch('time.time', return_value=NOW)
        p.start()
        self.addCleanup(p.stop)

    def box(self, cfg, pms=None):
        box = BBS.__new__(BBS)
        box._logTag = 't: '
        box._pms_cfg = dict({'pn_auto_path': 0}, **(pms or {}))
        box._fwd_cfg = cfg
        return box

    @staticmethod
    def route(box, bbs='MD5BBS.#SAW.SAA.DEU.EU'):
        return box._get_fwd_bbs_pn(dict(mid=1, path=[], receiver='MD6USR', recipient_bbs=bbs,
                                        recipient_bbs_call=bbs.split('.')[0]))

    @staticmethod
    def speed(box, call, bps, n=1):
        for i in range(n):
            box._st().session_end(call, started=NOW - 1000 * (i + 1) - 10, now=NOW - 1000 * (i + 1), rx=bps * 10)

    @staticmethod
    def cfg(*calls, balance=True, **extra):
        return {c: dict({'pn_fwd_h_out': ['#SAW'], 'fwd_balance_pn': balance}, **extra) for c in calls}


class TestPick(Base):

    def test_fastest_of_the_matching(self):
        box = self.box(self.cfg(A, B, C))
        self.speed(box, A, 300)
        self.speed(box, B, 900)
        self.speed(box, C, 600)
        self.assertEqual(self.route(box), B)

    def test_off_by_default_first_hit(self):
        cfg = {A: {'pn_fwd_h_out': ['#SAW']}, B: {'pn_fwd_h_out': ['#SAW']}}
        box = self.box(cfg)
        self.speed(box, B, 900)
        self.assertEqual(self.route(box), A)

    def test_only_partners_with_the_switch_compete(self):
        cfg = self.cfg(A)
        cfg.update(self.cfg(B, balance=False))
        box = self.box(cfg)
        self.speed(box, B, 900)
        self.assertEqual(self.route(box), A)
        cfg = self.cfg(A, balance=False)
        cfg.update(self.cfg(B))
        box = self.box(cfg)
        self.speed(box, B, 900)
        self.assertEqual(self.route(box), A)          # first hit without the switch: unchanged

    def test_unmeasured_after_measured_rule_order_among_equals(self):
        box = self.box(self.cfg(A, B, C))
        self.assertEqual(self.route(box), A)
        self.speed(box, C, 300)
        self.assertEqual(self.route(box), C)

    def test_direct_partner_wins(self):
        box = self.box(self.cfg(A, B))
        self.speed(box, B, 900)
        self.assertEqual(self.route(box, bbs='MD2BBS.#SAW.SAA.DEU.EU'), A)

    def test_blocked_and_path_rules_still_apply(self):
        box = self.box(self.cfg(A, B, C, pn_fwd_not_call_out=['MD6USR']))
        self.assertEqual(self.route(box), '')
        cfg = self.cfg(A, B)
        cfg[B]['pn_fwd'] = False
        box = self.box(cfg)
        self.speed(box, B, 900)
        self.assertEqual(self.route(box), A)


class TestDown(Base):

    def test_down_partner_skipped_after_hours(self):
        box = self.box(self.cfg(A, B))
        self.speed(box, A, 300)
        self.speed(box, B, 900)
        box._st().note_error(B, 'connect', now=NOW - 5 * 3600)
        self.assertEqual(self.route(box), B)                  # 5 h < 6 h
        box._st()._fail_since[B] = NOW - 6 * 3600
        self.assertEqual(self.route(box), A)
        box._pms_cfg['fwd_balance_fail_h'] = 7
        self.assertEqual(self.route(box), B)

    def test_clean_session_ends_down_time(self):
        st = bs.BBSStatus()
        st.note_error(B, 'timeout', now=NOW - 10 * 3600)
        st.note_error(B, 'timeout', now=NOW - 3600)
        self.assertTrue(st.is_down(B, 6, now=NOW))            # counted from the first error
        st.session_end(B, started=NOW - 60, now=NOW - 30, rx=5000)
        self.assertFalse(st.is_down(B, 6, now=NOW))

    def test_all_down_fastest_anyway(self):
        box = self.box(self.cfg(A, B))
        self.speed(box, A, 300)
        self.speed(box, B, 900)
        for c in (A, B):
            box._st().note_error(c, 'connect', now=NOW - 7 * 3600)
        self.assertEqual(self.route(box), B)

    def test_hours_bounds(self):
        box = self.box({}, {'fwd_balance_fail_h': 0})
        self.assertEqual(box._balance_hours(), 1.0)
        box._pms_cfg['fwd_balance_fail_h'] = 'x'
        self.assertEqual(box._balance_hours(), 6.0)
        box._pms_cfg['fwd_balance_fail_h'] = 999
        self.assertEqual(box._balance_hours(), 168.0)


if __name__ == '__main__':
    unittest.main()
