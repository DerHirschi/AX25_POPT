import cli  # noqa: F401  (import order: avoids circular imports)
"""NETROM-115 (R50, live 2.127.65): a suspect way stayed suspect for ever and was never checked again after
fail_window. Now: rechecks inside the window counted from the last failure; afterwards, without a new failure,
'suspicion expired' -> ok. Counter-checks: inside the window it stays suspect, a new failure keeps it, an open
verification or a running check waits."""
import time
import unittest

from core.routing.config import getNew_check_cfg
from core.routing.route_check import _Fail
from tests.test_routing_sim import RoutingSimBase

KEY = ('CCC', 'BBB')


class TestSuspectExpires(RoutingSimBase):
    def setUp(self):
        super().setUp()
        self.cfg = getNew_check_cfg()
        self.cfg.update(on_demand=True, recheck_min=2, fail_window=30)
        self.a.check.configure(self.cfg)
        self.advance(15)
        self.chk = self.a.check

    def _suspect(self, minutes_ago=0.0):
        self.chk.observe('CCC', 'BBB', False, 'nrr', 'no answer', active=True)
        state = self.chk.pairs[KEY]
        self.assertEqual(state.state, 'suspect')
        self._age(state, minutes_ago)
        return state

    @staticmethod
    def _age(state, minutes):
        shift = minutes * 60
        state.since -= shift
        state.fails = type(state.fails)(_Fail(f[0] - shift, f[1], getattr(f, 'manual', False)) for f in state.fails)

    def test_live_case_expires_after_the_window(self):
        state = self._suspect(minutes_ago=31)
        self.chk.tick()
        self.assertEqual(state.state, 'ok')
        self.assertIn('suspicion expired', self.a.db.changes[-1][2])
        self.assertNotIn(KEY, self.chk._demand)

    def test_inside_the_window_it_stays_and_is_rechecked(self):
        state = self._suspect(minutes_ago=10)
        self.chk.pending.clear()
        self.a.nrr.pending.clear()
        state.last_check = time.time() - 121                             # recheck_min 2 over
        self.chk.next_auto = 0
        self.chk.tick()
        self.assertEqual(state.state, 'suspect')
        self.assertEqual(self.chk.sent['auto'], 1)                       # recheck went out

    def test_new_failure_restarts_the_window(self):
        state = self._suspect(minutes_ago=25)
        self.chk.observe('CCC', 'BBB', False, 'l4')                      # new failure now
        self._age(state, 6)                                              # first one 31 min, last 6 min ago
        self.chk.tick()
        self.assertEqual(state.state, 'suspect')
        self.assertIn(KEY, self.chk._demand)                             # still rechecked
        self.chk.pending.clear()
        self.a.nrr.pending.clear()
        state.last_check = 0
        self.chk.next_auto = 0
        self.chk.tick()
        self.assertGreaterEqual(self.chk.sent['auto'], 1)

    def test_open_verification_waits(self):
        state = self._suspect(minutes_ago=31)
        self.chk._verify[KEY] = time.time() + 60
        self.chk.tick()
        self.assertEqual(state.state, 'suspect')
        del self.chk._verify[KEY]
        self.chk.tick()
        self.assertEqual(state.state, 'ok')

    def test_running_check_waits(self):
        state = self._suspect(minutes_ago=31)
        self.chk.pending[4711] = dict(dest='CCC', via='BBB', auto=True, cost=10, kind='')
        self.chk.tick()
        self.assertEqual(state.state, 'suspect')

    def test_dead_and_ok_untouched(self):
        self.configure_effect()
        for _ in range(3):
            self.chk.observe('CCC', 'BBB', False, 'nrr', 'no answer', active=True)
        state = self.chk.pairs[KEY]
        self.assertEqual(state.state, 'dead')
        self._age(state, 31)
        self.chk.tick()
        self.assertEqual(state.state, 'dead')                            # a lock ends by its lock time only

    def configure_effect(self):
        self.cfg.update(effect=True)
        self.chk.configure(self.cfg)

    def test_tooltip_says_l4_makes_suspect(self):
        from core.routing.param_doc import DOC
        de, en = DOC['check.passive'].text
        self.assertIn('verdächtig', de)
        self.assertIn('suspect', en)
        self.assertIn('verfällt', de)



class TestManualNotInBudget(RoutingSimBase):
    """NETROM-116 (live: 14 manual NRR, 7872 of 8000 B, rechecks paused 'budget' 15 min)"""

    def setUp(self):
        super().setUp()
        self.cfg = getNew_check_cfg()
        self.cfg.update(on_demand=True, bytes_hour=500)
        self.a.check.configure(self.cfg)
        self.advance(15)
        self.chk = self.a.check

    def test_manual_traces_do_not_block_automatic_checks(self):
        for uid in range(1, 15):
            self.chk.on_request(1000 + uid, 'CCC', 'BBB', 2, auto=False)
        self.chk.pending.clear()
        self.assertEqual(self.chk.used_bytes(), 0)
        self.assertGreater(self.chk.manual_bytes(), 500)
        self.chk.observe('CCC', 'BBB', False, 'l4')
        self.chk.tick()
        self.assertNotEqual(self.chk.pause, 'budget')
        self.assertEqual(self.chk.sent['auto'], 1)
        snap = self.chk.snapshot()
        self.assertGreater(snap['used_manual'], 500)
        self.assertIn('manual', __import__('core.routing.cli_view', fromlist=['x']).show_check(snap))

    def test_counter_check_automatic_bytes_still_limited(self):
        self.chk.budget.append((time.time(), 480))
        self.chk.observe('CCC', 'BBB', False, 'l4')
        self.chk.tick()
        self.assertEqual(self.chk.pause, 'budget')
        self.assertEqual(self.chk.sent['auto'], 0)

    def test_manual_ring_ages_out(self):
        self.chk.manual_budget.append((time.time() - 3601, 100))
        self.chk.tick()
        self.assertEqual(self.chk.manual_bytes(), 0)

    def test_gui_string_eleven_languages(self):
        from cfg.string_tab import STR_TABLE
        self.assertEqual(len(STR_TABLE['rt_check_budget_manual']), 11)
        self.assertTrue(all('{used}' in t for t in STR_TABLE['rt_check_budget_manual']))


class TestOpenCircuitDoesNotBlock(RoutingSimBase):
    """NETROM-117 (live 03:25 pause 'circuits'): only a backlog holds a check back"""

    def setUp(self):
        super().setUp()
        self.cfg = getNew_check_cfg()
        self.cfg.update(on_demand=True)
        self.a.check.configure(self.cfg)
        self.advance(15)
        self.chk = self.a.check
        self.peer = self.a.db.find_peer('BBB')

    def _circuit(self, **flags):
        from types import SimpleNamespace
        from unittest import mock
        cir = SimpleNamespace(l3node='CCC', busy=flags.get('busy', False), peer_busy=flags.get('peer_busy', False))
        return mock.patch.object(self.a.l4, 'active', return_value=[cir])

    def test_open_circuit_no_pause(self):
        with self._circuit():
            self.assertEqual(self.chk._busy(self.peer), '')
            self.chk.observe('CCC', 'BBB', False, 'l4')
            self.chk.tick()
        self.assertEqual(self.chk.sent['auto'], 1)

    def test_counter_check_backlog_pauses(self):
        for flags in (dict(busy=True), dict(peer_busy=True)):
            with self._circuit(**flags):
                self.assertEqual(self.chk._busy(self.peer), 'choke', flags)
        from unittest import mock
        with mock.patch.object(self.a.l3, 'congested', return_value=True):
            self.assertEqual(self.chk._busy(self.peer), 'tx_queue')

    def test_budget_doc_says_manual_apart(self):
        from core.routing.param_doc import DOC
        self.assertIn('von Hand', DOC['check.bytes_hour'].text[0])



class TestFailuresInARow(TestSuspectExpires):
    """R50-RC-1 (KOORDINATION): automatic NRR failures in a row count without fail_window"""

    def _auto_fail(self, minutes_later):
        for state in self.chk.pairs.values():
            self._age(state, minutes_later)
        self.chk.observe('CCC', 'BBB', False, 'nrr', 'loop', active=True)

    def test_spaced_automatic_failures_become_dead(self):
        self.cfg.update(recheck_min=20)
        self.chk.configure(self.cfg)
        state = self._suspect()
        self._auto_fail(40)
        self.assertEqual(state.state, 'suspect')
        self._auto_fail(40)                                              # 80 min, 3 in a row
        self.assertEqual(state.state, 'dead')
        self.assertIn('in a row', self.a.db.changes[-1][2])

    def test_counter_check_an_ok_breaks_the_row(self):
        state = self._suspect()
        self._auto_fail(40)
        self.chk.observe('CCC', 'BBB', True, 'l4')                       # any ok in between
        self._auto_fail(40)
        self.assertEqual(state.state, 'suspect')

    def test_counter_check_passive_and_manual_need_the_window(self):
        state = self._suspect()
        self._age(state, 40)
        self.chk.observe('CCC', 'BBB', False, 'l4')
        self._age(state, 40)
        self.chk.observe('CCC', 'BBB', False, 'nrr-manual', 'no answer', active=True)
        self.assertEqual(state.state, 'suspect')
        self.assertEqual(state.streak, 1)

    def test_hint_when_rechecks_do_not_fit(self):
        self.assertEqual(self.chk.recheck_window(), {})                  # default: 600 s x 2 <= 1800 s
        self.cfg.update(recheck_min=20)
        self.chk.configure(self.cfg)
        self.assertEqual(self.chk.recheck_window(), dict(need=2400.0, window=1800))
        self.assertEqual(self.chk.snapshot()['hints']['recheck_window']['need'], 2400.0)
        from cfg.string_tab import STR_TABLE
        texts = STR_TABLE['rt_check_recheck_window']
        self.assertEqual(len(texts), 11)
        self.assertTrue(all('{need}' in t and '{window}' in t for t in texts))

    def test_docs(self):
        from core.routing.param_doc import DOC
        self.assertIn('in Folge', DOC['check.fail_count'].text[0])
        self.assertNotIn('„loop“ in der Antwort macht sofort tot', DOC['check.fail_count'].text[0])
        self.assertIn('ohne Fenster', DOC['check.fail_window'].text[0])
        import core.routing.route_check as mod
        self.assertNotIn('pause while circuits run', mod.__doc__)


class TestManualTraceDoesNotPause(TestSuspectExpires):
    """R50-RC-2: an open manual trace does not hold the automatic checks, except on the same pair"""

    def test_manual_trace_elsewhere(self):
        self.chk.on_request(4000, 'XXX', 'BBB', 2, auto=False)
        self.a.nrr.pending[4000] = dict(requester='MD1ABC', dest='XXX', via='BBB')
        self.chk.observe('CCC', 'BBB', False, 'l4')
        self.chk.tick()
        self.assertEqual(self.chk.sent['auto'], 1)

    def test_counter_check_same_pair_waits(self):
        self.chk.on_request(4000, 'CCC', 'BBB', 2, auto=False)
        self.chk.observe('CCC', 'BBB', False, 'l4')
        self.chk.tick()
        self.assertEqual(self.chk.sent['auto'], 0)
        self.assertEqual(self.chk.pause, 'running')

    def test_counter_check_open_automatic_waits(self):
        self.chk.pending[4001] = dict(dest='XXX', via='BBB', auto=True, cost=10, kind='')
        self.chk.observe('CCC', 'BBB', False, 'l4')
        self.chk.tick()
        self.assertEqual(self.chk.sent['auto'], 0)


if __name__ == '__main__':
    unittest.main()
