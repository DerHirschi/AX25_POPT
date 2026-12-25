"""L4 (gap audit): the 16 values of route_audit_cfg had no field. Expert group 'Thresholds …' in the route audit
window: every value has a field, values are clamped like the config normalization, hidden suggestions stay,
the running engine uses the new values at once, the dialog fits without scrolling in every language."""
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


class FakeCfg:
    def __init__(self, stored=None):
        self.stored = stored

    def get_CFG_by_key(self, key):
        assert key == 'route_audit_cfg'
        return self.stored

    def set_CFG_by_key(self, key, data):
        self.stored = data

    def save_MAIN_CFG_to_file(self):        # routing.audit_set without routing writes at once (R58)
        self.saved = getattr(self, 'saved', 0) + 1


class TestFields(unittest.TestCase):
    def test_every_value_has_a_field(self):
        self.assertEqual(sorted(KEYS), sorted(LIMITS))
        self.assertEqual(len(KEYS), len(set(KEYS)))

    def test_old_config_factory_values(self):
        cfg = load_cfg(FakeCfg(None))
        self.assertEqual({k: cfg[k] for k in KEYS}, DEFAULTS)


@unittest.skipUnless(os.environ.get('DISPLAY'), 'needs a display (xvfb-run)')
class TestDialog(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.root.withdraw()
        self.hub = StatisticsHub(None, factories=())
        self.hub.register(provider(FakeMH()))
        core = SimpleNamespace(get_statistics=lambda: self.hub)
        root_win = SimpleNamespace(main_win=self.root, toplevel_manager=SimpleNamespace(),
                                   get_ui_client=lambda: stats_facade(core))       # R64 S2: stats.*
        from gui.route_audit.window import RouteAuditWindow
        self.win = RouteAuditWindow(root_win)

    def tearDown(self):
        if hasattr(self, 'win'):
            self.win.destroy_win()
            self.hub.stop(timeout=2.0)
            self.root.destroy()

    def test_save_clamps_keeps_hidden_and_applies(self):
        cfg = FakeCfg({'a2_min_tries': 9, 'hidden': {'sug1': [time.time() + 999, 'sig']}})
        engine = get_engine(self.hub)
        from tests.test_route_audit_window import facade_calls
        facade_calls(self, self.hub)
        with mock.patch('cfg.popt_config.POPT_CFG', cfg), \
                mock.patch.object(self.win.model, 'suggestions_changed') as changed:
            dlg = self.win._thresholds()
            self.assertIs(self.win._thresholds(), dlg)
            self.assertEqual(dlg.vars['a2_min_tries'].get(), '9')
            dlg.vars['p1_max_hops'].set('99')                     # above 7 -> 7
            dlg.vars['n3_dead_h'].set('x')                        # not a number: stored value stays
            dlg.vars['window_days'].set('10')
            saved = dlg.save()
        self.assertEqual((saved['p1_max_hops'], saved['n3_dead_h'], saved['window_days']), (7, 24, 10))
        self.assertIn('sug1', saved['hidden'])
        self.assertEqual(cfg.stored, saved)
        self.assertEqual(engine.settings()['window_days'], 10)          # the running engine
        changed.assert_called_once_with()
        self.assertEqual([n for n, _a in self.facade_log], ['routing.audit_set'])     # over the facade (R58)
        self.assertNotIn('hidden', self.facade_log[0][1]['values'])

    def test_defaults_button(self):
        dlg = ThresholdsDialog(self.win, self.win._getTabStr, FakeCfg({'a1_direct_days': 50}))
        dlg.defaults()
        self.assertEqual({k: int(v.get()) for k, v in dlg.vars.items()}, DEFAULTS)
        dlg.destroy()

    def test_fits_without_scrolling_in_every_language(self):
        from fnc.str_fnc import get_strTab
        for lang in range(len(LANG_IND)):
            dlg = ThresholdsDialog(self.win, lambda key, la=lang: get_strTab(key, la), FakeCfg(None))
            self.root.update()
            for key in ('ra_th_title', 'ra_th_hint', 'ra_th_button') + tuple(f'ra_th_{k}' for k in KEYS):
                text = get_strTab(key, lang)
                self.assertTrue(text and text != key, (key, lang))
            self.assertLess(dlg.winfo_reqwidth(), 1280, lang)
            self.assertLess(dlg.winfo_reqheight(), 720 - 80, lang)          # 1280x720 with title bar/taskbar
            dlg.destroy()


if __name__ == '__main__':
    unittest.main()
