"""
E13.19 (blackbox B13): a beacon while its port is down (the port is there, its device not - KISS TCP partner gone)
was dropped, and the planner history said 'ok'. Now SKIPPED 'port_down' ('port down, not sent'), nothing handed to
the port. Harness of tests/test_sched_missing_port. Invented calls (MD<n>xxx).
"""
import cli  # noqa: F401  (import order: avoids circular imports)
import unittest
from types import SimpleNamespace
from unittest import mock

from cfg.string_tab_planner import STR_TABLE_PLANNER
from schedule import plan_view
from schedule import popt_sched_tasker as PT
from schedule.popt_sched import getNew_schedule_config as new_cfg
from tests.test_beacon_switch_aprs import SwitchCfg
from tests.test_schedule_must_fixes import beacon


class PortDownTest(unittest.TestCase):
    def setUp(self):
        p = mock.patch.object(PT, 'POPT_CFG', SwitchCfg())
        p.start()
        self.addCleanup(p.stop)
        self.core = mock.Mock()
        self.core.get_all_port_ids.return_value = [0, 2]
        self.core.api.get_dx_mode.return_value = None
        self.ports = {0: SimpleNamespace(device_is_running=False), 2: SimpleNamespace(device_is_running=True)}
        self.core.port_manager.get_port_by_id.side_effect = self.ports.get
        self.tasker = PT.PoPTSchedule_Tasker(self.core)

    def test_port_down_not_sent(self):
        conf = dict(beacon(1), port_id=0)
        with mock.patch.object(PT, 'BeaconTask') as bt:
            self.assertEqual(self.tasker._start_BeaconTask(conf), PT.REASON_PORT_DOWN)
            bt.assert_not_called()
            self.assertIsNone(self.tasker._start_BeaconTask(dict(conf, port_id=2)))     # counter-check: up
            bt.return_value.send_it.assert_called_once()
            self.ports[0].device_is_running = True                                      # back: sent again
            self.assertIsNone(self.tasker._start_BeaconTask(conf))

    def test_history_says_skipped(self):
        conf = dict(beacon(1), port_id=0, scheduler_cfg=new_cfg(intervall=10))
        sched = mock.Mock(_next_run=1.0)
        self.tasker._scheduled_tasks[PT.TASK_TYP_BEACON] = lambda c, s=None: PT.REASON_PORT_DOWN
        self.assertEqual(self.tasker._run_task((sched, conf)), (PT.SKIPPED, PT.REASON_PORT_DOWN))
        self.assertEqual(self.tasker._manual_result(PT.TASK_TYP_BEACON, PT.REASON_PORT_DOWN, 'gate'),
                         (PT.SKIPPED, PT.REASON_PORT_DOWN))

    def test_unknown_state_is_not_down(self):
        self.core.port_manager.get_port_by_id.side_effect = RuntimeError('x')
        self.assertFalse(self.tasker._port_down(0))
        self.core.port_manager.get_port_by_id.side_effect = None
        self.core.port_manager.get_port_by_id.return_value = SimpleNamespace()        # no such attribute
        self.assertFalse(self.tasker._port_down(0))

    def test_text_in_eleven_languages(self):
        self.assertIn('port_down', plan_view.REASONS)
        texts = STR_TABLE_PLANNER['pl_rs_port_down']
        self.assertEqual(len(texts), 11)
        self.assertTrue(all(texts))


if __name__ == '__main__':
    unittest.main()
