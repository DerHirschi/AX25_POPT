"""
PRIO 96 stages C and D (doc/protokolle/ROUTING_STABILITAET.md §6-8, feature/core-r68-routing-stab 7b50ee6ca):
independent spec tests of DEV-Testwache after the test list in §8.

  6.1 hysteresis   300 -> 240 switch, 241 no, 40 -> 31 no (hyst_min), loss of the current way: switch at once
  6.2 echo hold    a way new after the loss is not chosen (unreachable), one usable before and unchanged is,
                   after echo_hold_s the new one is; 0 = off; 301 -> default 60; exceptions: a direct neighbour
                   is never held down; a link that comes up during the hold-down and reports hops 1 is taken at
                   once, not the lost neighbour itself and not hops 2
  6.2 observe      nothing held, but hold_unreach / hold_s count per hour and lost neighbour
  6.3 smoothing    800 -> 600 -> 400 within report_min_s: 600 stored, 400 not; worsening and loss at once
  7.1/7.2 demote   demote_hits reached: ways over it x demote_factor where another way exists, the only way
                   unchanged; trusted never; release after release_quiet minutes; one WARNING, one INFO
  mode observe     choice and table exactly as with mode off; C/D keep no state in observe
  principle 2      a loss of the best way switches at once to an allowed way

Seams: tests/l3_replay.Replay (real engine, real INP receive) and db.find_best (the choice). find_best compares
the reported transport time plus the neighbour's link time (getquality, spec 6.1 "as find_best compares them"):
every neighbour gets the link time LINK = 10, the reports below are the compared values minus LINK. The clock is time.time (Stability looks it up per call).
Hooks with no fixed name (minute tick of 7.2, hour record) go through the adapter A of the stage A/B tests.
skipUnless the C/D build (stability.py knows echo_hold_s); POPT_FUNK_TW_STAB_CD=1 forces it (counter-check).
Calls made up: MD1NOD own node, MD2NBA/MD3NBB/MD6NBC neighbours, MD4DST.. destinations.
"""
import cli  # noqa: F401  (import order)
import importlib.util
import inspect
import logging
import os
import time
import unittest
from unittest import mock

from cfg.logger_config import logger as popt_logger
from core.routing.constants import HORIZON
from tests.l3_replay import rif, rip
from tests.test_proto_routing_stability_ab_tw import A, engine


def _built():
    if importlib.util.find_spec('core.routing.stability') is None:
        return False
    from core.routing import stability
    return 'echo_hold_s' in inspect.getsource(stability)


RUN = _built() or os.environ.get('POPT_FUNK_TW_STAB_CD') == '1'
WHY = 'PRIO 96 stage C/D not built (stability.py without echo_hold_s)'
OFF_C = dict(hyst_pct=0, hyst_min=0, echo_hold_s=0, report_min_s=0, demote_factor=1)
T0 = (int(time.time()) // 3600 + 2) * 3600 + 30
LINK = 10                       # peer.quality of every neighbour: the link time find_best adds (DEV-Core)


class Clock:
    def __init__(self, case, t=T0):
        self.t = t
        p = mock.patch('time.time', lambda: self.t)
        p.start()
        case.addCleanup(p.stop)

    def __iadd__(self, s):
        self.t += s
        return self


class Base(unittest.TestCase):
    PEERS = (('MD2NBA', 'I'), ('MD3NBB', 'I'), ('MD6NBC', 'I'))

    def setUp(self):
        self.clock = Clock(self)
        self.rp = engine(*self.PEERS)
        for call, _typ in self.PEERS:
            self.rp.peer(call).quality = LINK

    def cfg(self, **kw):
        A.configure(self.rp.e, **dict(dict(OFF_C, mode='active'), **kw))

    def rep(self, peer, dest, tt, hops=2):
        self.rp.feed(peer, rif(rip(dest, hops, tt)), 'i')

    def best(self, dest='MD4DST'):
        q, p = self.rp.e.db.find_best(dest)
        return p.call if p is not None and q else None

    def lose(self, peer, dest='MD4DST'):
        self.rep(peer, dest, HORIZON)


# ===================================================================== 6.1 hysteresis
@unittest.skipUnless(RUN, WHY)
class Hysteresis(Base):
    def setUp(self):
        super().setUp()
        self.cfg(hyst_pct=20, hyst_min=10)

    def start_at(self, cur):
        """ cur, challenger: compared values (report + LINK) """
        self.rep('MD2NBA', 'MD4DST', cur - LINK)
        self.assertEqual(self.best(), 'MD2NBA')

    def test_300_to_240_switches(self):
        self.start_at(300)
        self.rep('MD6NBC', 'MD4DST', 240 - LINK)
        self.assertEqual(self.best(), 'MD6NBC', '20 % and 60 better')

    def test_300_to_241_stays(self):
        self.start_at(300)
        self.rep('MD6NBC', 'MD4DST', 241 - LINK)
        self.assertEqual(self.best(), 'MD2NBA', 'less than 20 % better')
        self.assertEqual(self.best(), 'MD2NBA', 'and stays on the next call')

    def test_40_to_31_stays_hyst_min(self):
        self.start_at(40)
        self.rep('MD6NBC', 'MD4DST', 31 - LINK)
        self.assertEqual(self.best(), 'MD2NBA', 'more than 20 % but 9 < hyst_min 10')

    def test_40_to_30_switches(self):
        self.start_at(40)
        self.rep('MD6NBC', 'MD4DST', 30 - LINK)
        self.assertEqual(self.best(), 'MD6NBC', '25 % and exactly hyst_min 10')

    def test_loss_of_current_switches_at_once(self):
        self.start_at(300)
        self.rep('MD6NBC', 'MD4DST', 290 - LINK)
        self.assertEqual(self.best(), 'MD2NBA')
        self.lose('MD2NBA')
        self.assertEqual(self.best(), 'MD6NBC', 'principle 2: a loss acts at once')

    def test_link_down_of_current_switches_at_once(self):
        self.start_at(300)
        self.rep('MD6NBC', 'MD4DST', 290 - LINK)
        self.best()
        nba = self.rp.peer('MD2NBA')
        nba.quality = 0                        # link lost (getquality 0)
        self.assertEqual(self.best(), 'MD6NBC')


# ===================================================================== 6.2 echo hold-down
@unittest.skipUnless(RUN, WHY)
class EchoHold(Base):
    def setUp(self):
        super().setUp()
        self.cfg(echo_hold_s=60)

    def test_new_way_after_loss_not_chosen_then_after_hold(self):
        self.rep('MD2NBA', 'MD4DST', 300)
        self.assertEqual(self.best(), 'MD2NBA')
        self.lose('MD2NBA')
        self.clock += 1
        self.rep('MD6NBC', 'MD4DST', 500)               # new after the loss: most often our own echo
        self.assertIsNone(self.best(), 'a way learned during the hold-down is not chosen')
        self.clock += 58
        self.assertIsNone(self.best(), 'still inside echo_hold_s')
        self.clock += 2
        self.assertEqual(self.best(), 'MD6NBC', 'after echo_hold_s the new way is chosen')

    def test_way_usable_before_and_unchanged_chosen_at_once(self):
        self.rep('MD2NBA', 'MD4DST', 300)
        self.rep('MD6NBC', 'MD4DST', 600)
        self.assertEqual(self.best(), 'MD2NBA')
        self.lose('MD2NBA')
        self.assertEqual(self.best(), 'MD6NBC')

    def test_way_improved_after_loss_ignored(self):
        self.rep('MD2NBA', 'MD4DST', 300)
        self.rep('MD6NBC', 'MD4DST', 600)
        self.best()
        self.lose('MD2NBA')
        self.clock += 1
        self.rep('MD6NBC', 'MD4DST', 400)               # better than before the loss
        self.assertIsNone(self.best(), 'a way better than before the loss is ignored for the choice')

    def test_zero_is_off(self):
        self.cfg(echo_hold_s=0)
        self.rep('MD2NBA', 'MD4DST', 300)
        self.best()
        self.lose('MD2NBA')
        self.rep('MD6NBC', 'MD4DST', 500)
        self.assertEqual(self.best(), 'MD6NBC')

    def test_out_of_range_301_is_default_60(self):
        self.cfg(echo_hold_s=301)
        self.rep('MD2NBA', 'MD4DST', 300)
        self.best()
        self.lose('MD2NBA')
        self.rep('MD6NBC', 'MD4DST', 500)
        self.clock += 59
        self.assertIsNone(self.best(), '301 is out of range -> 60, still held at 59 s')
        self.clock += 2
        self.assertEqual(self.best(), 'MD6NBC')

    def test_stored_as_reported(self):
        self.rep('MD2NBA', 'MD4DST', 300)
        self.best()
        self.lose('MD2NBA')
        self.rep('MD6NBC', 'MD4DST', 500)
        self.assertEqual(self.rp.peer('MD6NBC').routes['MD4DST'].quality, 500, 'only the choice ignores it')

    # --- exceptions (CORE-128)
    def test_direct_neighbour_never_held(self):
        """ the destination MD3NBB is a direct neighbour: its own way may be chosen at once """
        self.rep('MD2NBA', 'MD3NBB', 100)
        self.rp.peer('MD3NBB').routes.pop('MD3NBB', None)
        self.assertEqual(self.best('MD3NBB'), 'MD2NBA')
        self.lose('MD2NBA', 'MD3NBB')
        self.rep('MD3NBB', 'MD3NBB', 1, hops=1)
        self.assertEqual(self.best('MD3NBB'), 'MD3NBB')

    def _link_up_during_hold(self, peer, hops):
        p = self.rp.peer(peer)
        if peer != 'MD2NBA':
            p.link_state, p.quality = 'down', 0
        self.rep('MD2NBA', 'MD4DST', 300)
        self.assertEqual(self.best(), 'MD2NBA')
        self.lose('MD2NBA')
        self.clock += 5
        p.link_state, p.quality = 'up', LINK
        self.rep(peer, 'MD4DST', 200, hops=hops)
        return self.best()

    def test_new_link_hops_1_taken_at_once(self):
        self.assertEqual(self._link_up_during_hold('MD3NBB', 1), 'MD3NBB')

    def test_new_link_hops_2_held(self):
        self.assertIsNone(self._link_up_during_hold('MD3NBB', 2))

    def test_lost_neighbour_back_with_hops_1_held(self):
        self.assertIsNone(self._link_up_during_hold('MD2NBA', 1), 'not the neighbour over which it was lost')


# ===================================================================== 6.2 in observe: counts only
@unittest.skipUnless(RUN, WHY)
class EchoHoldObserve(Base):
    def test_nothing_held_but_counted(self):
        A.configure(self.rp.e, mode='observe', echo_hold_s=60)
        self.rep('MD2NBA', 'MD4DST', 300)
        self.rep('MD2NBA', 'MD5DST', 300)
        self.best('MD4DST'), self.best('MD5DST')
        self.lose('MD2NBA', 'MD4DST')
        self.lose('MD2NBA', 'MD5DST')
        self.clock += 1
        self.rep('MD6NBC', 'MD4DST', 500)
        self.assertEqual(self.best('MD4DST'), 'MD6NBC', 'observe: nothing is held')
        self.clock += 70
        self.best('MD4DST'), self.best('MD5DST')
        nba = self.rp.peer('MD2NBA')
        self.assertEqual(A.count(self.rp.e, nba, 'hold_unreach'), 2, 'one per destination that would be unreachable')
        hold_s = A.count(self.rp.e, nba, 'hold_s')
        self.assertGreater(hold_s, 0)
        self.assertLessEqual(hold_s, 2 * 60, 'at most echo_hold_s per destination')
        self.assertEqual(A.count(self.rp.e, self.rp.peer('MD6NBC'), 'hold_unreach'), 0, 'counted for the lost one')


# ===================================================================== 6.3 smoothing
@unittest.skipUnless(RUN, WHY)
class Smoothing(Base):
    def setUp(self):
        super().setUp()
        self.cfg(report_min_s=60)

    def q(self):
        return self.rp.peer('MD2NBA').routes['MD4DST'].quality

    def test_improvements_once_per_report_min_s(self):
        self.rep('MD2NBA', 'MD4DST', 800)
        self.clock += 1
        self.rep('MD2NBA', 'MD4DST', 600)
        self.assertEqual(self.q(), 600, 'the first improvement is stored')
        self.clock += 1
        self.rep('MD2NBA', 'MD4DST', 400)
        self.assertEqual(self.q(), 600, 'a further improvement within report_min_s is not')
        self.clock += 60
        self.rep('MD2NBA', 'MD4DST', 400)
        self.assertEqual(self.q(), 400, 'after report_min_s the next improvement is stored')

    def test_worsening_and_loss_at_once(self):
        self.rep('MD2NBA', 'MD4DST', 800)
        self.clock += 1
        self.rep('MD2NBA', 'MD4DST', 600)
        self.clock += 1
        self.rep('MD2NBA', 'MD4DST', 900)
        self.assertEqual(self.q(), 900, 'a worsening is stored at once')
        self.clock += 1
        self.lose('MD2NBA')
        e = self.rp.peer('MD2NBA').routes.get('MD4DST')
        self.assertTrue(e is None or not e.quality or e.quality >= HORIZON, 'a loss is stored at once')
        self.clock += 1
        self.rep('MD2NBA', 'MD4DST', 300)
        self.assertEqual(self.q(), 300, 'the first report after unreachable is always taken')

    def test_zero_is_off(self):
        self.cfg(report_min_s=0)
        for tt in (800, 600, 400):
            self.rep('MD2NBA', 'MD4DST', tt)
        self.assertEqual(self.q(), 400)


# ===================================================================== 7 demotion
def p3_hits(rp, peer, n, prefix='MD7'):
    rips = [rip(f'{prefix}{chr(65 + i // 26)}{chr(65 + i % 26)}X'[:6], 3, 1) for i in range(n)]
    for i in range(0, n, 10):
        rp.feed(peer, rif(*rips[i:i + 10]), 'i')


def tick(rp):
    s = A.stab(rp.e)
    for name in ('minute', 'tick', 'cron', 'minute_tick', 'service'):
        fn = getattr(s, name, None)
        if callable(fn):
            fn()
            return
    raise unittest.SkipTest('hook: a minute tick of stability (7.2: checked once a minute)')


@unittest.skipUnless(RUN, WHY)
class Demotion(Base):
    def setUp(self):
        super().setUp()
        self.cfg(demote_factor=2, demote_hits=20, release_quiet=60)
        self.rep('MD6NBC', 'MD4DST', 300)
        self.rep('MD2NBA', 'MD4DST', 500)
        self.rep('MD6NBC', 'MD5DST', 300)                  # MD5DST: only over MD6NBC
        self.assertEqual(self.best(), 'MD6NBC')

    def capture(self):
        return self.assertLogs(popt_logger, level='INFO')

    def test_demoted_only_where_another_way(self):
        with self.capture() as cm:
            p3_hits(self.rp, 'MD6NBC', 20)
        w = [r for r in cm.records if r.levelno == logging.WARNING and 'MD6NBC' in r.getMessage()
             and 'demot' in r.getMessage().lower()]
        self.assertEqual(len(w), 1, 'one WARNING when demoted')
        self.assertEqual(self.best(), 'MD2NBA', '(300 + LINK) x 2 > 500 + LINK')
        q, p = self.rp.e.db.find_best('MD5DST')
        self.assertEqual((p.call, q), ('MD6NBC', 300 + LINK), 'the only way stays unchanged (no factor)')

    def test_below_threshold_not_demoted(self):
        p3_hits(self.rp, 'MD6NBC', 19)
        self.assertEqual(self.best(), 'MD6NBC')

    def test_trusted_never(self):
        self.cfg(demote_factor=2, demote_hits=20, trusted=['MD6NBC'])
        p3_hits(self.rp, 'MD6NBC', 40)
        self.assertEqual(self.best(), 'MD6NBC')

    def test_factor_1_is_off(self):
        self.cfg(demote_factor=1, demote_hits=20)
        p3_hits(self.rp, 'MD6NBC', 40)
        self.assertEqual(self.best(), 'MD6NBC')

    def test_release_after_quiet_minutes_one_info(self):
        p3_hits(self.rp, 'MD6NBC', 20)
        self.assertEqual(self.best(), 'MD2NBA')
        with self.capture() as cm:
            for _ in range(59):
                self.clock += 60
                tick(self.rp)
            self.assertEqual(self.best(), 'MD2NBA', 'not before release_quiet')
            for _ in range(2):
                self.clock += 60
                tick(self.rp)
        self.assertEqual(self.best(), 'MD6NBC', 'released')
        info = [r for r in cm.records if r.levelno == logging.INFO and 'MD6NBC' in r.getMessage()
                and 'releas' in r.getMessage().lower()]
        self.assertEqual(len(info), 1, 'one INFO at the release')

    def test_loss_while_demoted_switches_at_once(self):
        p3_hits(self.rp, 'MD6NBC', 20)
        self.assertEqual(self.best(), 'MD2NBA')
        self.lose('MD2NBA')
        self.assertEqual(self.best(), 'MD6NBC', 'principle 2')


# ===================================================================== observe == off for C/D
@unittest.skipUnless(RUN, WHY)
class ObserveKeepsNoState(unittest.TestCase):
    def run_case(self, mode):
        clock = Clock(self)
        rp = engine(('MD2NBA', 'I'), ('MD3NBB', 'I'), ('MD6NBC', 'I'))
        A.configure(rp.e, mode=mode, hyst_pct=20, hyst_min=10, echo_hold_s=60, report_min_s=60,
                    demote_factor=2, demote_hits=20)
        seen = []

        def feed(peer, dest, tt, hops=2):
            rp.feed(peer, rif(rip(dest, hops, tt)), 'i')
            q, p = rp.e.db.find_best(dest)
            seen.append((dest, p.call if p is not None and q else None, q))
        feed('MD2NBA', 'MD4DST', 300)
        feed('MD6NBC', 'MD4DST', 241)
        feed('MD2NBA', 'MD4DST', HORIZON)
        clock += 1
        feed('MD3NBB', 'MD4DST', 500)
        feed('MD2NBA', 'MD5DST', 800)
        feed('MD2NBA', 'MD5DST', 400)
        p3_hits(rp, 'MD6NBC', 25)
        feed('MD6NBC', 'MD4DST', 241)
        return seen, rp.table()

    def test_observe_choice_and_table_as_off(self):
        self.assertEqual(self.run_case('observe'), self.run_case('off'))


if __name__ == '__main__':
    unittest.main()
