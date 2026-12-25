"""
R63 (Fern-GUI S2): the planner window's way to the core - sched.plan, sched.history, sched.trigger, sched.suspend,
sched.resume, sched.set_options (schedule/sched_ui_port.py). Fake core and planner, no Tk. Inventions only
(MD<n>xxx).
"""
import unittest
from types import SimpleNamespace
from unittest import mock

import schedule.sched_ui_port as S
from core.ui_port import COMMANDS, QUERIES
from core.ui_port.jobs import JobFailed
from test_sched_ui_port import FakePlanner, _core, _entry


class TestPlanQueries(unittest.TestCase):
    def test_roles_and_local_only(self):
        for name in ('sched.plan', 'sched.history'):
            self.assertEqual((QUERIES[name].role, QUERIES[name].local_only), ('operator', True), name)
        for name in ('sched.trigger', 'sched.suspend', 'sched.resume'):
            self.assertEqual((COMMANDS[name].role, COMMANDS[name].local_only), ('operator', True), name)
        self.assertEqual((COMMANDS['sched.set_options'].role, COMMANDS['sched.set_options'].local_only),
                         ('admin', True))

    def test_plan(self):
        pl = FakePlanner([_entry('b1'), _entry('f1', kind='fwd')])
        got = S._plan(_core(pl))
        self.assertEqual((got['available'], got['running'], got['generation'], got['gui_refresh_s'],
                          got['history_max']), (True, True, 7, 2, 500))
        self.assertEqual([e['eid'] for e in got['entries']], ['b1', 'f1'])
        pl.ticking = False
        self.assertFalse(S._plan(_core(pl))['running'])
        none = S._plan(_core(None))
        self.assertEqual((none['available'], none['entries']), (False, []))

    def test_history(self):
        pl = FakePlanner([])
        pl.hist = [{'ts': 3.0, 'eid': 'b1'}, {'ts': 2.0, 'eid': 'b1'}]
        self.assertEqual(S._history(_core(pl), 1), [{'ts': 3.0, 'eid': 'b1'}])
        self.assertEqual(S._history(_core(None), 5), [])
        for bad in (0, S.HISTORY_MAX + 1):
            with self.assertRaises(ValueError):
                S._history(_core(pl), bad)


class TestCommands(unittest.TestCase):
    def setUp(self):
        S._triggered.clear()
        self.addCleanup(S._triggered.clear)
        self.pl = FakePlanner([_entry('b1')])
        self.core = _core(self.pl)
        self.sec = mock.Mock()
        patch = mock.patch('core.security.get_security', return_value=self.sec)
        patch.start()
        self.addCleanup(patch.stop)

    def test_trigger_known_eid_audit_and_gap(self):
        S._trigger(self.core, 'b1')
        self.assertEqual(self.pl.calls, [('trigger', 'b1', 'gui')])
        self.sec.audit.assert_called_once_with('sched', 'trigger', by='gui', eid='b1', kind='beacon')
        with self.assertRaises(JobFailed) as ex:                    # the gap: not again at once
            S._trigger(self.core, 'b1')
        self.assertIn('sched_trigger_wait', str(ex.exception))
        self.assertEqual(len(self.pl.calls), 1)
        with mock.patch.object(S.time, 'monotonic', return_value=S.time.monotonic() + S.TRIGGER_GAP_S + 1):
            S._trigger(self.core, 'b1')
        self.assertEqual(len(self.pl.calls), 2)

    def test_trigger_refused(self):
        for eid, part in (('nope', 'sched_unknown_eid'), ('', 'sched_bad_eid'), ('x' * 200, 'sched_bad_eid')):
            with self.assertRaises(JobFailed) as ex:
                S._trigger(self.core, eid)
            self.assertIn(part, str(ex.exception))
        with self.assertRaises(JobFailed):
            S._trigger(_core(None), 'b1')
        self.assertIsNone(self.pl.calls)
        self.sec.audit.assert_not_called()
        self.pl.answer = (False, 'gate_closed')
        with self.assertRaises(JobFailed) as ex:
            S._trigger(self.core, 'b1')
        self.assertEqual(str(ex.exception), 'sched_trigger_refused: gate_closed')

    def test_suspend_resume(self):
        S._suspend(self.core, 'b1', 0.0)
        S._suspend(self.core, 'b1', 1800000000.0)
        S._resume(self.core, 'b1')
        self.assertEqual(self.pl.calls, [('suspend', 'b1', None, 'gui'), ('suspend', 'b1', 1800000000.0, 'gui'),
                                         ('resume', 'b1', 'gui')])
        with self.assertRaises(JobFailed):
            S._resume(self.core, 'nope')

    def test_set_options_all_or_nothing(self):
        saved, applied = [], []
        self.core.get_scheduled_tasker = lambda: SimpleNamespace(get_planner=lambda: self.pl,
                                                                 apply_planner_cfg=lambda: applied.append(1))
        cfg = mock.Mock()
        cfg.get_planner_cfg.return_value = {'history_max': 800}
        cfg.set_planner_cfg.side_effect = saved.append
        with mock.patch('cfg.popt_config.POPT_CFG', cfg):
            for bad in ({'history_max': 10}, {'history_max': '600'}, {'log_skips': 1}, {'nope': True},
                        {'status_next': True, 'gui_refresh_s': 99}):
                with self.subTest(bad), self.assertRaises(JobFailed) as ex:
                    S._set_options(self.core, bad)
                self.assertIn('sched_bad_options', str(ex.exception))
            self.assertEqual((saved, applied), ([], []))            # nothing changed
            cfg.request_save.assert_not_called()
            S._set_options(self.core, {'status_next': True, 'history_max': 1200, 'history_file_max_kb': 512})
        self.assertEqual((saved[0]['status_next'], saved[0]['history_max'], saved[0]['history_file_max_kb']),
                         (True, 1200, 512))
        cfg.request_save.assert_called_once_with()
        self.assertEqual(applied, [1])
        self.sec.audit.assert_called_once_with(
            'sched', 'set_options', by='gui', keys='history_file_max_kb,history_max,status_next',
            cmd_enabled_old=False, cmd_enabled_new=False, history_file_old=False, history_file_new=False,
            log_skips_old=True, log_skips_new=True, status_next_old=False, status_next_new=True)

    def test_set_options_audits_cmd_enabled_old_and_new(self):
        cfg = mock.Mock()
        cfg.get_planner_cfg.return_value = {'cmd_enabled': False}
        with mock.patch('cfg.popt_config.POPT_CFG', cfg):
            S._set_options(self.core, {'cmd_enabled': True})
        detail = self.sec.audit.call_args[1]
        self.assertEqual((detail['cmd_enabled_old'], detail['cmd_enabled_new']), (False, True))


class TestSecurity315(unittest.TestCase):
    """ KOORDINATION>PLAN-WIZARD-28 (Security 315): CMD entries run at once only for admin; suspend 'until' 0 or
    now .. now + 1 year; sched.history slow """

    def setUp(self):
        S._triggered.clear()
        self.addCleanup(S._triggered.clear)
        self.pl = FakePlanner([_entry('c1', kind='CMD', title='Shell'), _entry('b1')])
        self.core = _core(self.pl)
        patch = mock.patch('core.security.get_security', return_value=mock.Mock())
        patch.start()
        self.addCleanup(patch.stop)

    def test_cmd_entry_only_for_admin(self):
        from test_ui_port_s2_facade import cid
        self.assertTrue(COMMANDS['sched.trigger'].with_client)
        for client in (cid(self.core, role='operator'), '', 'nobody'):
            with self.subTest(client), self.assertRaises(JobFailed) as ex:
                S._trigger(self.core, 'c1', client=client)
            self.assertIn('sched_trigger_admin', str(ex.exception))
        self.assertIsNone(self.pl.calls)
        S._trigger(self.core, 'b1', client=cid(self.core, role='operator'))        # others: operator as before
        S._trigger(self.core, 'c1', client=cid(self.core, role='admin'))
        self.assertEqual([c[1] for c in self.pl.calls], ['b1', 'c1'])

    def test_suspend_until_bounds(self):
        now = S.time.time()
        for bad in (now - 60, now + S.SUSPEND_MAX_S + 3600, -1.0):
            with self.subTest(bad), self.assertRaises(JobFailed) as ex:
                S._suspend(self.core, 'b1', bad)
            self.assertIn('sched_bad_until', str(ex.exception))
        self.assertIsNone(self.pl.calls)
        S._suspend(self.core, 'b1', 0.0)
        S._suspend(self.core, 'b1', now + 3600)
        self.assertEqual([c[2] for c in self.pl.calls], [None, now + 3600])

    def test_history_is_slow(self):
        self.assertTrue(QUERIES['sched.history'].slow)
        self.assertFalse(QUERIES['sched.plan'].slow)


class TestWindowHelpers(unittest.TestCase):
    def test_reason_and_typed_options(self):
        from gui.planner import window as w
        self.assertEqual(w.command_reason('sched_trigger_refused: gate_closed'), 'gate_closed')
        self.assertEqual(w.command_reason('sched_unknown_eid: no such entry'), 'sched_unknown_eid: no such entry')
        self.assertEqual(w.typed_options({'history_max': ' 600', 'log_skips': True, 'catchup_max_min': 'x'}),
                         {'history_max': 600, 'log_skips': True, 'catchup_max_min': 'x'})


if __name__ == '__main__':
    unittest.main()
