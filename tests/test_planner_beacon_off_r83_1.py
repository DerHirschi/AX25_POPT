import cli  # noqa: F401  (import order: avoids circular imports)
"""
R83-1 C18 (user 02.01.): a beacon switched off in its own settings (is_enabled / be_enabled) stood in the planner
as 'active' with the date it had when it was switched off ('since 11 h'); its history said 'skipped / disabled'
once. Not sending was right, the planner entry was not: it is now an entry 'off' - no run, no date, state 'off' -
and after switching it on (settings saved: reinit) its next date lies ahead. The send logic is unchanged; the
global beacon switch stays a gate (test_planner_facade f03). Local and remote read the same query sched.plan.
Harness of test_schedule_golden (fake clock, fake beacon classes). MD<n>XXX calls.
"""
import unittest
from types import SimpleNamespace

try:
    from test_schedule_golden import BerlinTZ, FakeCfg, Recorder, aprs_beacon, beacon, new_cfg
except ImportError:                                     # run as tests.test_planner_beacon_off_r83_1
    from tests.test_schedule_golden import BerlinTZ, FakeCfg, Recorder, aprs_beacon, beacon, new_cfg
from schedule import planner as P
from schedule import plan_view as pv
from schedule import sched_ui_port as sup

EID = 'beacon:1:MD1XXX>BEACON'
AID = 'aprs:MD3XXX-10'


class BeaconOffTest(BerlinTZ):
    START = (2026, 12, 22, 10, 0, 0)

    def rec(self, cfg):
        rec = Recorder(cfg, self.ts(*self.START))
        rec.tasker._port_handler.api.get_dx_mode.return_value = None
        self.addCleanup(rec.stop)
        return rec

    def configs(self, on=False):
        return FakeCfg(beacons=[beacon('BEACON', new_cfg(intervall=10), is_enabled=on)],
                       aprs={'MD3XXX-10': aprs_beacon('MD3XXX-10', new_cfg(intervall=20), be_enabled=on)})

    @staticmethod
    def rows(rec):
        return {r['eid']: r for r in rec.tasker.planner.upcoming(50, include_disabled=True, now=rec.clock.t)}

    def test_off_no_run_no_date_state_off(self):
        rec = self.rec(self.configs())
        log = rec.run(3700)                                 # hours with both off
        self.assertEqual(log, [])
        self.assertEqual(rec.tasker.planner.history(50), [])        # no 'skipped / disabled' left hanging
        rows = self.rows(rec)
        for eid in (EID, AID):
            self.assertFalse(rows[eid]['enabled'], eid)
            self.assertIsNone(rows[eid]['next_due'], eid)
            self.assertIsNone(rows[eid]['in_s'], eid)
            self.assertEqual(rows[eid]['next_kind'], P.KIND_NONE, eid)
            self.assertEqual(pv.state_text(rows[eid], rec.clock.t, lambda k: k), 'pl_st_off')
        self.assertEqual(rec.tasker.planner.upcoming(50, now=rec.clock.t), [])     # not among the next dates

    def test_switched_on_next_date_ahead_then_runs(self):
        cfg = self.configs()
        rec = self.rec(cfg)
        rec.run(1900)
        cfg.beacons[0]['is_enabled'] = True                 # the settings saved: reinit, as core.reinit_beacon_task
        cfg.aprs['MD3XXX-10']['be_enabled'] = True
        rec.tasker.reinit_beacon_tasks()
        rec.tasker.reinit_aprs_beacon_tasks()
        rec.run(1)
        rows = self.rows(rec)
        for eid in (EID, AID):
            self.assertTrue(rows[eid]['enabled'], eid)
            self.assertGreater(rows[eid]['next_due'], rec.clock.t, eid)    # ahead, not 'since ...'
            self.assertEqual(pv.state_text(rows[eid], rec.clock.t, lambda k: k), 'pl_st_active')
        self.assertEqual(rec.log, [])                       # no burst at switching on
        rec.run(1300)
        self.assertEqual(sorted({k for _t, k, _key in rec.log}), ['APRS', 'BEACON'])

    def test_switched_off_in_place_is_seen(self):
        """ a conf changed in place (no reinit): the planner takes the entry again as 'off' """
        cfg = self.configs(on=True)
        rec = self.rec(cfg)
        rec.run(2)
        self.assertTrue(self.rows(rec)[EID]['enabled'])
        cfg.beacons[0]['is_enabled'] = False
        rec.run(2)
        self.assertFalse(self.rows(rec)[EID]['enabled'])
        self.assertIsNone(self.rows(rec)[EID]['next_due'])

    def test_remote_query_the_same(self):
        rec = self.rec(self.configs())
        rec.run(700)
        core = SimpleNamespace(get_scheduled_tasker=lambda: rec.tasker)
        entries = {e['eid']: e for e in sup._plan(core)['entries']}
        self.assertFalse(entries[EID]['enabled'])
        self.assertIsNone(entries[EID]['next_due'])
        row = next(r for r in pv.upcoming_rows(list(entries.values()), rec.clock.t, lambda k: k) if r['iid'] == EID)
        self.assertEqual(row['values'][-1], 'pl_st_off')
        self.assertIn('quiet', row['tags'])


if __name__ == '__main__':
    unittest.main()
