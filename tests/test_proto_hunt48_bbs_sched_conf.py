"""Bug hunt R48 (DEV-Testwache, H48-BBS-1): the forward start of the BBS (start_autoFwd / start_man_autoFwd) asks
the scheduler for the task of the partner by EQUAL conf (popt_sched_tasker.start_scheduler_Task_manual:
task[1] == conf). Since 6dd82e523 the start conf carries 'via_node', the conf the BBS put into the scheduler at load
(_set_pms_fwd_schedule) does not: no task matches, start_autoFwd returns None for EVERY partner - the queue
(_exec_fwdQ_task -> 'connect failed'), 'Forward now' and the MAIL beacon start nothing. And the timed forward of a
partner with fwd_via_node runs the L2 way (no 'via_node' in its conf).
Real scheduler (PoPTSchedule_Tasker), bare BBS (object.__new__); invented calls MD<n>xxx."""
import cli  # noqa: F401  (import order)
import unittest
from unittest import mock

from bbs.bbs_main import BBS
from cfg.constant import TASK_TYP_FWD
from cfg.default_config import getNew_BBS_cfg, getNew_BBS_FWD_cfg
from schedule import popt_sched_tasker
from schedule.popt_sched import getNew_schedule_config


class FakeCfg:
    def get_Beacon_tasks(self):
        return []

    def get_APRS_beacon_cfg(self):
        return {}

    def get_BBS_AutoMail_cfg(self):
        return []

    def get_guiPARM_main_param_by_key(self, key):
        return True


class PortHandler:
    """ the two calls of popt_core the BBS uses, onto a real scheduler """
    def __init__(self, tasker):
        self._t = tasker

    def insert_SchedTask(self, sched_cfg, conf):
        self._t.insert_scheduler_Task(sched_cfg, conf)

    def start_SchedTask_man(self, conf):
        return self._t.start_scheduler_Task_manual(conf)

    def del_SchedTask_by_typ(self, typ):
        self._t.del_scheduler_Task_by_Typ(typ)


class TestStartMatchesScheduledTask(unittest.TestCase):
    def setUp(self):
        p = mock.patch.object(popt_sched_tasker, 'POPT_CFG', FakeCfg())
        p.start()
        self.addCleanup(p.stop)
        self.tasker = popt_sched_tasker.PoPTSchedule_Tasker(mock.Mock())
        self.started = []

        def start(conf, sched=None):
            self.started.append(dict(conf))
            return object()                 # an AutoConnTask stand-in
        self.tasker._scheduled_tasks[TASK_TYP_FWD] = start
        b = object.__new__(BBS)
        b._logTag = 'T: '
        b._pms_cfg = dict(getNew_BBS_cfg(), user='MD1BBS', auto_conn=True)
        b._fwd_cfg = {
            'MD2BBS': dict(getNew_BBS_FWD_cfg(), dest_call='MD2BBS', port_id=0),                      # L2 partner
            'MD6BOX': dict(getNew_BBS_FWD_cfg(), dest_call='MD6BOX-8', port_id=3, fwd_via_node=True,
                           reverseFWD=True, scheduler_cfg=getNew_schedule_config(intervall=30)),
        }
        b._port_handler = PortHandler(self.tasker)
        b._new_man_FWD_wait_t = 0
        b._set_pms_fwd_schedule()           # as at load (BBS.__init__ / _reinit)
        self.bbs = b

    def test_forward_now_starts_the_l2_partner(self):
        self.assertIsNotNone(self.bbs.start_autoFwd('MD2BBS', force=True))
        self.assertEqual([c['dest_call'] for c in self.started], ['MD2BBS'])

    def test_forward_now_starts_the_via_node_partner_over_the_node(self):
        self.assertIsNotNone(self.bbs.start_autoFwd('MD6BOX', force=True))
        self.assertEqual(len(self.started), 1)
        self.assertIs(self.started[0].get('via_node'), True)

    def test_start_all_starts_every_partner(self):
        self.bbs.start_man_autoFwd()
        self.assertEqual(sorted(c['dest_call'] for c in self.started), ['MD2BBS', 'MD6BOX-8'])

    def test_scheduled_run_of_a_via_node_partner_goes_over_the_node(self):
        confs = [conf for _sched, conf in self.tasker._tasks_snapshot() if conf.get('dest_call') == 'MD6BOX-8']
        self.assertEqual(len(confs), 1)
        self.assertIs(confs[0].get('via_node'), True)


if __name__ == '__main__':
    unittest.main()
