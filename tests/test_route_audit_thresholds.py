"""L4 (gap audit): the 16 values of route_audit_cfg had no field. Expert group 'Thresholds …' in the route audit
window: every value has a field, values are clamped like the config normalization, hidden suggestions stay,
the running engine uses the new values at once, the dialog fits without scrolling in every language.
R67: the dialog shows the core's values (cfg.get) and saves only with routing.audit_set, never into the GUI
computer's file (tests/core_cfg_world: two configs, real LocalClient, the real facade command)."""
import os
import time
import tkinter as tk
import unittest
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: F401  (import order: avoids circular imports)
from cfg.constant import LANG_IND
from cfg.route_audit_cfg import DEFAULTS, LIMITS
from core.route_audit.engine import get_engine
from core.statistics.hub import StatisticsHub
from gui.route_audit.thresholds_dlg import KEYS, ThresholdsDialog, load_cfg
from tests.test_route_audit import FakeMH, provider
from tests.stats_facade_fake import stats_facade
import core.routing.routing_ui_port  # noqa: F401,E402  (registers routing.audit_set)
from core_cfg_world import CoreCfgWorld  # noqa: E402
from tests.display_ok import display_ok


KEY = 'route_audit_cfg'


class TestFields(unittest.TestCase):
    def test_every_value_has_a_field(self):
        self.assertEqual(sorted(KEYS), sorted(LIMITS))
        self.assertEqual(len(KEYS), len(set(KEYS)))

    def test_old_config_factory_values(self):
        cfg = load_cfg(None)
        self.assertEqual({k: cfg[k] for k in KEYS}, DEFAULTS)


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class TestDialog(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.root.withdraw()
        self.hidden = {'sug1': [time.time() + 999, 'sig']}
        self.world = CoreCfgWorld(self, {KEY: {'a2_min_tries': 9, 'hidden': dict(self.hidden)}},
                                  gui={KEY: {'a2_min_tries': 3, 'window_days': 20}})
        self.hub = StatisticsHub(None, factories=())
        self.hub.register(provider(FakeMH()))
        core = SimpleNamespace(get_statistics=lambda: self.hub)
        self.world.core.get_statistics = lambda: self.hub
        self.world.core.get_routing_engine = lambda: None               # the route audit without NET/ROM routing
        root_win = self.world.main
        root_win.main_win, root_win.toplevel_manager = self.root, SimpleNamespace()
        root_win.get_ui_client = lambda: stats_facade(core)             # R64 S2: stats.*
        from gui.route_audit.window import RouteAuditWindow
        self.win = RouteAuditWindow(root_win)

    def open(self, dlg=None):
        dlg = dlg or self.win._thresholds()
        self.assertTrue(self.world.drain(lambda: dlg.area.ready, tk_root=self.root))
        return dlg

    def tearDown(self):
        if hasattr(self, 'win'):
            self.win.destroy_win()
            self.hub.stop(timeout=2.0)
            self.root.destroy()

    def test_save_clamps_keeps_hidden_and_applies_in_the_core(self):
        engine = get_engine(self.hub)
        with mock.patch.object(self.win.model, 'suggestions_changed') as changed:
            dlg = self.open()
            self.assertIs(self.win._thresholds(), dlg)
            self.assertEqual(dlg.vars['a2_min_tries'].get(), '9')           # the core's, not the file's 3
            dlg.vars['p1_max_hops'].set('99')                     # above 7 -> 7
            dlg.vars['n3_dead_h'].set('x')                        # not a number: stored value stays
            dlg.vars['window_days'].set('10')
            saved = dlg.save()
            changed.assert_not_called()                           # only when the core took them
            self.assertTrue(self.world.drain(lambda: not dlg.winfo_exists(), tk_root=self.root))
        self.assertEqual((saved['p1_max_hops'], saved['n3_dead_h'], saved['window_days']), (7, 24, 10))
        stored = self.world.core_cfg.get_CFG_by_key(KEY)
        self.assertEqual((stored['p1_max_hops'], stored['window_days'], stored['a2_min_tries']), (7, 10, 9))
        self.assertEqual(stored['hidden'], self.hidden)                    # the core keeps them
        self.assertEqual(self.world.gui_cfg.get_CFG_by_key(KEY), {'a2_min_tries': 3, 'window_days': 20})
        self.assertEqual(engine.settings()['window_days'], 10)          # the running engine
        changed.assert_called_once_with()
        self.assertEqual(dlg.save_result, (True, ''))

    def test_counter_check_without_the_core(self):
        """ no client: Save off, the factory values (not the file's); a forced save reaches nothing, stays open """
        dlg = ThresholdsDialog(self.win, self.win._getTabStr, owner=SimpleNamespace())
        self.root.update()
        self.assertTrue(dlg._area_button.instate(['disabled']))
        self.assertEqual(dlg.vars['a2_min_tries'].get(), str(DEFAULTS['a2_min_tries']))
        dlg.save()
        self.assertEqual(dlg.save_result[0], False)
        self.assertTrue(dlg.winfo_exists())
        self.assertEqual(self.world.core_cfg.get_CFG_by_key(KEY)['a2_min_tries'], 9)
        self.assertEqual(self.world.gui_cfg.get_CFG_by_key(KEY), {'a2_min_tries': 3, 'window_days': 20})
        dlg.destroy()

    def test_defaults_button(self):
        dlg = self.open(ThresholdsDialog(self.win, self.win._getTabStr))
        dlg.defaults()
        self.assertEqual({k: int(v.get()) for k, v in dlg.vars.items()}, DEFAULTS)
        dlg.destroy()

    def test_fits_without_scrolling_in_every_language(self):
        from fnc.str_fnc import get_strTab
        for lang in range(len(LANG_IND)):
            dlg = ThresholdsDialog(self.win, lambda key, la=lang: get_strTab(key, la))
            self.root.update()
            for key in ('ra_th_title', 'ra_th_hint', 'ra_th_button') + tuple(f'ra_th_{k}' for k in KEYS):
                text = get_strTab(key, lang)
                self.assertTrue(text and text != key, (key, lang))
            self.assertLess(dlg.winfo_reqwidth(), 1280, lang)
            self.assertLess(dlg.winfo_reqheight(), 720 - 80, lang)          # 1280x720 with title bar/taskbar
            dlg.destroy()


if __name__ == '__main__':
    unittest.main()
