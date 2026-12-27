"""
PRIO 99 B, rule 7 (doc/protokolle/TX_BESTAETIGUNG.md 5c, KOORDINATION 27.12.): T1 runs out, our frame is already
on the air (rule 6 does not hold), but another station's carrier holds the channel - port.channel_busy_s() from
Dire Wolf's DCD lines. With the port switch parm_T1_hold_dcd (factory off) T1 is set again 1 s later: no poll, no
N2, no frame changes. Fixed limits (also with parm_T1_hold_total 0): DCD_HOLD_MAX_S per T1 start, DCD_HOLD_TOTAL_S
per link since the peer was heard. Without the switch, without the method, with None / an error / under 0.5 s:
today's behaviour. RTT samples of the open frames are dropped.
The real state machine with a virtual clock (tests/test_ax25_tx_confirm_r41). Calls MD<n>xxx.
"""
import logging
import unittest

from ax25.ax25_l3 import ax25Connection as ac
from cfg.default_config import getNew_port_cfg
from tests.test_ax25_fbb_live_2212 import _frame, setUpModule, tearDownModule  # noqa: F401
from tests.test_ax25_tx_confirm_r41 import Base


class TestRule7(Base):
    def busy_link(self, busy=2.0, on=True, **port_cfg):
        """ the frames are on the air (rule 6 off), the peer is silent, the channel busy as busy() says """
        link = self.burst(parm_T1_hold_dcd=on, **port_cfg)
        link.c.parm_N2 = 20
        link.c.own_port.is_frame_pending = lambda frame_id: False
        link.c.own_port.channel_busy_s = busy if callable(busy) else (lambda: busy)
        return link

    def polls(self, link, t0=0.0, t1=1e9):
        return [t - link.t0 for fid, f, t in link.taken
                if f.ctl_byte.flag == 'RR' and f.ctl_byte.pf and t0 <= t - link.t0 < t1]

    def first_poll(self, **kw):
        link = self.busy_link(**kw)
        link.run(200.0)
        found = self.polls(link)
        return link, (found[0] if found else None)

    def test_off_and_no_source_as_today(self):
        _l, today = self.first_poll(on=False)
        self.assertIsNotNone(today)
        for kw in (dict(busy=None), dict(busy=0.3), dict(busy='2'), dict(busy=True)):
            self.assertAlmostEqual(self.first_poll(**kw)[1], today, delta=0.6, msg=repr(kw))

        def broken():
            raise RuntimeError('port state')
        self.assertAlmostEqual(self.first_poll(busy=broken)[1], today, delta=0.6)
        link = self.busy_link()
        del link.c.own_port.channel_busy_s
        link.run(200.0)
        self.assertAlmostEqual(self.polls(link)[0], today, delta=0.6)

    def test_held_while_busy_at_most_per_t1_start(self):
        _l, today = self.first_poll(on=False)
        link, held = self.first_poll()
        self.assertGreaterEqual(held, today + ac.DCD_HOLD_MAX_S - 1.5)
        self.assertLessEqual(held, today + ac.DCD_HOLD_MAX_S + 1.5)
        self.assertEqual(self.polls(link, 0, held), [])           # no poll while held

    def test_free_channel_ends_the_hold(self):
        _l, today = self.first_poll(on=False)
        state = {'busy': 2.0}
        link = self.busy_link(busy=lambda: state['busy'])
        link.run(today + 5.0)
        self.assertEqual(self.polls(link), [])
        state['busy'] = None                                    # 'DCD 0'
        link.run(today + 8.0)
        self.assertEqual(len(self.polls(link, today + 5.0, today + 8.0)), 1)

    def test_stuck_carrier_never_freezes(self):
        """ a carrier that never goes (or a lost 'DCD 0'), parm_T1_hold_total 0: the link still gives up """
        link = self.busy_link(parm_T1_hold_total=0)
        logging.disable(logging.NOTSET)
        self.addCleanup(logging.disable, logging.CRITICAL)
        with self.assertLogs('PoPT', 'INFO') as cm:
            link.run(1500.0)
        self.assertTrue(link.c.closed or link.c.l3_state_id < 5, 'the link still runs')
        self.assertLessEqual(link.c._dcd_total_s, ac.DCD_HOLD_TOTAL_S + 1.5)
        self.assertEqual(len([x for x in cm.output if 'rule 7 limit' in x]), 1)

    def test_peer_heard_gives_a_new_budget(self):
        link = self.busy_link()
        link.run(400.0)
        self.assertGreaterEqual(link.c._dcd_total_s, ac.DCD_HOLD_TOTAL_S - 1.5)
        link.run(401.0, [(400.5, _frame('RR', nr=0))])
        before = len(self.polls(link))
        link.run(415.0)
        self.assertEqual(len(self.polls(link)), before)         # held again

    def test_no_rtt_sample_from_a_busy_wait(self):
        link = self.busy_link()
        open_ns = list(link.c.tx_buf_unACK)
        self.assertTrue(open_ns)
        link.run(60.0)
        for ns in open_ns:
            entry = link.c.RTT_Timer.rtt_dict.get(ns)
            self.assertTrue(entry is None or not entry['timer'], (ns, entry))

    def test_factory_off(self):
        self.assertIs(getNew_port_cfg().get('parm_T1_hold_dcd'), False)


if __name__ == '__main__':
    unittest.main()
