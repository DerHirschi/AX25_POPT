"""
P99 (2) (DIREWOLF>CORE-7, KOORDINATION>CORE-154): the read-only timing figures of a link for DEV-Direwolf's timing
advice - port.link_timing_stats() -> [{call, answers_s, i_sent, repeats, polls_t1, rr_in_busy?, maxframe, paclen}].
The real state machine with the virtual clock of test_ax25_tx_confirm_r41 (TX confirmation played by the test).
Nothing here may change a timer: the same T1 with and without the counters.
"""
import unittest
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: F401  (import order)
from ax25.ax25_l3 import link_timing
from ax25.ax25_ports.tx_confirm_port import TxConfirmPortMixin
from tests.test_ax25_fbb_live_2212 import _frame, setUpModule, tearDownModule  # noqa: F401
from tests.test_ax25_tx_confirm_r41 import TICK_TOL, Base


class TestCounters(Base):
    def test_answer_times_from_the_end_of_transmission(self):
        link = self.burst()
        link.confirm(link.ids('I')[-1], 0.2)
        link.run(1.6, [(1.5, _frame('RR', nr=3))])       # acknowledged 1.2 s after the end
        st = link_timing.stats(link.c)
        self.assertEqual(len(st['answers_s']), 1)
        self.assertAlmostEqual(st['answers_s'][0], 1.2, delta=TICK_TOL + 0.001)
        self.assertAlmostEqual(st['answers_s'][0], link.c._srtt_end, delta=0.001)     # the same sample
        self.assertEqual((st['i_sent'], st['repeats'], st['polls_t1']), (3, 0, 0))
        self.assertEqual((st['maxframe'], st['paclen']), (int(link.c.parm_MaxFrame), int(link.c.parm_PacLen)))
        self.assertEqual(st['call'], link.c.to_call_str)

    def test_no_answer_without_ptt(self):
        link = self.burst()
        link.confirm(link.ids('I')[-1], 0, source='none')
        link.run(1.6, [(1.5, _frame('RR', nr=3))])
        self.assertEqual(link_timing.stats(link.c)['answers_s'], [])

    def test_t1_poll_and_the_repeats_after_the_final(self):
        link = self.burst()
        link.run(3.5)
        self.assertEqual(link.c.l3_state_id, 7)                 # T1 ran out: polled
        self.assertEqual(link_timing.stats(link.c)['polls_t1'], 1)
        link.run(3.8, [(3.6, _frame('RR', nr=1, pf=True))])     # final: frames 1 and 2 again
        st = link_timing.stats(link.c)
        self.assertEqual((st['i_sent'], st['repeats'], st['polls_t1']), (3, 2, 1))
        self.assertEqual(st['answers_s'], [])                   # Karn / open poll: no sample

    def test_a_final_we_send_is_no_t1_poll(self):
        link = self.burst()
        link.c.send_RR(pf_bit=True, cmd_bit=False)              # an answer with F
        link.c.send_RR(pf_bit=True, cmd_bit=True)               # a poll, but T1 did not run out
        self.assertEqual(link_timing.stats(link.c)['polls_t1'], 0)

    def test_counters_change_no_timer(self):
        """ the links of this harness share one virtual clock: one after the other, times from their start """
        def run(patched):
            link = self.burst()
            if patched:
                with mock.patch.object(link_timing, 'of', lambda conn: link_timing.LinkTiming()):
                    link.run(3.5)
            else:
                link.run(3.5)
            return round(link.c.t1 - link.t0, 6), [(round(o[0] - link.t0, 6),) + tuple(o[1:]) for o in link.out]
        self.assertEqual(run(False), run(True))

    def test_answers_keep_the_last_50(self):
        timing = link_timing.LinkTiming()
        for i in range(70):
            timing.answer(i / 10)
        self.assertEqual(len(timing.answers), link_timing.ANSWERS_MAX)
        self.assertEqual(timing.answers[0], 2.0)


class _Port(TxConfirmPortMixin):
    def __init__(self, conns, busy=None, known=True):
        self.port_id, self._port_cfg, self._txc = 3, {}, None
        self.connections = conns
        self._busy, self._known = busy, known

    def channel_busy_s(self):
        return self._busy

    def dcd_known(self):
        return self._known


class TestRrInBusy(Base):
    def test_rr_in_a_foreign_carrier(self):
        link = self.burst()
        port = _Port({}, busy=1.5)
        link.c.own_port = port
        link.c.send_RR()
        port._busy = None
        link.c.send_RR()
        link.c.send_RNR()
        self.assertEqual(link_timing.stats(link.c)['rr_in_busy'], 1)

    def test_no_dcd_source_no_line(self):
        link = self.burst()
        link.c.own_port = _Port({}, busy=None, known=False)
        link.c.send_RR()
        self.assertNotIn('rr_in_busy', link_timing.stats(link.c))
        link.c.own_port = SimpleNamespace(port_id=0)            # a port without the DCD methods
        link.c.send_RR()
        self.assertNotIn('rr_in_busy', link_timing.stats(link.c))


class TestPort(Base):
    def test_link_timing_stats_per_link(self):
        a = self.burst()
        a.confirm(a.ids('I')[-1], 0.2)
        a.run(1.6, [(1.5, _frame('RR', nr=3))])
        b = self.burst()
        broken = SimpleNamespace()                              # no __dict__ entry, no attributes: still a dict
        port = _Port({'u1': a.c, 'u2': b.c, 'u3': broken})
        out = port.link_timing_stats()
        self.assertEqual(len(out), 3)
        self.assertEqual(len(out[0]['answers_s']), 1)
        self.assertEqual(out[1]['answers_s'], [])
        self.assertEqual(out[2], {'call': '', 'answers_s': [], 'i_sent': 0, 'repeats': 0, 'polls_t1': 0,
                                  'maxframe': 0, 'paclen': 0})

    def test_dcd_known_without_source(self):
        port = object.__new__(TxConfirmPortMixin)
        port.port_id, port._port_cfg, port._txc = 3, {'parm_dcd_source': 'off'}, None
        self.assertFalse(TxConfirmPortMixin.dcd_known(port))
        port._port_cfg = {}
        self.assertFalse(TxConfirmPortMixin.dcd_known(port))    # Dire Wolf lines, but no tracker
        port._txc = SimpleNamespace(channel_busy=lambda: None)
        self.assertTrue(TxConfirmPortMixin.dcd_known(port))



class TestCopyRetry(unittest.TestCase):
    def test_mutated_during_iteration_tried_again(self):
        from ax25.ax25_l3 import link_timing as lt

        class Flaky:
            calls = 0

            def __iter__(self):
                Flaky.calls += 1
                if Flaky.calls < 3:
                    raise RuntimeError('deque mutated during iteration')
                return iter([0.5, 0.7])
        self.assertEqual(lt._copy(Flaky()), [0.5, 0.7])

        class Always:
            def __iter__(self):
                raise RuntimeError('deque mutated during iteration')
        self.assertEqual(lt._copy(Always()), [])

if __name__ == '__main__':
    unittest.main()
