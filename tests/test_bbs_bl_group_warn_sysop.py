"""B13 (Lücken-Audit R42): the PRIO 58d warning 'group member got no bulletin from another member in 30 days'
reached no one (no caller of get_bbs_bl_group_warnings). Now checked once a day in the BBS worker and sent to
the sysop as a PN; the same warning again only after a week. Calls invented (MD<n>xxx)."""
import cli  # noqa: F401  (import order)
import unittest
from unittest import mock

from bbs import bbs_main

NOW = 1_800_000_000.0


class GroupWarnSysop(unittest.TestCase):

    def box(self, warnings):
        box = bbs_main.BBS.__new__(bbs_main.BBS)
        box._logTag = 't: '
        box._fwd_cfg, box._pms_cfg = {}, {}
        box._tasker_q_prio, box._tasker_q = [], []
        box.get_bl_group_warnings = mock.Mock(return_value=warnings)
        box.send_sysop_msg = mock.Mock()
        return box

    def test_sent_once_then_after_a_week(self):
        box = self.box([('NRW', 'MD3BBS'), ('NRW', 'MD4BBS')])
        self.assertEqual(len(box._bl_group_warn_task(NOW)), 2)
        topic, text = box.send_sysop_msg.call_args[0]
        self.assertEqual(topic, 'BL GROUP')
        self.assertIn('MD3BBS', text)
        self.assertIn('MD4BBS', text)
        box.send_sysop_msg.reset_mock()
        box._bl_group_warn_task(NOW + 86400)                     # next day: same warnings, no new PN
        box.send_sysop_msg.assert_not_called()
        box._bl_group_warn_task(NOW + bbs_main.BBS.BL_GROUP_REWARN_S + 1)
        box.send_sysop_msg.assert_called_once()

    def test_nothing_to_warn(self):
        box = self.box([])
        self.assertEqual(box._bl_group_warn_task(NOW), [])
        box.send_sysop_msg.assert_not_called()

    def test_scheduled_daily_only_with_a_group(self):
        box = self.box([])
        with mock.patch.object(bbs_main.bl_group, 'groups', return_value=[]):
            box._bl_group_warn_schedule()
        self.assertNotIn('_bl_group_warn', box._tasker_q_prio)
        box._bl_group_next = 0
        with mock.patch.object(bbs_main.bl_group, 'groups', return_value=['NRW']):
            box._bl_group_warn_schedule()
            self.assertIn('_bl_group_warn', box._tasker_q_prio)
            box._tasker_q_prio.clear()
            box._bl_group_warn_schedule()                         # same day: not again
        self.assertEqual(box._tasker_q_prio, [])

    def test_task_registered_in_the_worker(self):
        box = self.box([])
        box._tasker_q_prio = ['_bl_group_warn']
        box._step = lambda name, fnc, *a: fnc(*a)
        self.assertTrue(box._tasker_queue())


if __name__ == '__main__':
    unittest.main()
