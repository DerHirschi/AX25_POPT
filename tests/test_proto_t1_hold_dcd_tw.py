"""
Testwache PRIO 99 B (KOORDINATION): blind spec tests for TX_BESTAETIGUNG.md 5c rule 7 (feature/ax25-p99-t1-hold-dcd
664bbc9e4) - T1 held while another station's carrier holds the channel. Points of the order: switch per port,
factory off; no DCD source = no effect; the cap: T1 runs out also with a permanent carrier; a lost 'DCD n = 0'
line freezes nothing (through the real TxConfirm and its 120 s cap); no change to frames, N2 or counters - the
same frames go out, only later. The real state machine with a virtual clock (the harness of
tests/test_ax25_tx_confirm_r41). Calls MD<n>xxx.
"""
import cli  # noqa: F401
import unittest

from ax25.ax25_l3 import ax25Connection as ac
from cfg.default_config import getNew_port_cfg
from core.ext_process.tx_confirm import TxConfirm
from tests.test_ax25_fbb_live_2212 import setUpModule, tearDownModule  # noqa: F401
from tests.test_ax25_tx_confirm_r41 import Base


def sig(f):
    c = f.ctl_byte
    return (c.flag, bool(c.pf), getattr(c, 'nr', None), getattr(c, 'ns', None), bytes(getattr(f, 'payload', b'') or b''))


class Rule7(Base):
    def link(self, busy=2.0, on=True, **cfg):
        link = self.burst(parm_T1_hold_dcd=on, **cfg)
        link.c.parm_N2 = 20
        link.c.own_port.is_frame_pending = lambda frame_id: False       # rule 6 does not hold
        if busy is not ...:
            link.c.own_port.channel_busy_s = busy if callable(busy) else (lambda: busy)
        return link

    def polls(self, link, t0=0.0, t1=1e9):
        return [t - link.t0 for _fid, f, t in link.taken
                if f.ctl_byte.flag == 'RR' and f.ctl_byte.pf and t0 <= t - link.t0 < t1]

    def first_poll(self, link, until=300.0):
        link.run(until)
        p = self.polls(link)
        return p[0] if p else None

    def today(self):
        return self.first_poll(self.link(on=False))

    # ---- switch per port, factory off
    def test_factory_off_and_schema_default(self):
        self.assertIs(getNew_port_cfg().get('parm_T1_hold_dcd'), False)
        from cfg.schema import ax25 as schema
        src = open(schema.__file__, encoding='utf-8').read()
        self.assertIn("'parm_T1_hold_dcd'", src)

    def test_switch_off_busy_channel_as_today(self):
        today = self.today()
        self.assertIsNotNone(today)
        link = self.link(on=False, busy=10.0)
        self.assertAlmostEqual(self.first_poll(link), today, delta=0.6)
        self.assertEqual(link.c._dcd_total_s, 0.0, 'nothing counted while off')

    def test_switch_on_one_port_only(self):
        """ the switch is the port's: a link on a port without it is not held, the other is """
        today = self.today()
        off = self.link(on=False, busy=10.0)
        self.assertAlmostEqual(self.first_poll(off), today, delta=0.6)
        off.stop()
        on = self.link(on=True, busy=10.0)
        self.assertGreater(self.first_poll(on), today + 5)

    # ---- no DCD source
    def test_no_source_no_effect(self):
        today = self.today()
        for busy in (..., None, 0.0, 0.49, float('nan'), '5', True, b'5', [5]):
            with self.subTest(busy=busy):
                self.assertAlmostEqual(self.first_poll(self.link(busy=busy)), today, delta=0.6)

    def test_port_with_tracker_but_no_dcd_line(self):
        """ the real tracker without any DCD line: free -> today """
        today = self.today()
        tr = TxConfirm(channel=0)
        link = self.link(busy=lambda: tr.channel_busy())
        self.assertAlmostEqual(self.first_poll(link), today, delta=0.6)

    # ---- cap: T1 runs out also with a permanent carrier
    def test_permanent_carrier_cap_per_t1_start(self):
        today = self.today()
        held = self.first_poll(self.link(busy=1e9))
        self.assertIsNotNone(held, 'T1 ran out in the end')
        self.assertLessEqual(held, today + ac.DCD_HOLD_MAX_S + 1.5)

    def test_permanent_carrier_link_gives_up(self):
        for total in (0, 3600):
            with self.subTest(parm_T1_hold_total=total):
                link = self.link(busy=float('inf'), parm_T1_hold_total=total)
                link.run(3000.0)
                self.assertTrue(link.c.closed or link.c.l3_state_id < 5, 'link still runs after 3000 s')
                self.assertLessEqual(link.c._dcd_total_s, ac.DCD_HOLD_TOTAL_S + 1.5)
                self.assertGreaterEqual(len(self.polls(link)), 2)

    # ---- lost 'DCD 0' line: the real tracker
    def test_lost_dcd_zero_freezes_nothing(self):
        today = self.today()
        link = self.link(busy=0)
        tr = TxConfirm(channel=0, clock=lambda: link.clock.now)
        tr.feed('DCD 0 = 1', link.clock.now)                    # and the '0' line never comes
        link.c.own_port.channel_busy_s = lambda: tr.channel_busy()
        first = self.first_poll(link, 2000.0)
        self.assertIsNotNone(first)
        self.assertLessEqual(first, today + ac.DCD_HOLD_MAX_S + 1.5)
        self.assertTrue(link.c.closed or link.c.l3_state_id < 5 or len(self.polls(link)) >= 3,
                        'the link goes on polling / gives up')

    # ---- frames, N2, counters unchanged
    def test_no_n2_count_while_held(self):
        today = self.today()
        link = self.link(busy=10.0)
        link.run(today + ac.DCD_HOLD_MAX_S - 3)
        self.assertEqual(self.polls(link), [])
        self.assertEqual(link.c.n2, 0)
        self.assertEqual(link.c.l3_state_id, 5)

    def test_same_frames_only_later(self):
        off = self.link(on=False)
        off.run(400.0)
        off.stop()
        on = self.link(busy=10.0)
        on.run(400.0)
        a = [sig(f) for _i, f, _t in off.taken]
        b = [sig(f) for _i, f, _t in on.taken]
        n = min(len(a), len(b))
        self.assertGreater(n, 3)
        self.assertEqual(b[:n], a[:n], 'the same frames in the same order')
        self.assertLessEqual(len(b), len(a), 'holding sends no extra frame')

    def test_n2_after_hold_counts_as_today(self):
        """ after the cap the polls count N2 like today: the 2nd poll has n2 one above the 1st """
        link = self.link(busy=1e9)
        link.run(400.0)
        self.assertGreaterEqual(len(self.polls(link)), 2)
        self.assertGreaterEqual(link.c.n2, 1)
        self.assertLessEqual(link.c.n2, len(self.polls(link)))


if __name__ == '__main__':
    unittest.main()
