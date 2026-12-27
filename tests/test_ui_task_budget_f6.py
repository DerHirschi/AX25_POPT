"""
F6 (KOORDINATION, live log 2.127.88: core tasker _prio_task up to 1.13 s). PoPTCore.ui_task runs every core round
inside _prio_task: events, streams, snapshots, jobs. Only the jobs had a budget.
- 3 (1): a ui_task round over UI_TASK_SLOW_S logs its parts; a snapshot build over SNAPSHOT_SLOW_S is logged with
  its name (both throttled). No change of behaviour.
- 3 (2): Snapshots.refresh builds for at most REFRESH_BUDGET_S a round (at least one snapshot); the one waiting
  longest first, the rest stays due: no snapshot starves, a dirty one is built within len(SNAPSHOTS) rounds.
"""
import unittest
from types import SimpleNamespace
from unittest import mock

import core.ui_port  # noqa: F401  (registers the snapshots)
from cfg import log_helpers
from core import popt_core
from core.ui_port import queries as Q
from log_assert import assert_no_logs


class Clock:
    def __init__(self):
        self.t = 100.0

    def __call__(self):
        return self.t


def fake_snap(clock, took=0.0, refresh_s=1e9, calls=None, name=''):
    def fnc(core):
        clock.t += took
        if calls is not None:
            calls.append(name)
        return {'n': len(calls or ())}
    return SimpleNamespace(fnc=fnc, refresh_s=refresh_s, dirty_on=(), local_only=True)


class Base(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        p = mock.patch('time.monotonic', self.clock)    # the one clock of popt_core and queries (module time)
        p.start()
        self.addCleanup(p.stop)
        log_helpers._THROTTLE.reset()
        self.addCleanup(log_helpers._THROTTLE.reset)

    def snaps(self, **spec):
        """ a Snapshots store over only the given fake snapshots {name: took_s} """
        self.calls = []
        table = {n: fake_snap(self.clock, took, calls=self.calls, name=n) for n, took in spec.items()}
        p = mock.patch.dict(Q.SNAPSHOTS, table, clear=True)
        p.start()
        self.addCleanup(p.stop)
        return Q.Snapshots(SimpleNamespace(), events=None)


class TestMeasure(Base):
    def core_with(self, snaps=None, job_s=0.0):
        clock = self.clock

        def run_fast():
            clock.t += job_s
        return SimpleNamespace(ui_events=None, ui_streams=None, ui_snapshots=snaps, _ui_tk_sub=None,
                               ui_jobs=SimpleNamespace(run_fast=run_fast))

    def test_slow_round_logs_its_parts(self):
        core = self.core_with(self.snaps(heavy=0.5), job_s=0.04)
        with self.assertLogs('PoPT', 'WARNING') as got:
            popt_core.PoPTCore.ui_task(core)
        text = '\n'.join(got.output)
        self.assertIn("snapshot 'heavy' took 0.50 s in the core tasker", text)
        self.assertIn('UI port: core round 0.54 s (events 0.00, streams 0.00, snapshots 0.50, jobs 0.04)', text)

    def test_quick_round_is_silent(self):
        core = self.core_with(self.snaps(a=0.02, b=0.03), job_s=0.04)
        with assert_no_logs(self, 'PoPT', level='WARNING'):
            popt_core.PoPTCore.ui_task(core)
        self.assertEqual(sorted(self.calls), ['a', 'b'])

    def test_failing_snapshot_is_timed_too(self):
        store = self.snaps(a=0.0)

        def boom(core):
            self.clock.t += 0.2
            raise RuntimeError('x')
        Q.SNAPSHOTS['bad'] = SimpleNamespace(fnc=boom, refresh_s=1e9, dirty_on=(), local_only=True)
        store.mark_dirty('bad')
        with self.assertLogs('PoPT', 'WARNING') as got:
            store.refresh(now=0.0)
        self.assertTrue(any("snapshot 'bad' took 0.20 s" in line for line in got.output))


class TestBudget(Base):
    def rounds(self, store, n, dirty_each=(), step=1.0):
        built = []
        for _ in range(n):
            for name in dirty_each:
                store.mark_dirty(name)
            self.calls.clear()
            self.now = getattr(self, 'now', 1000.0) + step       # the round's time goes on across calls
            with mock.patch.object(Q, 'log_throttled'):         # the slow lines are TestMeasure's
                store.refresh(now=self.now)
            built.append(list(self.calls))
        return built

    def test_quick_snapshots_all_in_one_round(self):
        store = self.snaps(a=0.01, b=0.01, c=0.01)
        self.assertEqual(self.rounds(store, 1), [['a', 'b', 'c']])

    def test_over_budget_the_rest_next_round(self):
        store = self.snaps(a=0.2, b=0.2, c=0.2)
        self.assertEqual(self.rounds(store, 4), [['a'], ['b'], ['c'], []])
        self.assertEqual({n for n in 'abc' if store.get(n)[0] == 1}, {'a', 'b', 'c'})

    def test_one_snapshot_always_runs(self):
        store = self.snaps(a=5.0)
        self.assertEqual(self.rounds(store, 1), [['a']])

    def test_a_hog_dirty_every_round_starves_no_one(self):
        """ 'a' is dirty every round and slow; b, c, d dirty once: each is built within len(SNAPSHOTS) rounds """
        store = self.snaps(a=0.3, b=0.3, c=0.3, d=0.3)
        self.rounds(store, 4)                                       # all built once
        for name in 'bcd':
            store.mark_dirty(name)
        built = self.rounds(store, len(Q.SNAPSHOTS), dirty_each=('a',))
        flat = [n for r in built for n in r]
        for name in 'bcd':
            self.assertIn(name, flat)
            self.assertLessEqual(next(i for i, r in enumerate(built) if name in r), len(Q.SNAPSHOTS) - 1)
        self.assertIn('a', flat)                                    # the hog is still built too

    def test_a_stale_snapshot_comes_although_others_are_dirty(self):
        """ refresh_s: a snapshot due by age only is built within len(SNAPSHOTS) rounds while b is always dirty """
        store = self.snaps(b=0.3)
        Q.SNAPSHOTS['old'] = fake_snap(self.clock, 0.3, refresh_s=5.0, calls=self.calls, name='old')
        store.mark_dirty('old')
        self.rounds(store, 2)
        built = self.rounds(store, 10, dirty_each=('b',), step=1.0)
        self.assertTrue(any('old' in r for r in built[3:]))            # again after refresh_s, despite b

    def test_budget_left_dirty_is_kept_for_the_next_round(self):
        store = self.snaps(a=0.2, b=0.2)
        self.rounds(store, 1)
        self.assertEqual(store._dirty, {'b'})


if __name__ == '__main__':
    unittest.main()
