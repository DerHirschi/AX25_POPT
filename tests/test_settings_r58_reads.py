import cli  # noqa: F401  (import order: avoids circular imports)
"""R58 (KOORDINATION>CONFIG-80): the settings pages read the config through the mirror (SettingsTab.cfg_view ->
gui/settings/cfg_write.mirror_of), not through POPT_CFG (S2 ratchet POPT_CFG_read).

- with a main window the page reads its mirror (one fill per area, later reads are hits);
- without one the local mirror reads the page module's POPT_CFG fresh every time (cache=False): a getter or a
  config patched without a new area version is seen at once. Counter-check: a caching mirror keeps the old copy.
"""
import os
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from cfg.cfg_mirror import CfgMirror
from cfg.popt_config import POPT_CFG
from log_assert import assert_no_logs
from tests.display_ok import display_ok


class LocalMirrorFreshTest(unittest.TestCase):
    def test_local_mirror_reads_fresh(self):
        from gui.settings.cfg_write import mirror_of
        owner = SimpleNamespace()
        with patch.object(POPT_CFG, 'get_db_cfg', return_value={'backend': 'sqlite', 'n': 1}):
            first = mirror_of(owner).get_db_cfg()
        with patch.object(POPT_CFG, 'get_db_cfg', return_value={'backend': 'sqlite', 'n': 2}):
            second = mirror_of(owner).get_db_cfg()
        self.assertEqual((first['n'], second['n']), (1, 2))
        self.assertIsNot(mirror_of(owner).get_db_cfg(), mirror_of(owner).get_db_cfg())      # a copy per read

    def test_counter_check_caching_mirror_keeps_its_copy(self):
        mirror = CfgMirror(cfg=POPT_CFG)
        with patch.object(POPT_CFG, 'get_db_cfg', return_value={'n': 1}):
            mirror.get_db_cfg()
        with patch.object(POPT_CFG, 'get_db_cfg', return_value={'n': 2}):
            self.assertEqual(mirror.get_db_cfg(), {'n': 1})         # same area version: the cached copy


class _Tk(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not display_ok():
            raise unittest.SkipTest('no display (use xvfb-run)')
        import tkinter as tk
        try:
            cls.root = tk.Tk()
        except tk.TclError:
            raise unittest.SkipTest('Tk not available')
        cls.root.withdraw()

    @classmethod
    def tearDownClass(cls):
        cls.root.destroy()


PAGES = (
    ('gui.settings.guiDBSettings', 'DBSettings', ('db_cfg', 'db_maint_cfg', 'sd_mode_cfg')),     # P164 S7: tab SD card
    ('gui.settings.guiFTSettings', 'FTSettings', ('ft_cfg', 'log_cfg')),
    ('gui.settings.guiNetInventorySettings', 'NetInventorySettings', ('net_inventory',)),
    ('gui.settings.guiConverseSettings', 'ConverseSettings', ('converse', 'port_cfgs', 'stat_cfgs')),
    ('gui.settings.guiWebSettings', 'WebSettings', ('web',)),
    ('gui.settings.guiPrinterSettings', 'PrinterSettings', ('printer_cfg',)),
    ('gui.settings.guiNotifySettings', 'NotifySettings', ('notify', 'bbs_main')),   # bbs_main: the sysop call (CONFIG-95)
    ('gui.settings.guiMonColorSettings', 'MonColorSettings', ('bbs_main',)),
)


class PagesReadTheMirrorTest(_Tk):
    def build(self, module, cls, settings_win):
        import importlib
        from tkinter import ttk
        nb = ttk.Notebook(self.root)
        self.addCleanup(nb.destroy)
        page = getattr(importlib.import_module(module), cls)(nb, settings_win)
        return page

    def test_pages_read_the_main_window_mirror(self):
        for module, cls, areas in PAGES:
            with self.subTest(page=cls):
                mirror = CfgMirror(cfg=POPT_CFG)
                win = SimpleNamespace(_root_win=SimpleNamespace(cfg_mirror=mirror))
                with assert_no_logs(self, 'PoPT'):
                    page = self.build(module, cls, win)
                    self.assertFalse(page.has_changes())
                    self.assertFalse(page.save_config())            # nothing changed: nothing written
                self.assertGreater(mirror.fills + mirror.hits, 0)
                self.assertLessEqual(set(mirror._seen), set(areas))     # only its own areas
                self.assertEqual(mirror.tampered(), [])                 # the shared copies stay untouched

    def test_counter_check_without_main_window_no_main_mirror(self):
        for module, cls, _areas in PAGES:
            with self.subTest(page=cls):
                mirror = CfgMirror(cfg=POPT_CFG)
                page = self.build(module, cls, SimpleNamespace(_root_win=SimpleNamespace()))
                self.assertFalse(page.has_changes())
                self.assertEqual(mirror.fills + mirror.hits, 0)


if __name__ == '__main__':
    unittest.main()
