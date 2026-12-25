"""PRIO 69 S4: planner window (gui/planner/window.py) with Tk and a real Planner (one beacon, one forward, one
observe job). Calls are free inventions (MD<n>xxx)."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import tkinter as tk
import unittest
from types import SimpleNamespace
from unittest import mock

from cfg.popt_config import POPT_CFG
from gui.planner import window as w
from schedule import planner as P
from schedule.plan_rules import IntervalRule
from aprs_ui_client import AprsUiClient, aprs_gui
from test_ui_port_s2_facade import fake_core

T0 = 1_800_000_000.0


def _tk_root():
    try:
        root = tk.Tk()
    except tk.TclError as ex:   # no display
        raise unittest.SkipTest(f'no display: {ex}')
    root.withdraw()
    return root


class Provider:
    source = 'test'

    def __init__(self, clock):
        self.clock = clock
        self.runs = []

    def entries(self):
        def action(spec, trigger):
            self.runs.append((spec['eid'], trigger))
            return P.OK, ''
        return [dict(eid='beacon:1:MD1XXX>BEACON', kind='BEACON', title='Bake MD1XXX', target='BEACON',
                     port_ids=(1,), rule=IntervalRule(600, self.clock), action=action),
                dict(eid='fwd:MD2BBS', kind='FWD', title='Forward MD2BBS', target='MD2BBS', port_ids=(2,),
                     rule=IntervalRule(3600, self.clock), action=action),
                dict(eid='job:db_nightjob', kind='JOB', title='DB-Nachtjob', mode='observe', rule=None)]


class TestPlannerWindow(unittest.TestCase):

    def setUp(self):
        self.tk_root = _tk_root()
        self.t = [T0]
        clock = lambda: self.t[0]
        self.planner = P.Planner(clock=clock)
        self.prov = Provider(clock)
        self.planner.register(self.prov)
        self.planner.tick(T0)                                   # owner thread = this (Tk) thread
        import schedule.sched_ui_port as sched_port  # registers sched.*
        sched_port._triggered.clear()                           # 'run now' gap per eid: a fresh one per test
        self.tasker = SimpleNamespace(get_planner=lambda: self.planner)
        self.core = fake_core()
        self.core.get_scheduled_tasker = lambda: self.tasker
        self.client = AprsUiClient(self.core, slow_jobs=True)   # sched.* over the core's handlers; history: slow
        ph = SimpleNamespace(get_automation=None)                 # rules tab (R64)
        self.manager = SimpleNamespace(planner_win=None)
        self.root_win = aprs_gui(self.client, main_win=self.tk_root, toplevel_manager=self.manager,
                                 get_PH_mainGUI=lambda: ph)
        for patch in (mock.patch.object(POPT_CFG, 'get_guiCFG_language', lambda: 1),
                      mock.patch.object(w.time, 'time', lambda: self.t[0])):       # window and planner: one clock
            patch.start()
            self.addCleanup(patch.stop)
        self.win = w.PlannerWin(self.root_win)
        self.tk_root.update_idletasks()

    def deliver(self):
        """ the job_done of the commands and slow queries sent: status line, refresh, history; an answer may ask
        again (the newest history after an open question) """
        for _ in range(5):
            if not (self.client.results or self.client.slow_results):
                break
            self.client.deliver(self.root_win)

    def tearDown(self):
        try:
            self.win.destroy_win()
        except tk.TclError:
            pass
        self.tk_root.destroy()

    def show_system(self):
        self.win._show_system.set(True)
        self.win.refresh()
        self.deliver()                          # sched.history is slow

    def select(self, eid):
        self.win.up_tree.selection_set(eid)
        self.win.update_idletasks()
        self.win._update_buttons()

    def disabled(self, btn):
        return btn.instate(['disabled'])

    def test_w01_rows_and_manager(self):
        self.assertIs(self.manager.planner_win, self.win)
        iids = self.win.up_tree.get_children()
        self.assertEqual(set(iids), {'beacon:1:MD1XXX>BEACON', 'fwd:MD2BBS'})   # §9.5: system jobs hidden
        self.show_system()
        self.assertEqual(set(self.win.up_tree.get_children()),
                         {'beacon:1:MD1XXX>BEACON', 'fwd:MD2BBS', 'job:db_nightjob'})
        beacon = self.win.up_tree.item('beacon:1:MD1XXX>BEACON', 'values')
        self.assertEqual((beacon[1], beacon[2], beacon[4], beacon[6]), ('in 10 min', 'Beacon', 'BEACON / P1', 'active'))
        self.assertEqual(self.win.up_tree.item('job:db_nightjob', 'values')[6], 'display only')
        self.assertTrue(self.win.hist_empty.winfo_manager())          # nothing ran yet: the hint is shown
        self.assertFalse(self.win.up_empty.winfo_manager())

    def test_w02_buttons_follow_the_selection(self):
        self.assertTrue(all(self.disabled(b) for b in (self.win.btn_trigger, self.win.btn_suspend, self.win.btn_resume)))
        self.select('beacon:1:MD1XXX>BEACON')
        self.assertFalse(self.disabled(self.win.btn_trigger) or self.disabled(self.win.btn_suspend))
        self.assertTrue(self.disabled(self.win.btn_resume))
        self.show_system()
        self.select('job:db_nightjob')
        self.assertTrue(self.disabled(self.win.btn_trigger) and self.disabled(self.win.btn_suspend))

    def test_w03_trigger_only_after_yes(self):
        self.select('fwd:MD2BBS')
        with mock.patch.object(w.messagebox, 'askokcancel', return_value=False) as ask:
            self.win._on_trigger()
        self.assertIn('Port: P2', ask.call_args[0][1])
        self.assertEqual(self.prov.runs, [])
        with mock.patch.object(w.messagebox, 'askokcancel', return_value=True):
            self.win._on_trigger()
        self.assertEqual(self.client.calls[-1], ('sched.trigger', {'eid': 'fwd:MD2BBS'}))
        self.deliver()
        self.planner.tick(self.t[0])
        self.assertEqual(self.prov.runs, [('fwd:MD2BBS', 'manual:gui')])
        self.win.refresh()
        self.deliver()                          # sched.history is slow
        hist = [self.win.hist_tree.item(i, 'values') for i in self.win.hist_tree.get_children()]
        self.assertEqual((hist[0][2], hist[0][3], hist[0][4]), ('Forward MD2BBS', 'ok', 'by hand'))
        self.assertFalse(self.win.hist_empty.winfo_manager())

    def test_w04_suspend_and_resume(self):
        self.select('beacon:1:MD1XXX>BEACON')
        with mock.patch.object(w._SuspendDialog, 'ask', return_value=None):
            self.win._on_suspend()                                  # cancelled
        self.assertIsNone(self.planner.entry('beacon:1:MD1XXX>BEACON')['suspended_until'])
        with mock.patch.object(w._SuspendDialog, 'ask', return_value='inf'):
            self.win._on_suspend()
        self.deliver()
        self.planner.tick(self.t[0])
        self.win.refresh()
        self.deliver()                          # sched.history is slow
        self.assertEqual(self.planner.entry('beacon:1:MD1XXX>BEACON')['suspended_until'], float('inf'))
        self.assertEqual(self.win.up_tree.item('beacon:1:MD1XXX>BEACON', 'values')[6], 'suspended')
        self.assertEqual(self.win.up_tree.selection(), ('beacon:1:MD1XXX>BEACON',))   # kept over the refresh
        self.assertFalse(self.disabled(self.win.btn_resume))
        self.win._on_resume()
        self.deliver()
        self.planner.tick(self.t[0])
        self.assertIsNone(self.planner.entry('beacon:1:MD1XXX>BEACON')['suspended_until'])

    def test_w05_history_filter(self):
        self.planner.report('job:db_nightjob', P.ERROR, 'backup: disk full', ts=T0 - 10)
        self.planner.report('job:db_nightjob', P.OK, '', ts=T0 - 5)
        self.show_system()
        self.win.refresh()
        self.deliver()                          # sched.history is slow
        self.assertEqual(len(self.win.hist_tree.get_children()), 2)
        self.win._filter.set(P.ERROR)
        self.win._refresh_history()
        self.deliver()                          # sched.history is slow
        rows = [self.win.hist_tree.item(i, 'values') for i in self.win.hist_tree.get_children()]
        self.assertEqual([r[4] for r in rows], ['backup: disk full'])

    def test_w06_tasker_refreshes_on_change_only(self):
        self.win._next = float('inf')
        with mock.patch.object(self.win, 'winfo_viewable', return_value=True), \
                mock.patch.object(self.win, 'refresh') as refresh:
            self.assertFalse(self.win.tasker())
            self.planner.report('job:db_nightjob', P.OK, '', ts=T0)
            self.assertTrue(self.win.tasker())
        refresh.assert_called_once()
        with mock.patch.object(self.win, 'winfo_viewable', return_value=False), \
                mock.patch.object(self.win, 'refresh') as refresh:
            self.planner.report('job:db_nightjob', P.OK, '', ts=T0 + 1)
            self.assertFalse(self.win.tasker())
        refresh.assert_not_called()

    def test_w07_close(self):
        self.win.destroy_win()
        self.assertIsNone(self.manager.planner_win)

    def test_w08_no_planner(self):
        """ PoPT without scheduler tasker (tests, start-up): an empty window, no exception """
        self.tasker = None
        self.win.refresh()
        self.deliver()                          # sched.history is slow
        self.assertEqual(self.win.up_tree.get_children(), ())
        self.assertTrue(self.win.up_empty.winfo_manager())
        self.assertFalse(self.win.tasker())

    def test_w09_main_frame_does_not_scroll(self):
        """ user rule 21.12.: at 1280x720 and 1536x810 only the tables scroll (GUI guide), also with a few
        rows in both tables and a long history reason """
        from gui.gui_classes import guiCL_fit
        for i in range(30):
            self.planner.report('job:db_nightjob', P.ERROR, 'backup: ' + 'x' * 120, ts=T0 - i)
        self.win._show_system.set(True)
        self.win.refresh()
        self.deliver()                          # sched.history is slow
        self.win.deiconify()
        rows = guiCL_fit.fit_report(self.win)
        self.assertEqual(rows, [], [guiCL_fit.fit_line('planner', r) for r in rows])

    # ------------------------------------------------------------ S4d
    def test_w10_kind_filter(self):
        self.win._kind.set(self.win._kind_texts[m_kinds().index('FWD')])
        self.win.refresh()
        self.deliver()                          # sched.history is slow
        self.assertEqual(self.win.up_tree.get_children(), ('fwd:MD2BBS',))
        self.assertEqual(self.win.kind(), 'FWD')

    def test_w11_not_running_hint_and_grey_buttons(self):
        self.select('beacon:1:MD1XXX>BEACON')
        self.assertFalse(self.win.not_running.winfo_manager())
        with mock.patch.object(self.planner, 'is_ticking', return_value=False):
            self.win.refresh()
            self.deliver()                          # sched.history is slow
            self.assertTrue(self.win.not_running.winfo_manager())
            self.assertTrue(self.disabled(self.win.btn_trigger) and self.disabled(self.win.btn_suspend))
        self.win.refresh()
        self.deliver()                          # sched.history is slow
        self.assertFalse(self.win.not_running.winfo_manager())
        self.assertFalse(self.disabled(self.win.btn_trigger))

    def test_w12_settings_of_the_source(self):
        opened, shown = [], []

        class BBSSettingsMain:
            def show_tab(self, key):
                shown.append(key)
                return True

        class SettingsMain(BBSSettingsMain):
            pass
        self.manager.open_settings_window = opened.append
        self.manager.get_settings_windows = lambda: [SettingsMain(), BBSSettingsMain()]
        self.select('fwd:MD2BBS')
        self.assertFalse(self.disabled(self.win.btn_settings))
        self.win._on_settings()
        self.assertEqual((opened, shown), (['pms_all_sett'], ['fwd_settings']))   # the BBS window, not the first
        self.show_system()
        self.select('job:db_nightjob')
        self.assertTrue(self.disabled(self.win.btn_settings))                      # a job has no dialog

    def test_w13_clear_view_only(self):
        self.planner.report('job:db_nightjob', P.OK, '', ts=T0 - 5)
        self.show_system()
        self.assertEqual(len(self.win.hist_tree.get_children()), 1)
        self.win._on_clear_history()
        self.assertEqual(self.win.hist_tree.get_children(), ())
        self.assertEqual(len(self.planner.history(10)), 1)                         # the planner keeps it
        self.planner.report('job:db_nightjob', P.ERROR, 'late', ts=T0 + 5)
        self.win.refresh()
        self.deliver()                          # sched.history is slow
        self.assertEqual(len(self.win.hist_tree.get_children()), 1)

    def test_w14_show_entry(self):
        self.win._kind.set(self.win._kind_texts[m_kinds().index('FWD')])
        self.win.refresh()
        self.deliver()                          # sched.history is slow
        self.assertTrue(self.win.show_entry('job:db_nightjob'))                # filter off, system jobs on
        self.assertEqual(self.win.up_tree.selection(), ('job:db_nightjob',))
        self.assertTrue(self.win._show_system.get())
        self.assertFalse(self.win.show_entry('beacon:9:MD9XXX>BEACON'))
        self.assertFalse(self.win.show_entry(''))

    def test_w15_options_dialog_saves_and_applies(self):
        """ B11 / A25 / U11: the options that had no setter; local, applied at once, fits in every language """
        from gui.gui_classes import guiCL_fit
        saved, applied = [], []
        self.tasker = SimpleNamespace(get_planner=lambda: self.planner, apply_planner_cfg=lambda: applied.append(1))
        with mock.patch.object(POPT_CFG, 'get_planner_cfg', lambda: {'history_max': 800}), \
                mock.patch.object(POPT_CFG, 'set_planner_cfg', saved.append), \
                mock.patch.object(POPT_CFG, 'request_save', lambda: True):
            for lang in range(11):
                with mock.patch.object(POPT_CFG, 'get_guiCFG_language', lambda lang=lang: lang):
                    dlg = w._OptionsDialog(self.win, self.win.tr, {'history_file_max_kb': 256})
                    self.tk_root.update_idletasks()
                    rows = guiCL_fit.fit_report(dlg)
                    self.assertEqual(rows, [], [guiCL_fit.fit_line(f'options {lang}', r) for r in rows])
                    dlg.destroy()
            dlg = w._OptionsDialog(self.win, self.win.tr, {})
            dlg._vars['status_next'].set(True)
            dlg._vars['cmd_enabled'].set(True)
            dlg._kb.set('512')
            dlg._hmax.set('1200')                                                    # R43 gap audit
            self.win.save_options(dlg.values())
            self.deliver()
            dlg.destroy()
        self.assertEqual((saved[0]['status_next'], saved[0]['cmd_enabled'], saved[0]['history_file_max_kb'],
                          saved[0]['history_max'], saved[0]['history_file']), (True, True, 512, 1200, False))
        self.assertEqual(applied, [1])
        self.assertIsNotNone(self.win.btn_options.winfo_exists())

    def test_w16_catchup_option_needs_history_file(self):
        """ L5: 'catch up' is greyed without the history file and follows its box; values go to the model """
        dlg = w._OptionsDialog(self.win, self.win.tr, {'history_file': False, 'catchup': False})
        self.assertEqual(str(dlg.catchup_box.cget('state')), 'disabled')
        dlg._vars['history_file'].set(True)
        self.assertEqual(str(dlg.catchup_box.cget('state')), 'normal')
        dlg._catchup.set(True)
        dlg._catchup_min.set('30')
        vals = dlg.values()
        self.assertEqual((vals['catchup'], vals['catchup_max_min']), (True, '30'))
        dlg._vars['history_file'].set(False)                                     # counter-check
        self.assertEqual(str(dlg.catchup_spin.cget('state')), 'disabled')
        dlg.destroy()


def m_kinds():
    from schedule import plan_view as model
    return model.KIND_FILTERS


if __name__ == '__main__':
    unittest.main()
