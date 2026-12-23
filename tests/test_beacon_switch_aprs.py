"""GUI-103 (2), user's choice 22.12.: the global beacon switch ('gui_cfg_beacon') holds the APRS beacons too
(one switch for all own beacons). Calls are free inventions (MD<n>xxx)."""
import cli  # noqa: F401  (import order: avoids circular imports)
import unittest
from unittest import mock

from schedule import popt_sched_tasker
from schedule.popt_sched_tasker import TASK_TYP_APRS_BEACON
from tests.test_schedule_must_fixes import FakeCfg


class SwitchCfg(FakeCfg):
    def __init__(self):
        super().__init__([])
        self.switch = True

    def get_guiPARM_main_param_by_key(self, key):
        return self.switch if key == 'gui_cfg_beacon' else True


def aprs_conf():
    return {'task_typ': TASK_TYP_APRS_BEACON, 'be_enabled': True, 'be_from': 'MD1XXX', 'be_ports': [1]}


class AprsSwitchTest(unittest.TestCase):
    def setUp(self):
        self.cfg = SwitchCfg()
        p = mock.patch.object(popt_sched_tasker, 'POPT_CFG', self.cfg)
        p.start()
        self.addCleanup(p.stop)
        self.tasker = popt_sched_tasker.PoPTSchedule_Tasker(mock.Mock())

    def test_bs01_switch_off_holds_aprs_beacon(self):
        self.cfg.switch = False
        with mock.patch.object(self.tasker, '_dx_blocked') as dx:
            self.assertIsNone(self.tasker._start_aprs_BeaconTask(aprs_conf()))
        dx.assert_not_called()                                  # returned before anything else
        self.assertEqual(self.tasker._gate_reason(TASK_TYP_APRS_BEACON, aprs_conf()), 'beacon_switch_off')

    def test_bs02_switch_on_passes(self):
        self.assertNotEqual(self.tasker._gate_reason(TASK_TYP_APRS_BEACON, aprs_conf()), 'beacon_switch_off')
        with mock.patch.object(self.tasker, '_dx_blocked', return_value=[1]) as dx:
            self.tasker._start_aprs_BeaconTask(aprs_conf())
        dx.assert_called_once()                                 # went past the switch


if __name__ == '__main__':
    unittest.main()
