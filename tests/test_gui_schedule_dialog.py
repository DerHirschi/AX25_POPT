"""PRIO 69 S4c: schedule dialog in gui/planner/schedule_dialog.py (moved from schedule/, S-15) with the preview of
the next runs. Tk with a stand-in for the settings window that opens it (schedule_config / schedule_win /
scheduler_config_save_task)."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import tkinter as tk
import unittest
from types import SimpleNamespace
from unittest import mock

from cfg.popt_config import POPT_CFG
from gui.planner import schedule_dialog as d
from schedule.popt_sched import getNew_schedule_config


def _tk_root():
    try:
        root = tk.Tk()
    except tk.TclError as ex:   # no display
        raise unittest.SkipTest(f'no display: {ex}')
    root.withdraw()
    return root


class TestScheduleDialog(unittest.TestCase):

    def setUp(self):
        self.tk_root = _tk_root()
        patch = mock.patch.object(POPT_CFG, 'get_guiCFG_language', lambda: 1)
        patch.start()
        self.addCleanup(patch.stop)
        conf = getNew_schedule_config()
        conf['hours'] = {3: True}
        conf['minutes'] = {0: True}
        self.saved = []
        self.owner = SimpleNamespace(schedule_config=conf, schedule_win=None,
                                     scheduler_config_save_task=lambda: self.saved.append(True))
        self.win = d.PoPT_Set_Scheduler(self.owner)
        self.tk_root.update_idletasks()

    def tearDown(self):
        try:
            self.win.destroy_win()
        except tk.TclError:
            pass
        self.tk_root.destroy()

    def lines(self):
        return self.win._preview_var.get().split('\n')

    def test_sd01_package_moved(self):
        """ S-15: the core package has no Tk module any more """
        import importlib.util
        self.assertIsNone(importlib.util.find_spec('schedule.guiPoPT_Scheduler'))
        self.assertIs(self.owner.schedule_win, self.win)

    def test_sd02_preview_shows_five_runs(self):
        lines = self.lines()
        self.assertEqual(len(lines), 5)
        self.assertTrue(all(' 03:00:01  (in ' in ln for ln in lines), lines)

    def test_sd03_preview_follows_the_boxes_without_touching_the_config(self):
        self.win._select_vars['month'][2].set(True)
        self.win._select_vars['month_day'][30].set(True)
        self.win.update_preview()
        self.assertEqual(self.lines(), ['No date possible – the task never runs.'])
        self.assertEqual(self.owner.schedule_config.get('month', {}).get(2, False), False)   # only with OK
        self.win._offset_var.set('59')
        self.win._select_vars['month_day'][30].set(False)
        self.win.update_preview()
        self.assertTrue(self.lines()[0].split('  ')[0].endswith(':59'), self.lines())

    def test_sd04_changes_are_debounced(self):
        self.win._reset_all_selVars()                       # dozens of writes -> one job
        self.assertIsNotNone(self.win._preview_job)
        self.win.update_preview()
        self.assertEqual(self.lines(), ['No date possible – the task never runs.'])

    def test_sd05_ok_writes_and_saves(self):
        self.win._interval_var.set('15')
        self.win._select_vars['hours'][4].set(True)
        self.win._ok()
        conf = self.owner.schedule_config
        self.assertEqual((conf['repeat_min'], conf['hours'][3], conf['hours'][4]), (15, True, True))
        self.assertEqual(self.saved, [True])
        self.assertIsNone(self.owner.schedule_win)

    def test_sd06_cancel_keeps_the_config(self):
        self.win._select_vars['hours'][4].set(True)
        self.win._close()
        self.assertFalse(self.owner.schedule_config['hours'].get(4, False))
        self.assertEqual(self.saved, [])

    def test_sd07_main_frame_does_not_scroll(self):
        from gui.gui_classes import guiCL_fit
        rows = guiCL_fit.fit_report(self.win)
        self.assertEqual(rows, [], [guiCL_fit.fit_line('schedule', r) for r in rows])


if __name__ == '__main__':
    unittest.main()
