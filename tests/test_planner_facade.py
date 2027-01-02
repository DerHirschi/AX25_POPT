import cli  # noqa: F401  (import order: avoids circular imports)
"""
PRIO 69 S2: the scheduler tasker is a facade over the planner (TESTMATRIX_S0_S2.md §3, F-xx). The send times are
proven unchanged by tests/test_schedule_golden.py (the same Recorder is used here); this file checks what is new:
one planner entry per queue task, the history with reasons (S-08), manual starts, suspend, DX mode. MD<n>XXX calls.
"""
import os
import re
import unittest
from unittest import mock

try:
    from test_schedule_golden import (BerlinTZ, FakeCfg, Recorder, aprs_beacon, beacon, fwd, mail, new_cfg,
                                      FakeDxQuiet)
except ImportError:                                     # run as tests.test_planner_facade
    from tests.test_schedule_golden import (BerlinTZ, FakeCfg, Recorder, aprs_beacon, beacon, fwd, mail, new_cfg,
                                            FakeDxQuiet)
from schedule import planner as P
from schedule import popt_sched_tasker as pst

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class FacadeTest(BerlinTZ):
    START = (2026, 12, 22, 10, 0, 0)

    def rec(self, cfg, fwds=(), dx=None):
        rec = Recorder(cfg, self.ts(*self.START), fwds)
        rec.tasker._port_handler.api.get_dx_mode.return_value = dx
        self.addCleanup(rec.stop)
        return rec

    def configs(self):
        return FakeCfg(beacons=[beacon('BEACON', new_cfg(intervall=10)),
                                beacon('INFO', new_cfg(intervall=30), port_id=2)],
                       aprs={'MD3XXX-10': aprs_beacon('MD3XXX-10', new_cfg(intervall=20))},
                       mails=[mail('Wetter', new_cfg(intervall=60))])

    def test_f01_api_unchanged(self):
        for name in ('insert_scheduler_Task', 'reinit_beacon_tasks', 'reinit_aprs_beacon_tasks', 'reinit_SchedMail_tasks',
                     'init_SchedMail_tasks', 'del_scheduler_Task', 'del_scheduler_Task_by_Typ',
                     'start_scheduler_Task_manual', 'tasker'):
            self.assertTrue(callable(getattr(pst.PoPTSchedule_Tasker, name)), name)

    def test_f04_entries_one_per_task(self):
        rec = self.rec(self.configs(), fwds=[fwd('MD2BBS', new_cfg(intervall=15))])
        rec.run(2)
        rows = {r['eid']: r for r in rec.tasker.planner.upcoming(50, now=rec.clock.t)}
        self.assertEqual(set(rows), {'beacon:1:MD1XXX>BEACON', 'beacon:2:MD1XXX>INFO', 'aprs:MD3XXX-10',
                                     'fwd:MD2BBS', next(e for e in rows if e.startswith('automail:'))})
        self.assertEqual(rows['aprs:MD3XXX-10']['port_ids'], (1, 3))
        self.assertEqual(rows['aprs:MD3XXX-10']['kind'], P.KIND_APRS)
        self.assertEqual(rows['fwd:MD2BBS']['kind'], P.KIND_FWD)
        self.assertEqual(rows['beacon:1:MD1XXX>BEACON']['next_due'], self.ts(2026, 12, 22, 10, 10, 1))
        self.assertEqual(rows['beacon:1:MD1XXX>BEACON']['rule_text'], 'alle 10 min')

    def test_f11_history_one_record_per_run(self):
        rec = self.rec(self.configs())
        log = rec.run(3700)
        hist = rec.tasker.planner.history(500)
        self.assertEqual(len([r for r in hist if r['result'] == P.OK]), len(log))
        by_eid = {}
        for r in hist:
            by_eid.setdefault(r['eid'], []).append(r)
        self.assertEqual(len(by_eid['beacon:1:MD1XXX>BEACON']), 6)
        self.assertEqual(by_eid['beacon:1:MD1XXX>BEACON'][0]['target'], 'BEACON')

    def test_f03_gate_reason_once_per_due_date(self):
        cfg = self.configs()
        cfg.beacon_switch = False
        rec = self.rec(cfg)
        rec.run(1900)                                    # 3 due dates of BEACON pass while the switch is off
        skipped = rec.tasker.planner.history(500, eid='beacon:1:MD1XXX>BEACON')
        self.assertEqual([(r['result'], r['reason']) for r in skipped], [(P.SKIPPED, 'beacon_switch_off')])
        cfg.beacon_switch = True
        rec.run(3)
        self.assertEqual(rec.tasker.planner.history(1, eid='beacon:1:MD1XXX>BEACON')[0]['result'], P.OK)

    def test_f03_other_reasons(self):
        # R83-1 C18: a beacon switched off in its settings is an entry 'off' now, no 'disabled' record
        # (tests/test_planner_beacon_off_r83_1.py)
        for kw, reason in (({'own_call': 'NOCALL'}, 'nocall'), ({'dest_call': ''}, 'no_dest')):
            with self.subTest(reason):
                rec = self.rec(FakeCfg([beacon('BEACON', new_cfg(intervall=10), **kw)]))
                rec.run(700)
                self.assertEqual(rec.tasker.planner.history(5)[0]['reason'], reason)

    def test_f05_fwd(self):
        rec = self.rec(FakeCfg(), fwds=[fwd('MD2BBS', new_cfg(intervall=10), max_conn=0)])
        busy = mock.Mock(crone=mock.Mock(return_value=True))
        rec.tasker.auto_connections['MD2BBS'] = busy
        rec.run(700)
        self.assertEqual(rec.tasker.planner.history(5)[0]['reason'], 'fwd_running')
        del rec.tasker.auto_connections['MD2BBS']
        pst.AutoConnTask.side_effect = lambda ph, conf: mock.Mock(state_id=0, e=True)      # connect fails
        rec.run(3)
        self.assertEqual(rec.tasker.planner.history(1)[0]['reason'], 'conn_not_started')

    def test_f06_mail_without_bbs(self):
        rec = self.rec(FakeCfg(mails=[mail('Wetter', new_cfg(intervall=10))]))
        rec.tasker._port_handler.get_bbs.return_value = None
        rec.run(700)
        self.assertEqual(rec.tasker.planner.history(1)[0]['reason'], 'no_bbs')

    def test_mail_result_of_bbs(self):
        """ DEV-BBS a7f6366c: send_scheduled_mail -> mid / '' / False; None (older BBS) counts as OK """
        for ret, want in ((17, (P.OK, '')), ('', (P.SKIPPED, 'empty_mail')), (False, (P.ERROR, 'store')),
                          (None, (P.OK, ''))):
            with self.subTest(ret=ret):
                rec = self.rec(FakeCfg(mails=[mail('Wetter', new_cfg(intervall=10))]))
                rec.tasker._port_handler.get_bbs.return_value.send_scheduled_mail.side_effect = \
                    lambda conf, r=ret: r
                rec.run(700)
                h = rec.tasker.planner.history(1)[0]
                self.assertEqual((h['result'], h['reason']), want)

    def test_planner_cfg_from_popt_cfg(self):
        """ DEV-Config fa31658e: POPT_CFG.get_planner_cfg(); without it the planner defaults """
        cfg = FakeCfg([beacon('BEACON', new_cfg(intervall=10))])
        rec = self.rec(cfg)
        self.assertEqual(rec.tasker.planner.cfg(), P.getNew_planner_cfg())
        cfg.get_planner_cfg = lambda: {'history_max': 50, 'log_skips': False}
        rec.tasker.reinit_beacon_tasks()
        self.assertEqual((rec.tasker.planner.cfg()['history_max'], rec.tasker.planner.cfg()['log_skips']), (50, False))
        cfg.get_planner_cfg = mock.Mock(side_effect=RuntimeError('broken cfg'))
        rec.tasker.reinit_beacon_tasks()                       # logged, the scheduler goes on
        self.assertEqual(len(rec.tasker._tasks_snapshot()), 1)

    def test_dx_mode_in_history(self):
        rec = self.rec(FakeCfg([beacon('BEACON', new_cfg(intervall=10))]), dx=FakeDxQuiet(ports={1}))
        log = rec.run(700)
        self.assertEqual(log, [])
        self.assertEqual(rec.tasker.planner.history(1)[0]['reason'], pst.REASON_DX_MODE)

    def test_f12_manual_start_via_facade_and_planner(self):
        rec = self.rec(FakeCfg([beacon('BEACON', new_cfg(intervall=10))]))
        rec.run(2)
        rec.clock.t += 100
        conf = rec.tasker._tasks_snapshot()[0][1]
        rec.tasker.start_scheduler_Task_manual(conf)
        self.assertEqual([k for _, _, k in rec.log], ['BEACON'])
        self.assertEqual(rec.tasker.planner.history(1)[0]['trigger'], 'manual')
        rec.clock.t += 100
        self.assertEqual(rec.tasker.planner.trigger_now('beacon:1:MD1XXX>BEACON', by='gui'), (True, ''))
        self.assertEqual([k for _, _, k in rec.log], ['BEACON', 'BEACON'])
        self.assertEqual(rec.tasker.planner.history(1)[0]['trigger'], 'manual:gui')
        # the plan starts again from the manual run, as before (G-14: PoPTSchedule.manual_trigger)
        self.assertAlmostEqual(rec.tasker.planner.entry('beacon:1:MD1XXX>BEACON')['next_due'],
                               rec.clock.t + 600, delta=1.0)

    def test_suspend_skips_and_moves_on(self):
        rec = self.rec(FakeCfg([beacon('BEACON', new_cfg(intervall=10))]))
        rec.run(2)
        rec.tasker.planner.suspend('beacon:1:MD1XXX>BEACON', until=rec.clock.t + 1250)
        rec.run(1300)
        self.assertEqual(rec.log, [])
        self.assertEqual([r['reason'] for r in rec.tasker.planner.history(5)], [P.REASON_SUSPENDED])   # once per row
        rec.run(600)
        self.assertEqual([self.fmt(t)[11:19] for t, _, _ in rec.log], ['10:30:01'])   # on the old grid

    def test_reinit_keeps_history_and_counts(self):
        cfg = self.configs()
        rec = self.rec(cfg)
        rec.run(700)
        before = rec.tasker.planner.entry('beacon:1:MD1XXX>BEACON')['run_count']
        rec.tasker.reinit_beacon_tasks()
        rec.run(3)
        e = rec.tasker.planner.entry('beacon:1:MD1XXX>BEACON')
        self.assertEqual(e['run_count'], before)
        self.assertEqual(len(rec.tasker.planner.history(50, eid='beacon:1:MD1XXX>BEACON')), before)
        rec.tasker.del_scheduler_Task_by_Typ('BEACON')
        rec.run(3)
        self.assertIsNone(rec.tasker.planner.entry('beacon:1:MD1XXX>BEACON'))

    def test_same_beacon_twice(self):
        rec = self.rec(FakeCfg([beacon('BEACON', new_cfg(intervall=10)), beacon('BEACON', new_cfg(intervall=20))]))
        rec.run(2)
        self.assertEqual(sorted(r['eid'] for r in rec.tasker.planner.upcoming()),
                         ['beacon:1:MD1XXX>BEACON', 'beacon:1:MD1XXX>BEACON#2'])

    def test_f18_no_pipes_in_facade(self):
        pat = re.compile(r'\b(pipe|ext_process|subprocess|RUN_COMMAND|exec_cli|os\.system|popen)\b', re.I)
        with open(os.path.join(ROOT, 'schedule', 'popt_sched_tasker.py'), encoding='utf-8') as fh:
            self.assertEqual([ln for ln in fh if pat.search(ln)], [])


if __name__ == '__main__':
    unittest.main()
