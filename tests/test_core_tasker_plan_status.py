"""DEV-Core for PRIO 69 S3 (SCHEDULER>CORE-1): core tasker plan_status() shows the autosave to the planner:
next due, rule text, off when the timer is 0, last result ok/error from _save_all_data_task."""
import unittest
from unittest import mock

import cli  # noqa: F401  (import order: avoids circular imports)
from core import core_tasker as ct
from core.core_tasker import PoPTCoreTasker


class _Handler:
    def __init__(self):
        self.is_running = True
        self.saves = 0
        self.fail = False

    def save_popt_data(self, background=False):
        self.background = background
        if self.fail:
            raise OSError('disk full')
        self.saves += 1


class TestPlanStatus(unittest.TestCase):
    def setUp(self):
        self.h = _Handler()
        self.t = PoPTCoreTasker(self.h, gui_app=True)      # no own thread
        self.t._parm_save_data_task_timer = 60

    def test_entry_before_first_save(self):
        self.t._save_data_task_timer = 5000.0           # monotonic deadline, shown as wall clock time
        with mock.patch.object(ct.time, 'monotonic', return_value=4000.0), \
                mock.patch.object(ct.time, 'time', return_value=1000.0):
            (e,) = self.t.plan_status()
        self.assertEqual((e['eid'], e['next_due'], e['rule_text'], e['note'], e['enabled'], e['last']),
                         ('job:autosave', 2000.0, 'alle 60 min', '', True, []))

    def test_off(self):
        self.t._save_data_task_timer = 0
        (e,) = self.t.plan_status()
        self.assertEqual((e['next_due'], e['note'], e['enabled']), (None, 'aus', False))

    def test_last_ok_and_error(self):
        self.t._save_data_task_timer = 1.0
        with mock.patch.object(ct.POPT_CFG, 'load_guiPARM_main', return_value={'param_autosave': 30}), \
                mock.patch.object(ct.time, 'time', return_value=2000.0), \
                mock.patch.object(ct.time, 'monotonic', return_value=10.0):
            self.t._save_all_data_task()
            (e,) = self.t.plan_status()
        self.assertEqual((self.h.saves, e['last'], e['rule_text'], e['next_due']),
                         (1, [dict(ts=2000.0, result='ok', reason='')], 'alle 30 min', 2000.0 + 30 * 60))
        self.h.fail = True
        self.t._save_data_task_timer = 1.0
        with mock.patch.object(ct.time, 'time', return_value=3000.0), \
                mock.patch.object(ct.time, 'monotonic', return_value=20.0), self.assertRaises(OSError):
            self.t._save_all_data_task()
        (e,) = self.t.plan_status()
        self.assertEqual((e['last'][0]['ts'], e['last'][0]['result']), (3000.0, 'error'))
        self.assertIn('disk full', e['last'][0]['reason'])



class TestAutosaveClock(unittest.TestCase):
    """ bug hunt 'storage and rights' 22.12.: the autosave deadline is monotonic, 0 = off, a failed save waits """
    def setUp(self):
        self.h = _Handler()
        self.t = PoPTCoreTasker(self.h, gui_app=True)
        self.t._parm_save_data_task_timer = 60
        self.mono = [1000.0]
        self.wall = [1_800_000_000.0]
        self._p = [mock.patch.object(ct.time, 'monotonic', side_effect=lambda: self.mono[0]),
                   mock.patch.object(ct.time, 'time', side_effect=lambda: self.wall[0]),
                   mock.patch.object(ct.POPT_CFG, 'load_guiPARM_main', return_value={'param_autosave': 60})]
        for p in self._p:
            p.start()
        self.addCleanup(lambda: [p.stop() for p in self._p])
        self.t._save_data_task_timer = self.t._get_save_data_task_timer()

    def test_wall_clock_step_back_does_not_hold_the_autosave(self):
        self.wall[0] -= 3600                    # NTP steps back one hour
        self.mono[0] += 3601
        self.t._save_all_data_task()
        self.assertEqual(self.h.saves, 1)

    def test_wall_clock_step_forward_does_not_save_early(self):
        self.wall[0] += 7200
        self.mono[0] += 60
        self.t._save_all_data_task()
        self.assertEqual(self.h.saves, 0)

    def test_zero_means_off(self):
        for value in (0, '0', None, 'x', -5):
            self.t._parm_save_data_task_timer = value
            self.t._save_data_task_timer = self.t._get_save_data_task_timer()
            self.assertEqual(self.t._save_data_task_timer, 0, value)
            self.mono[0] += 10
            self.t._save_all_data_task()
            (e,) = self.t.plan_status()
            self.assertFalse(e['enabled'])
        self.assertEqual(self.h.saves, 0)

    def test_failed_save_waits_before_the_next_try(self):
        self.h.fail = True
        self.mono[0] += 3601
        with self.assertRaises(OSError):
            self.t._save_all_data_task()
        self.mono[0] += 2                       # next 2 s round: not again
        self.t._save_all_data_task()
        self.mono[0] += ct.AUTOSAVE_RETRY_S
        self.h.fail = False
        self.t._save_all_data_task()
        self.assertEqual(self.h.saves, 1)

    def test_failed_save_with_short_interval_uses_the_interval(self):
        self.t._parm_save_data_task_timer = 1
        self.t._save_data_task_timer = self.t._get_save_data_task_timer()
        self.h.fail = True
        self.mono[0] += 61
        with self.assertRaises(OSError):
            self.t._save_all_data_task()
        self.assertAlmostEqual(self.t._save_data_task_timer - self.mono[0], 60.0)      # interval < retry time


if __name__ == '__main__':
    unittest.main()
