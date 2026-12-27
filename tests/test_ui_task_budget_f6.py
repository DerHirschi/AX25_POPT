"""
F6 (KOORDINATION, live log 2.127.88: core tasker _prio_task up to 1.13 s). PoPTCore.ui_task runs every core round
inside _prio_task: events, streams, snapshots, jobs. Only the jobs had a budget.
- 3 (1): a ui_task round over UI_TASK_SLOW_S logs its parts; a snapshot build over SNAPSHOT_SLOW_S is logged with
  its name (both throttled). No change of behaviour.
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


if __name__ == '__main__':
    unittest.main()
