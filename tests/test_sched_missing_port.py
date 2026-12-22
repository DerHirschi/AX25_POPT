"""Hunt R42: a beacon / APRS beacon whose port is gone (deleted, not started) is SKIPPED 'no_ports'; before,
send_UI dropped it without a word and the planner history said OK. Calls are free inventions (MD<n>xxx)."""
import cli  # noqa: F401  (import order: avoids circular imports)
import unittest
from unittest import mock

from schedule import popt_sched_tasker as PT
from schedule.popt_sched import getNew_schedule_config as new_cfg
from tests.test_beacon_switch_aprs import SwitchCfg, aprs_conf
from tests.test_schedule_must_fixes import beacon


class MissingPortTest(unittest.TestCase):
    def setUp(self):
        p = mock.patch.object(PT, 'POPT_CFG', SwitchCfg())
        p.start()
        self.addCleanup(p.stop)
        self.core = mock.Mock()
        self.core.get_all_port_ids.return_value = [0, 2]
        self.core.api.get_dx_mode.return_value = None
        self.tasker = PT.PoPTSchedule_Tasker(self.core)

    def test_mp01_beacon_port_gone(self):
        conf = dict(beacon(1), port_id=1)
        with mock.patch.object(PT, 'BeaconTask') as bt:
            self.assertEqual(self.tasker._start_BeaconTask(conf), PT.REASON_NO_PORTS)
            bt.assert_not_called()
            self.assertIsNone(self.tasker._start_BeaconTask(dict(conf, port_id=2)))
            bt.return_value.send_it.assert_called_once()

    def test_mp02_aprs_only_known_ports(self):
        with mock.patch.object(PT, 'APRSbeaconTask') as at:
            self.assertEqual(self.tasker._start_aprs_BeaconTask(dict(aprs_conf(), be_ports=[1, 5])), PT.REASON_NO_PORTS)
            at.assert_not_called()
            self.tasker._start_aprs_BeaconTask(dict(aprs_conf(), be_ports=[1, 2]))
            self.assertEqual(at.call_args[0][1]['be_ports'], [2])

    def test_mp03_history_says_skipped(self):
        conf = dict(beacon(1), port_id=1, scheduler_cfg=new_cfg(intervall=10))
        sched = mock.Mock(_next_run=1.0)
        self.tasker._scheduled_tasks[PT.TASK_TYP_BEACON] = lambda c, s=None: PT.REASON_NO_PORTS
        self.assertEqual(self.tasker._run_task((sched, conf)), (PT.SKIPPED, PT.REASON_NO_PORTS))
        self.assertEqual(self.tasker._manual_result(PT.TASK_TYP_BEACON, PT.REASON_NO_PORTS, 'gate'),
                         (PT.SKIPPED, PT.REASON_NO_PORTS))

    def test_mp04_core_without_port_list(self):
        self.core.get_all_port_ids.side_effect = AttributeError('old core')
        with self.assertLogs('PoPT', 'ERROR'):
            self.assertIsNone(self.tasker._known_port_ids())
        self.tasker._port_handler = object()
        self.assertIsNone(self.tasker._known_port_ids())


if __name__ == '__main__':
    unittest.main()
