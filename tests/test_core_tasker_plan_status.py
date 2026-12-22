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
        self.t._save_data_task_timer = 5000.0
        (e,) = self.t.plan_status()
        self.assertEqual((e['eid'], e['next_due'], e['rule_text'], e['note'], e['enabled'], e['last']),
                         ('job:autosave', 5000.0, 'alle 60 min', '', True, []))

    def test_off(self):
        self.t._save_data_task_timer = 0
        (e,) = self.t.plan_status()
        self.assertEqual((e['next_due'], e['note'], e['enabled']), (None, 'aus', False))

    def test_last_ok_and_error(self):
        self.t._save_data_task_timer = 1.0
        with mock.patch.object(ct.POPT_CFG, 'load_guiPARM_main', return_value={'param_autosave': 30}), \
                mock.patch.object(ct.time, 'time', return_value=2000.0):
            self.t._save_all_data_task()
        (e,) = self.t.plan_status()
        self.assertEqual((self.h.saves, e['last'], e['rule_text'], e['next_due']),
                         (1, [dict(ts=2000.0, result='ok', reason='')], 'alle 30 min', 2000.0 + 30 * 60))
        self.h.fail = True
        self.t._save_data_task_timer = 1.0
        with mock.patch.object(ct.time, 'time', return_value=3000.0), self.assertRaises(OSError):
            self.t._save_all_data_task()
        (e,) = self.t.plan_status()
        self.assertEqual((e['last'][0]['ts'], e['last'][0]['result']), (3000.0, 'error'))
        self.assertIn('disk full', e['last'][0]['reason'])


if __name__ == '__main__':
    unittest.main()
