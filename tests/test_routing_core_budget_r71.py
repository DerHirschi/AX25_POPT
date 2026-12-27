"""
Live log 2.127.88 (KOORDINATION R71): the core tasker's _routing_task took 2.5 s in one round while a BBS forward
over the local link started - the AX.25 timers stood still. engine.core_task now has a time budget
(CORE_BUDGET_S) for L4 events and session crons, the rest runs in the next round, and a round over CORE_SLOW_S
logs its parts. Engine double with the real methods; invented calls only.
"""
import threading
import time
import unittest
from collections import deque
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: F401  # Must be imported before UserDB/cfg to avoid circular imports.
from cfg import log_helpers
from core.routing import engine as E


MAX_ROUND = 0.3        # s: upper limit of one round in these tests (budget 0.2 + one step + slack)


class Sess:
    def __init__(self, uid, cost=0.0, bbs=False, log=None):
        self.uid, self.cost, self.log = uid, cost, log if log is not None else []
        self.bbs_connection = object() if bbs else None
        self.downlink, self.ft_obj, self.pipe = False, None, None
        self.cli = SimpleNamespace(cli_cron=lambda: None)

    def is_disco(self):
        return False

    def cron(self):
        self.log.append(self.uid)
        time.sleep(self.cost)

    def work(self, n):
        self.log.append(n)
        time.sleep(self.cost)


class Eng:
    core_task = E.RoutingEngine.core_task
    _sessions_cron = E.RoutingEngine._sessions_cron
    dispatch_sessions = E.RoutingEngine.dispatch_sessions

    def __init__(self, sessions=()):
        self._sess_dispatch, self._sess_lock, self._sess_events = threading.RLock(), threading.Lock(), deque()
        self.links = SimpleNamespace(core_task=lambda: None)
        self.services = {}
        self.popt = SimpleNamespace(connection_manager=SimpleNamespace(
            l4_sessions={s.uid: s for s in sessions}))


class TestCoreBudget(unittest.TestCase):
    def setUp(self):
        log_helpers._THROTTLE.reset()
        self.addCleanup(log_helpers._THROTTLE.reset)

    def round(self, eng):
        t = time.monotonic()
        eng.core_task()
        return time.monotonic() - t

    def test_budget_value(self):
        self.assertLessEqual(E.CORE_BUDGET_S, 0.25)
        self.assertLess(E.CORE_BUDGET_S, E.CORE_SLOW_S)

    def test_events_in_parts_and_in_order(self):
        """ 2000 queued L4 events of 1 ms (a busy neighbour): no round much over the budget, none lost, in order """
        done = []
        s = Sess('MD1AAA', cost=0.001, log=done)
        eng = Eng()
        for n in range(2000):
            eng._sess_events.append((s, 'call', ('work', (n,), {})))
        rounds, worst = 0, 0.0
        while eng._sess_events and rounds < 100:
            worst = max(worst, self.round(eng))
            rounds += 1
        self.assertEqual(done, list(range(2000)))
        self.assertGreater(rounds, 2)
        self.assertLess(worst, MAX_ROUND, worst)

    def test_sessions_round_robin_within_budget(self):
        """ 40 sessions of 20 ms each: every round within the budget (+ one session), every session served """
        log = []
        eng = Eng([Sess(f'MD{n}BBB', cost=0.02, log=log) for n in range(40)])
        worst = max(self.round(eng) for _ in range(6))
        self.assertLess(worst, MAX_ROUND, worst)
        self.assertEqual(set(log), {f'MD{n}BBB' for n in range(40)})
        counts = [log.count(f'MD{n}BBB') for n in range(40)]
        self.assertLessEqual(max(counts) - min(counts), 1, counts)

    def test_slow_round_names_its_part(self):
        """ one BBS session that takes 0.6 s: the round is logged with its parts and the slowest session """
        eng = Eng([Sess('MD2FWD', cost=0.6, bbs=True), Sess('MD2CLI')])
        with self.assertLogs('PoPT', 'WARNING') as cm:
            eng.core_task()
        text = '\n'.join(cm.output)
        self.assertIn('Routing: core task', text)
        self.assertIn('slowest session MD2FWD bbs', text)

    def test_quick_round_logs_nothing(self):
        eng = Eng([Sess('MD3AAA'), Sess('MD3BBB')])
        with mock.patch.object(E.logger, 'warning') as warn:
            eng.core_task()
        warn.assert_not_called()

    def test_dispatch_without_deadline_drains_all(self):
        """ shutdown and the other callers: no deadline, every event at once """
        done = []
        s = Sess('MD4AAA', cost=0.0, log=done)
        eng = Eng()
        for n in range(500):
            eng._sess_events.append((s, 'call', ('work', (n,), {})))
        self.assertEqual(eng.dispatch_sessions(), 500)
        self.assertEqual(len(done), 500)


if __name__ == '__main__':
    unittest.main()
