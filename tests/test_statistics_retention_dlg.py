"""S2b: retention of the port statistic in the statistics window (menu Data -> Retention …). Without it the
section 'stat_compaction' (DEV-Config e916ff42) would be the next gap without a setter. Values 0 or 2..3650 like
the DEV-Config normalization; old configs without the section show the factory values; unknown keys stay."""
import os
import tkinter as tk
import unittest
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: F401  (import order: avoids circular imports)
from cfg.constant import LANG_IND
from core.statistics.hub import StatisticsHub
from gui.plots.statistic.retention_dlg import load_cfg
from stats_facade_fake import stats_facade


class FakeCfg:
    def __init__(self, stored=None):
        self.stored = stored
        self.written = []

    def get_CFG_by_key(self, key):
        assert key == 'stat_compaction'
        return self.stored

    def set_CFG_by_key(self, key, data):
        self.written.append(dict(data))
        self.stored = data


class TestLoad(unittest.TestCase):
    def test_old_config_factory_values(self):
        self.assertEqual(load_cfg(FakeCfg(None)), {'minute_keep_days': 30, 'hour_keep_days': 400})

    def test_stored_values(self):
        self.assertEqual(load_cfg(FakeCfg({'minute_keep_days': 0, 'hour_keep_days': 90}))['minute_keep_days'], 0)


@unittest.skipUnless(os.environ.get('DISPLAY'), 'needs a display (xvfb-run)')
class TestDialog(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.root.withdraw()
        self.hub = StatisticsHub(None, factories=())
        core = SimpleNamespace(get_statistics=lambda: self.hub)
        root_win = SimpleNamespace(main_win=self.root, toplevel_manager=SimpleNamespace(),
                                   get_PH_mainGUI=lambda: core,
                                   get_ui_client=lambda: stats_facade(core))
        from gui.plots.statistic.window import StatWindow
        self.win = StatWindow(root_win)

    def tearDown(self):
        if hasattr(self, 'win'):
            self.win.destroy_win()
            self.hub.stop(timeout=2.0)
            self.root.destroy()

    def test_menu_entry_and_save(self):
        menubar = self.root.nametowidget(self.win.cget('menu'))
        data_menu = self.root.nametowidget(menubar.entrycget(0, 'menu'))
        labels = [data_menu.entrycget(i, 'label') for i in range(data_menu.index('end') + 1)
                  if data_menu.type(i) == 'command']
        self.assertIn(self.win._getTabStr('stat_ret_menu'), labels)
        cfg = FakeCfg({'minute_keep_days': 30, 'hour_keep_days': 400, 'future_key': 1})
        with mock.patch('cfg.popt_config.POPT_CFG', cfg):
            dlg = self.win._retention()
            self.assertIs(self.win._retention(), dlg)
            dlg.vars['minute_keep_days'].set('1')                  # -> 2 (DEV-Config rule)
            dlg.vars['hour_keep_days'].set('x')                    # not a number: stored value stays
            saved = dlg.save()
        self.assertEqual(saved, {'minute_keep_days': 2, 'hour_keep_days': 400, 'future_key': 1})
        self.assertFalse(dlg.winfo_exists())

    def test_zero_means_never(self):
        cfg = FakeCfg(None)
        with mock.patch('cfg.popt_config.POPT_CFG', cfg):
            dlg = self.win._retention()
            dlg.vars['minute_keep_days'].set('0')
            self.assertEqual(dlg.save()['minute_keep_days'], 0)

    def test_dialog_fits_in_every_language(self):
        from gui.gui_classes import guiCL_fit
        from gui.plots.statistic.retention_dlg import RetentionDialog
        from fnc.str_fnc import get_strTab
        rows = []
        for lang in range(len(LANG_IND)):
            dlg = RetentionDialog(self.win, lambda key, la=lang: get_strTab(key, la), FakeCfg(None))
            self.root.update()
            rows += [(lang, r) for r in guiCL_fit.overflow(dlg)]
            self.assertLess(dlg.winfo_reqwidth(), 1280)
            dlg.destroy()
        self.assertEqual(rows, [])


if __name__ == '__main__':
    unittest.main()
