"""S2b: retention of the port statistic in the statistics window (menu Data -> Retention …). Without it the
section 'stat_compaction' (DEV-Config e916ff42) would be the next gap without a setter. Values 0 or 2..3650 like
the DEV-Config normalization; old configs without the section show the factory values; unknown keys stay.
R67: the dialog shows and saves the core's section (cfg.get / cfg.set), never the GUI computer's file
(tests/core_cfg_world: two configs, real LocalClient)."""
import os
import tkinter as tk
import unittest
from types import SimpleNamespace

import cli  # noqa: F401  (import order: avoids circular imports)
from cfg.constant import LANG_IND
from core.statistics.hub import StatisticsHub
from gui.plots.statistic.retention_dlg import load_cfg
from core_cfg_world import CoreCfgWorld
from stats_facade_fake import stats_facade
from tests.display_ok import display_ok


KEY = 'stat_compaction'
CORE = {'minute_keep_days': 7, 'hour_keep_days': 90, 'future_key': 1}
GUI_FILE = {'minute_keep_days': 30, 'hour_keep_days': 400}


class TestLoad(unittest.TestCase):
    def test_old_config_factory_values(self):
        self.assertEqual(load_cfg(None), {'minute_keep_days': 30, 'hour_keep_days': 400})

    def test_stored_values(self):
        self.assertEqual(load_cfg({'minute_keep_days': 0, 'hour_keep_days': 90})['minute_keep_days'], 0)


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class TestDialog(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.root.withdraw()
        self.world = CoreCfgWorld(self, {KEY: dict(CORE)}, gui={KEY: dict(GUI_FILE)})
        self.hub = StatisticsHub(None, factories=())
        core = SimpleNamespace(get_statistics=lambda: self.hub)
        root_win = self.world.main
        root_win.main_win, root_win.toplevel_manager = self.root, SimpleNamespace()
        root_win.get_PH_mainGUI = lambda: core
        root_win.get_ui_client = lambda: stats_facade(core)
        from gui.plots.statistic.window import StatWindow
        self.win = StatWindow(root_win)

    def tearDown(self):
        if hasattr(self, 'win'):
            self.win.destroy_win()
            self.hub.stop(timeout=2.0)
            self.root.destroy()

    def open(self):
        dlg = self.win._retention()
        self.assertTrue(self.world.drain(lambda: dlg.area.ready, tk_root=self.root))
        self.root.update()
        return dlg

    def test_menu_entry_shows_and_saves_the_cores_section(self):
        menubar = self.root.nametowidget(self.win.cget('menu'))
        data_menu = self.root.nametowidget(menubar.entrycget(0, 'menu'))
        labels = [data_menu.entrycget(i, 'label') for i in range(data_menu.index('end') + 1)
                  if data_menu.type(i) == 'command']
        self.assertIn(self.win._getTabStr('stat_ret_menu'), labels)
        dlg = self.open()
        self.assertIs(self.win._retention(), dlg)
        self.assertEqual(dlg.vars['minute_keep_days'].get(), '7')           # the core's, not the file's 30
        dlg.vars['minute_keep_days'].set('1')                  # -> 2 (DEV-Config rule)
        dlg.vars['hour_keep_days'].set('x')                    # not a number: stored value stays
        saved = dlg.save()
        self.assertEqual(saved, {'minute_keep_days': 2, 'hour_keep_days': 90, 'future_key': 1})
        self.assertTrue(self.world.drain(lambda: not dlg.winfo_exists(), tk_root=self.root))
        self.assertEqual(self.world.core_cfg.get_CFG_by_key(KEY), saved)    # in the core
        self.assertEqual(self.world.gui_cfg.get_CFG_by_key(KEY), GUI_FILE)  # the GUI computer's file untouched
        self.assertEqual(dlg.save_result, (True, ''))

    def test_zero_means_never(self):
        dlg = self.open()
        dlg.vars['minute_keep_days'].set('0')
        self.assertEqual(dlg.save()['minute_keep_days'], 0)
        self.assertTrue(self.world.drain(lambda: not dlg.winfo_exists(), tk_root=self.root))
        self.assertEqual(self.world.core_cfg.get_CFG_by_key(KEY)['minute_keep_days'], 0)

    def test_counter_check_without_the_core_save_stays_off(self):
        """ no client: nothing read, Save off, the file's values never shown """
        from gui.plots.statistic.retention_dlg import RetentionDialog
        dlg = RetentionDialog(self.win, self.win._getTabStr, owner=SimpleNamespace())
        self.root.update()
        self.assertFalse(dlg.area.ready)
        self.assertEqual(dlg.vars['minute_keep_days'].get(), '30')          # factory value, not a file value
        self.assertTrue(dlg._area_button.instate(['disabled']))
        dlg.destroy()

    def test_dialog_fits_in_every_language(self):
        from gui.gui_classes import guiCL_fit
        from gui.plots.statistic.retention_dlg import RetentionDialog
        from fnc.str_fnc import get_strTab
        rows = []
        for lang in range(len(LANG_IND)):
            dlg = RetentionDialog(self.win, lambda key, la=lang: get_strTab(key, la))
            self.root.update()
            rows += [(lang, r) for r in guiCL_fit.overflow(dlg)]
            self.assertLess(dlg.winfo_reqwidth(), 1280)
            dlg.destroy()
        self.assertEqual(rows, [])


if __name__ == '__main__':
    unittest.main()
