"""PRIO 70 K1: the GUI main loop survives an exception in a task (DEV-GUI).

Before, GuiTasker planned its next round only at the end of the round: one exception in any task ended the
loop for good, and with it popt_core_task() (the core's main loop when PoPT runs with GUI).
No Tk needed: the main window is a mock that records after().
"""
import logging
import os
import sys
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from cfg.log_helpers import _THROTTLE
from gui.guiMain.guiMain_Tasker import GuiTasker


def make_tasker(toplevel_prio=None):
    root = mock.MagicMock()
    root.ui_streams.monitor_confs.return_value = []         # Fern-GUI S2: the monitor stream
    if toplevel_prio is not None:
        root.toplevel_manager.tasker_prio.side_effect = toplevel_prio
    else:
        root.toplevel_manager.tasker_prio.return_value = False
    with mock.patch.dict(os.environ, {'POPT_GUI_PROFILE': ''}):
        tasker = GuiTasker(root)
    later = time.time() + 3600          # only the prio part and the queue run in these rounds
    tasker._non_prio_task_timer = tasker._non_non_prio_task_timer = later
    tasker._non_non_non_prio_task_timer = tasker._win_gc_task_timer = later
    return tasker, root


class TestTaskerSurvives(unittest.TestCase):
    def setUp(self):
        with _THROTTLE._lock:
            _THROTTLE._last.clear()         # every test starts with an unthrottled first line

    def test_plain_round_plans_the_next(self):
        tasker, root = make_tasker()
        tasker.tasker()
        self.assertEqual(root.main_win.after.call_count, 1)
        self.assertEqual(root.get_PH_mainGUI.return_value.popt_core_task.call_count, 1)

    def test_window_task_raises_loop_and_core_go_on(self):
        tasker, root = make_tasker(toplevel_prio=RuntimeError('broken window'))
        core = root.get_PH_mainGUI.return_value.popt_core_task
        with self.assertLogs('PoPT', level='ERROR') as logs:
            for _ in range(3):
                tasker.tasker()
        self.assertEqual(root.main_win.after.call_count, 3, 'the loop stopped planning itself')
        self.assertEqual(core.call_count, 3)
        self.assertEqual(root.ui_streams.monitor_confs.call_count, 3,
                         'the monitor task after the broken one did not run')
        text = '\n'.join(logs.output)
        self.assertIn('toplevel_prio', text)
        self.assertIn('broken window', text)
        self.assertEqual(len(logs.output), 1, 'a flood of the same error must be throttled')
        self.assertIsNotNone(logs.records[0].exc_info, 'error without traceback')
        self.assertIn('broken window', logging.Formatter().formatException(logs.records[0].exc_info))

    def test_core_task_raises_loop_goes_on(self):
        tasker, root = make_tasker()
        root.get_PH_mainGUI.return_value.popt_core_task.side_effect = ValueError('core')
        with self.assertLogs('PoPT', level='ERROR'):
            tasker.tasker()
            tasker.tasker()
        self.assertEqual(root.main_win.after.call_count, 2)
        self.assertEqual(root.toplevel_manager.tasker_prio.call_count, 2)

    def test_queued_task_raises_next_queued_runs(self):
        tasker, root = make_tasker()
        done = []
        tasker.add_tasker_q(mock.Mock(side_effect=KeyError('queued')))
        tasker.add_tasker_q(lambda: done.append(1))
        with self.assertLogs('PoPT', level='ERROR'):
            tasker.tasker()
        self.assertEqual(done, [1])
        self.assertEqual(root.main_win.after.call_count, 1)

    def test_quit_done_plans_nothing(self):
        tasker, root = make_tasker()
        tasker.quit = True
        with mock.patch.object(tasker, '_tasker_quit', return_value=True):
            tasker.tasker()
        root.main_win.after.assert_not_called()


if __name__ == '__main__':
    unittest.main()
