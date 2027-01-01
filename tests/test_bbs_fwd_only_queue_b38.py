"""
B38 (audit N3/D5, user: "Forward-Auslöser je Partner einstellbar (immer / nur bei Queue), Standard immer"): the partner
switch fwd_only_queue - off (factory, kept) the plan calls always (to fetch); on a planned call and its catch-up are
skipped while no PN / bulletin waits for the partner (planner reason queue_empty); the sysop's start always goes.
Every point with its counter test. Invented calls only.
"""
import cli  # noqa: F401  (import order)
import unittest
from unittest.mock import MagicMock, patch

from bbs import bbs_fwd_backoff as bo


def _bbs(pcfg=None, queue=None):
    from bbs.bbs_main import BBS
    b = BBS.__new__(BBS)
    b._fwd_cfg = {'MD2BBS': dict({'dest_call': 'MD2BBS-1'}, **(pcfg or {}))}
    b._fwd_BBS_q = {'MD2BBS': {'bbs_fwd_q': queue or {}}}
    return b


class Wanted(unittest.TestCase):
    def test_always_by_default(self):
        self.assertTrue(_bbs().fwd_slot_wanted('MD2BBS'))
        from cfg.default_config import getNew_BBS_FWD_cfg
        self.assertIs(getNew_BBS_FWD_cfg()['fwd_only_queue'], False)

    def test_only_queue(self):
        on = {'fwd_only_queue': True}
        self.assertFalse(_bbs(on).fwd_slot_wanted('MD2BBS'))
        self.assertFalse(_bbs(on).fwd_slot_wanted('md2bbs-1'))
        for flag in ('F', 'S=', 'SW', '$'):
            with self.subTest(flag=flag):
                self.assertTrue(_bbs(on, {'1': {'flag': flag}}).fwd_slot_wanted('MD2BBS'))

    def test_counter_entries_not_waiting_and_odd_values(self):
        on = {'fwd_only_queue': True}
        for flag in ('H', 'S+', 'S-', 'DL'):
            with self.subTest(flag=flag):
                self.assertFalse(_bbs(on, {'1': {'flag': flag}}).fwd_slot_wanted('MD2BBS'))
        self.assertTrue(_bbs({'fwd_only_queue': 1}).fwd_slot_wanted('MD2BBS'))     # 1 is no True: as before
        self.assertTrue(_bbs(on).fwd_slot_wanted('MD9BBS'))                         # no partner: the old way


class Scheduler(unittest.TestCase):
    def tasker(self, wanted):
        from schedule.popt_sched_tasker import PoPTSchedule_Tasker
        tasker = PoPTSchedule_Tasker.__new__(PoPTSchedule_Tasker)
        tasker.auto_connections = {}
        tasker._port_handler = MagicMock()
        tasker._port_handler.get_bbs.return_value.fwd_slot_wanted = wanted
        return tasker

    def test_planned_slot_skipped_by_hand_goes(self):
        from schedule import popt_sched_tasker as st
        sched = MagicMock()
        sched.is_schedule.return_value = True
        tasker = self.tasker(lambda call: False)
        with patch.object(bo, 'BACKOFF', bo.FwdBackoff(lambda: 0.0)), \
                patch('schedule.popt_sched_tasker.AutoConnTask') as task_cls:
            task_cls.return_value.state_id, task_cls.return_value.e = 1, False
            conf = {'dest_call': 'MD2BBS-1'}
            self.assertEqual(tasker._start_AutoConnTask(conf, sched), st.REASON_QUEUE_EMPTY)
            task_cls.assert_not_called()
            self.assertIsNotNone(tasker._start_AutoConnTask(conf))             # by hand: always
            tasker.auto_connections.clear()
            tasker._port_handler.get_bbs.return_value.fwd_slot_wanted = lambda call: True
            self.assertIsNot(tasker._start_AutoConnTask(conf, sched), st.REASON_QUEUE_EMPTY)

    def test_history_says_queue_empty(self):
        from schedule import popt_sched_tasker as st
        from schedule.planner import SKIPPED
        tasker = self.tasker(lambda call: False)
        tasker._scheduled_tasks = {st.TASK_TYP_FWD: lambda conf, sched=None: st.REASON_QUEUE_EMPTY}
        sched = MagicMock(_next_run=1.0)
        self.assertEqual(tasker._run_task((sched, {'task_typ': st.TASK_TYP_FWD})), (SKIPPED, 'queue_empty'))
        with patch.object(bo, 'BACKOFF', bo.FwdBackoff(lambda: 0.0)):
            got = tasker._manual_task((sched, {'task_typ': st.TASK_TYP_FWD, 'dest_call': 'MD2BBS'}), restart=False)
        self.assertEqual(got, (SKIPPED, 'queue_empty'))                         # a catch-up is automatic

    def test_counter_old_or_failing_bbs_never_stops_the_plan(self):
        tasker = self.tasker(None)
        tasker._port_handler.get_bbs.return_value = object()                   # an older BBS: no such method
        self.assertTrue(tasker._fwd_wanted('MD2BBS'))
        tasker = self.tasker(MagicMock(side_effect=RuntimeError('x')))
        with self.assertLogs('PoPT', 'ERROR'):
            self.assertTrue(tasker._fwd_wanted('MD2BBS'))

    def test_reason_has_a_text(self):
        from cfg.string_tab_planner import STR_TABLE_PLANNER
        from schedule.plan_view import REASONS
        self.assertIn('queue_empty', REASONS)
        self.assertEqual(len([t for t in STR_TABLE_PLANNER['pl_rs_queue_empty'] if t]), 11)


class Model(unittest.TestCase):
    def test_field_greyed_with_no_connect_kept_until_off(self):
        from gui.bbs_gui.bbs_settings import partner_model as pm
        self.assertTrue(pm.field_states({'noConnect': False})['fwd_only_queue'])
        self.assertFalse(pm.field_states({'noConnect': True})['fwd_only_queue'])
        self.assertTrue(pm.field_states({'noConnect': True, 'fwd_only_queue': True})['fwd_only_queue'])

    def test_form_and_collect(self):
        from gui.bbs_gui.bbs_settings import partner_model as pm
        cfg = {'fwd_bbs_cfg': {'MD2BBS': {'dest_call': 'MD2BBS', 'port_id': 0}}}
        form = pm.form_from_cfg(cfg, 'MD2BBS')
        self.assertIs(form['fwd_only_queue'], False)
        new, _errors = pm.collect(cfg, 'MD2BBS', form)
        self.assertIs(new['fwd_bbs_cfg']['MD2BBS']['fwd_only_queue'], False)    # off = always, as before
        new, _errors = pm.collect(cfg, 'MD2BBS', dict(form, fwd_only_queue=True))
        self.assertIs(new['fwd_bbs_cfg']['MD2BBS']['fwd_only_queue'], True)


class Choice(unittest.TestCase):
    """ the partner tab: one choice call always / with mail / never over noConnect and fwd_only_queue (Tk) """

    def setUp(self):
        from test_bbs_settings_bs3 import _Base
        base = _Base('run')
        base.setUp()
        self.addCleanup(base.doCleanups)
        self.tab, self.cfg = base.tab, base.cfg
        self.tab._select('MD2BBS')
        self.combo = self.tab._call_combo

    def pick(self, i):
        self.combo.current(i)
        self.combo.event_generate('<<ComboboxSelected>>')
        self.tab.update()

    def test_always_with_mail_never(self):
        self.assertEqual(self.combo.current(), 0)
        self.pick(1)
        form = self.tab.form_now()
        self.assertEqual((form['noConnect'], form['fwd_only_queue']), (False, True))
        self.pick(2)
        form = self.tab.form_now()
        self.assertEqual((form['noConnect'], form['fwd_only_queue']), (True, True))      # never keeps the trigger
        self.assertIn('disabled', self.tab._btn_sched.state())
        self.pick(0)
        form = self.tab.form_now()
        self.assertEqual((form['noConnect'], form['fwd_only_queue']), (False, False))

    def test_counter_a_draft_or_a_load_moves_the_choice(self):
        self.tab._vars['noConnect'].set(True)                   # route audit 'pause partner' (draft_model)
        self.assertEqual(self.combo.current(), 2)
        self.cfg['fwd_bbs_cfg']['MD4BBS']['fwd_only_queue'] = True
        self.tab._select('MD4BBS')
        self.assertEqual(self.combo.current(), 1)


if __name__ == '__main__':
    unittest.main()
