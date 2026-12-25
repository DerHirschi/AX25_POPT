"""Gap audit r53 (KOORDINATION>GUI-2-66 point 5): planner_cfg.gui_refresh_s in the planner options dialog.
Model (schedule/plan_view): round trip cfg -> options -> cfg, limits 1-10 from cfg/planner_cfg.LIMITS, a bad
number keeps the old value; schema: no 'no effect yet' text any more. Window: the dialog value goes through
save_options into the planner, and the window's tasker refreshes at that pace (reader gui/planner/window.py);
dialog fits in every language (test_gui_planner_window.test_w15). gate_advances: see the report (no effect)."""
import cli  # noqa: F401  (import order: avoids circular imports)
import unittest
from types import SimpleNamespace
from unittest import mock

from cfg.planner_cfg import LIMITS
from cfg.popt_config import POPT_CFG
from cfg.schema.planner import NOT_YET
from fnc.str_fnc import get_strTab
from schedule import plan_view as M
from test_gui_planner_window import TestPlannerWindow, w


class RefreshModelTest(unittest.TestCase):
    def test_limits_from_the_cfg(self):
        self.assertEqual(M.OPTION_REFRESH_S, LIMITS['gui_refresh_s'])
        self.assertNotIn('gui_refresh_s', NOT_YET)

    def test_round_trip_and_limits(self):
        self.assertEqual(M.options_from_cfg({})['gui_refresh_s'], 1)
        cfg = M.cfg_with_options({}, {'gui_refresh_s': '5'})
        self.assertEqual(cfg['gui_refresh_s'], 5)
        self.assertEqual(M.options_from_cfg(cfg)['gui_refresh_s'], 5)
        self.assertEqual(M.cfg_with_options({}, {'gui_refresh_s': 99})['gui_refresh_s'], 10)
        self.assertEqual(M.cfg_with_options({}, {'gui_refresh_s': 0})['gui_refresh_s'], 1)
        self.assertEqual(M.cfg_with_options({'gui_refresh_s': 7}, {'gui_refresh_s': 'x'})['gui_refresh_s'], 7)
        self.assertEqual(M.cfg_with_options({'gui_refresh_s': 7}, {})['gui_refresh_s'], 7)

    def test_texts(self):
        for key in ('pl_opt_refresh', 'pl_opt_refresh_unit', 'pl_opt_refresh_tip'):
            texts = [get_strTab(key, lang) for lang in range(11)]
            self.assertTrue(all(t and t != key for t in texts), key)


class RefreshWindowTest(unittest.TestCase):
    setUp = TestPlannerWindow.setUp            # the window with a real planner, not its tests
    tearDown = TestPlannerWindow.tearDown

    def test_refresh_saved_and_read(self):
        stored = [{}]
        tasker = SimpleNamespace(get_planner=lambda: self.planner,
                                 apply_planner_cfg=lambda: self.planner.set_cfg(stored[0]))
        self.tasker = tasker                    # the core's tasker (sched.set_options, R63)
        with mock.patch.object(POPT_CFG, 'get_planner_cfg', lambda: dict(stored[0])), \
                mock.patch.object(POPT_CFG, 'set_planner_cfg', lambda cfg: stored.__setitem__(0, cfg)), \
                mock.patch.object(POPT_CFG, 'request_save', lambda: True):
            dlg = w._OptionsDialog(self.win, self.win.tr, M.options_from_cfg({}))
            self.assertEqual(dlg._refresh.get(), '1')
            dlg._refresh.set('4')
            self.win.save_options(dlg.values())
            self.client.deliver(self.root_win)
            dlg.destroy()
            self.assertEqual(stored[0]['gui_refresh_s'], 4)
            self.assertEqual(self.planner.cfg()['gui_refresh_s'], 4)
            dlg = w._OptionsDialog(self.win, self.win.tr, M.options_from_cfg(stored[0]))
            self.assertEqual(dlg._refresh.get(), '4')                          # and back into the dialog
            dlg.destroy()
        self.win.deiconify()
        self.tk_root.update()
        self.win._next = 0
        self.assertTrue(self.win.tasker())
        self.assertEqual(self.win._next, self.t[0] + 4)


if __name__ == '__main__':
    unittest.main()
