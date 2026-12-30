"""KOORDINATION>GUI-2-42: hours 'from - to' in the schedule dialog (beacon, BBS partner, AutoMail). 'to' is
exclusive, over midnight works, empty = the whole day; stored as the hour boxes as before (old versions read it).
Counter-checks: the scheduler itself (PoPTSchedule via plan_view.preview_runs) runs only inside the range."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import datetime
import os
import tkinter as tk
import unittest
from types import SimpleNamespace
from unittest import mock

from cfg.popt_config import POPT_CFG
from cfg.string_tab_planner import STR_TABLE_PLANNER
from gui.planner import schedule_dialog as d
from schedule import plan_view as pm
from schedule.popt_sched import getNew_schedule_config
from tests.display_ok import display_ok

KEYS = ('pl_sd_from', 'pl_sd_to', 'pl_sd_apply', 'pl_sd_range_tip', 'pl_sd_range_help', 'pl_sd_range_bad',
        'pl_sd_night_hint')


def _table():
    tab = STR_TABLE_PLANNER
    if isinstance(tab, dict):
        return tab
    return {row[0]: tuple(row[1:]) for row in tab}


class TestModel(unittest.TestCase):
    def test_plain_range_end_exclusive(self):
        self.assertEqual(d.hour_range('8', '22'), list(range(8, 22)))
        self.assertNotIn(22, d.hour_range('8', '22'))
        self.assertEqual(d.hour_range('0', '24'), [])               # all 24 hours = the whole day = no box
        self.assertEqual(d.hour_range('23', '24'), [23])

    def test_over_midnight(self):
        self.assertEqual(d.hour_range('22', '6'), [22, 23, 0, 1, 2, 3, 4, 5])
        self.assertEqual(d.hour_range('23', '1'), [23, 0])
        self.assertEqual(d.hour_range('22', '0'), [22, 23])

    def test_empty_and_same(self):
        self.assertEqual(d.hour_range('', ''), [])                # whole day: no box
        self.assertEqual(d.hour_range(' ', ''), [])
        self.assertEqual(d.hour_range('8', '8'), [])
        self.assertEqual(d.hour_range('8', ''), list(range(8, 24)))
        self.assertEqual(d.hour_range('', '6'), list(range(0, 6)))

    def test_night_with_days(self):
        night = {h: True for h in d.hour_range('22', '2')}
        self.assertTrue(d.night_with_days(night, {'DI': True}))
        self.assertFalse(d.night_with_days(night, {}))                                     # every day: no doubt
        self.assertFalse(d.night_with_days(night, {w: True for w in ('MO', 'DI', 'MI', 'DO', 'FR', 'SA', 'SO')}))
        self.assertFalse(d.night_with_days({h: True for h in range(8, 22)}, {'DI': True}))  # not over midnight
        self.assertFalse(d.night_with_days({h: True for h in range(24)}, {'DI': True}))     # whole day
        self.assertFalse(d.night_with_days({**night, 0: False}, {"DI": True}))

    def test_bad(self):
        for start, end in (('x', '6'), ('25', '6'), ('8', '-1'), ('8.5', '9')):
            self.assertIsNone(d.hour_range(start, end), (start, end))

    def test_texts_eleven_languages(self):
        tab = _table()
        for key in KEYS:
            self.assertEqual(len(tab[key]), 11, key)
            self.assertTrue(all(str(t).strip() for t in tab[key]), key)
        self.assertIn('22, 23, 0', tab['pl_sd_range_tip'][0])
        self.assertIn('ausschließlich', tab['pl_sd_range_tip'][0])


def _tk_root():
    try:
        root = tk.Tk()
    except tk.TclError as ex:
        raise unittest.SkipTest(f'no display: {ex}')
    root.withdraw()
    return root


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class TestDialog(unittest.TestCase):
    lang = 0

    def setUp(self):
        self.tk_root = _tk_root()
        patch = mock.patch.object(POPT_CFG, 'get_guiCFG_language', lambda: self.lang)
        patch.start()
        self.addCleanup(patch.stop)
        conf = getNew_schedule_config()
        conf['hours'] = {3: True}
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

    def ticked(self):
        return sorted(h for h, v in self.win._select_vars['hours'].items() if v.get())

    def apply(self, start, end):
        self.win._from_var.set(start)
        self.win._to_var.set(end)
        return self.win.apply_range()

    def test_apply_replaces_the_hours(self):
        self.assertEqual(self.ticked(), [3])
        self.assertTrue(self.apply('8', '22'))
        self.assertEqual(self.ticked(), list(range(8, 22)))

    def test_over_midnight_and_ok_stores_hour_boxes(self):
        self.win._interval_var.set('30')
        self.apply('22', '6')
        self.assertEqual(self.ticked(), [0, 1, 2, 3, 4, 5, 22, 23])
        self.win._ok()
        hours = self.owner.schedule_config['hours']
        self.assertEqual(sorted(h for h, on in hours.items() if on), [0, 1, 2, 3, 4, 5, 22, 23])
        self.assertTrue(all(isinstance(h, int) for h in hours))        # same format as before
        self.assertEqual(self.saved, [True])

    def test_ok_takes_typed_range_without_apply(self):
        """ jagd R48F (BBS hints): from/to typed, then OK alone - the range counts, not silently dropped """
        self.win._from_var.set('22')
        self.win._to_var.set('2')
        self.win._ok()
        hours = self.owner.schedule_config['hours']
        self.assertEqual(sorted(h for h, on in hours.items() if on), [0, 1, 22, 23])
        self.assertEqual(self.saved, [True])

    def test_ok_with_bad_typed_range_stays_open(self):
        self.win._from_var.set('8')
        self.win._to_var.set('30')
        self.win._ok()
        self.assertEqual(self.saved, [])
        self.assertEqual(self.win._range_err_var.get(), 'Stunde 0–24')
        self.assertTrue(self.win.winfo_exists())

    def test_box_clicked_after_typing_wins(self):
        self.win._from_var.set('8')
        self.win._to_var.set('10')
        self.win._select_vars['hours'][15].set(True)                  # the user ticks by hand afterwards
        self.win._ok()
        hours = self.owner.schedule_config['hours']
        self.assertEqual(sorted(h for h, on in hours.items() if on), [3, 15])

    def test_night_hint_shown_only_when_it_matters(self):
        """ R49 decision A: hours over midnight + chosen weekdays -> the dialog says how the scheduler counts """
        self.assertFalse(self.win.night_hint.winfo_manager())
        self.apply('22', '2')
        self.assertFalse(self.win.night_hint.winfo_manager())                  # no weekday chosen
        self.win._select_vars['week_days']['DI'].set(True)
        self.assertTrue(self.win.night_hint.winfo_manager())
        self.apply('8', '22')
        self.assertFalse(self.win.night_hint.winfo_manager())
        # the scheduler really counts like the hint says (Tue 0-1 and Tue 22-23)
        self.apply('22', '2')
        self.win._interval_var.set('60')
        conf = self.win._conf_from_vars()
        start = datetime.datetime(2026, 12, 21, 12, 0).timestamp()
        runs = [datetime.datetime.fromtimestamp(t) for t in pm.preview_runs(conf, start, n=4)]
        self.assertEqual([(r.weekday(), r.hour) for r in runs], [(1, 0), (1, 1), (1, 22), (1, 23)])

    def test_empty_is_the_whole_day(self):
        self.apply('', '')
        self.assertEqual(self.ticked(), [])

    def test_bad_input_changes_nothing(self):
        self.assertFalse(self.apply('8', '30'))
        self.assertEqual(self.ticked(), [3])
        self.assertEqual(self.win._range_err_var.get(), 'Stunde 0–24')
        self.assertTrue(self.apply('8', '9'))
        self.assertEqual(self.win._range_err_var.get(), '')

    def test_preview_follows_at_once(self):
        self.win._interval_var.set('30')
        self.apply('22', '6')
        self.win.update_preview()
        conf = self.win._conf_from_vars()
        now = datetime.datetime(2026, 12, 23, 12, 0).timestamp()
        runs = [datetime.datetime.fromtimestamp(t) for t in pm.preview_runs(conf, now)]
        self.assertTrue(runs)
        # counter-check: the scheduler itself runs only in 22..5 h, never at 6 ('to' exclusive) or by day
        for run in runs:
            self.assertIn(run.hour, (22, 23, 0, 1, 2, 3, 4, 5), run)
        self.assertTrue(self.win._preview_var.get().strip())

    def test_counter_check_end_hour_not_run(self):
        self.win._interval_var.set('30')
        self.apply('8', '10')
        conf = self.win._conf_from_vars()
        now = datetime.datetime(2026, 12, 23, 7, 0).timestamp()
        runs = [datetime.datetime.fromtimestamp(t) for t in pm.preview_runs(conf, now, n=10)]
        self.assertTrue(runs)
        self.assertEqual({r.hour for r in runs}, {8, 9})

    def test_fits_in_every_language(self):
        from gui.gui_classes import guiCL_fit
        for lang in range(11):
            self.win.destroy_win()
            self.lang = lang
            self.win = d.PoPT_Set_Scheduler(self.owner)
            self.tk_root.update_idletasks()
            self.apply('22', '2')                                         # with the night hint shown
            self.win._select_vars['week_days']['DI'].set(True)
            self.assertTrue(self.win.night_hint.winfo_manager())
            rows = guiCL_fit.fit_report(self.win)
            self.assertEqual(rows, [], (lang, [guiCL_fit.fit_line('schedule', r) for r in rows]))


if __name__ == '__main__':
    unittest.main()
