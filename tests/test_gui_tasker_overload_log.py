import cli  # noqa: F401  (import order: avoids circular imports)
""" LOGS>GUI-8 (U3 r40): one stall of the core tasker stood three times in the log. The core tasker keeps its
WARNING; 'PH-Tasker: overload' (same core round) is DEBUG; 'GUI-Tasker: overload' is DEBUG if the core part alone
was over the limit, a WARNING for an overload of the GUI itself. No Tk. """
import logging
import os
import time
import unittest
from unittest import mock

from cfg.constant import GUI_TASKER_TIME_D_UNTIL_BURN
from cfg.log_helpers import _THROTTLE
from gui.guiMain.guiMain_Tasker import GuiTasker

SLOW = GUI_TASKER_TIME_D_UNTIL_BURN + 0.05


def make_tasker(core_s=0.0, window_s=0.0):
    root = mock.MagicMock()
    root.ui_streams.monitor_confs.return_value = []         # Fern-GUI S2: the monitor stream
    root.get_PH_mainGUI.return_value.popt_core_task.side_effect = lambda: time.sleep(core_s)

    def window():
        time.sleep(window_s)
        return False
    root.toplevel_manager.tasker_prio.side_effect = window
    with mock.patch.dict(os.environ, {'POPT_GUI_PROFILE': ''}):
        tasker = GuiTasker(root)
    later = time.time() + 3600
    tasker._non_prio_task_timer = tasker._non_non_prio_task_timer = later
    tasker._non_non_non_prio_task_timer = tasker._win_gc_task_timer = later
    return tasker


def overload_lines(tasker):
    with _THROTTLE._lock:
        _THROTTLE._last.clear()
    logger = logging.getLogger('PoPT')
    with mock.patch.object(logger, 'isEnabledFor', return_value=True), \
            unittest.TestCase().assertLogs('PoPT', level='DEBUG') as logs:
        logger.debug('start')
        tasker.tasker()
    return [(r.levelname, r.getMessage()) for r in logs.records if 'overload' in r.getMessage()]


class TestOverloadLog(unittest.TestCase):
    def test_core_stall_no_second_warning(self):
        lines = overload_lines(make_tasker(core_s=SLOW))
        self.assertTrue(lines)
        self.assertEqual({lvl for lvl, _m in lines}, {'DEBUG'}, lines)
        self.assertTrue(any(m.startswith('PH-Tasker: overload') for _l, m in lines))
        self.assertTrue(any(m.startswith('GUI-Tasker: overload') for _l, m in lines))

    def test_gui_overload_after_core_stall_in_the_same_minute(self):
        """ LOGS>GUI-9: the DEBUG line of a core stall has its own throttle key - a real GUI overload right after
        it is still a WARNING """
        overload_lines(make_tasker(core_s=SLOW))
        tasker = make_tasker(window_s=SLOW)
        logger = logging.getLogger('PoPT')
        with mock.patch.object(logger, 'isEnabledFor', return_value=True), \
                self.assertLogs('PoPT', level='DEBUG') as logs:
            logger.debug('start')
            tasker.tasker()
        self.assertIn(('WARNING', True), [(r.levelname, r.getMessage().startswith('GUI-Tasker: overload'))
                                          for r in logs.records])

    def test_gui_own_overload_stays_warning(self):
        lines = overload_lines(make_tasker(window_s=SLOW))
        self.assertEqual([lvl for lvl, m in lines if m.startswith('GUI-Tasker: overload')], ['WARNING'], lines)
        self.assertFalse([m for _l, m in lines if m.startswith('PH-Tasker')])


if __name__ == '__main__':
    unittest.main()
