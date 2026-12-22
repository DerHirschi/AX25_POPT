""" MSG_Center_BBS.held_count: a failing held_summary() made the hold counter vanish (0) without a trace, so held
mails went unnoticed. The fallback stays 0, but it is logged (throttled). """
import types
import unittest
from unittest import mock

from cfg.log_helpers import Throttle
from gui.bbs_gui.bbs_MSGcenter_gui.guiBBS_MSG_c_BBS import MSG_Center_BBS
from log_assert import assert_no_logs


def _center(summary):
    center = object.__new__(MSG_Center_BBS)
    center._bbs_obj = types.SimpleNamespace(held_summary=summary)
    return center


class TestHeldCountLog(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch('cfg.log_helpers._THROTTLE', Throttle())
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_failing_summary_is_logged(self):
        def broken():
            raise KeyError('hold_tab')
        with self.assertLogs('PoPT', level='WARNING') as cm:
            self.assertEqual(_center(broken).held_count(), 0)
        self.assertTrue(any('held mail count failed' in line for line in cm.output), cm.output)

    def test_count_is_quiet(self):
        with assert_no_logs(self, 'PoPT', level='WARNING'):
            self.assertEqual(_center(lambda: {'count': 4}).held_count(), 4)
            self.assertEqual(_center(lambda: {}).held_count(), 0)


if __name__ == '__main__':
    unittest.main()
