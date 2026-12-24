import cli  # noqa: F401  (import order: avoids circular imports)
"""KOORDINATION>NETROM-92 (gap audit R42 B): the route audit thresholds (route_audit_cfg) get fields in
Routing > Configuration > Route audit. Model (Tk-free) and the tab: bad values block saving, a save stores the
thresholds, keeps the hidden suggestions and hands them to a running audit engine. The fit of the tab at
1280x720 / 1536x810 in all languages is checked by test_gui_routing_fit (every tab of ConfigTab)."""
import os
import tkinter as tk
import unittest
from tkinter import ttk
from unittest.mock import MagicMock

from cfg.constant import LANG_IND
from cfg.popt_config import POPT_CFG
from cfg.route_audit_cfg import CFG_KEY, DEFAULTS, LIMITS
from cfg.string_tab_routing import STR_TABLE_ROUTING
from gui.routing import audit_model as am


class FakeCfg:
    def __init__(self, value=None):
        self.value = value

    def get_CFG_by_key(self, key):
        assert key == CFG_KEY
        return self.value

    def set_CFG_by_key(self, key, value):
        assert key == CFG_KEY
        self.value = value


class TestModel(unittest.TestCase):
    def test_every_threshold_has_a_field_label_and_schema_help(self):
        # the BBS thresholds (b*, PRIO 87) are set in the route audit window only (Thresholds …)
        self.assertEqual(sorted(am.KEYS), sorted(k for k in LIMITS if not k.startswith('b')))
        self.assertEqual(len(am.KEYS), len(set(am.KEYS)))
        for key in am.KEYS:
            texts = STR_TABLE_ROUTING[am.label_key(key)]
            self.assertEqual(len(texts), len(LANG_IND), key)
            self.assertTrue(all(texts), key)
            self.assertTrue(am.help_text(key, 0) and am.help_text(key, 1), key)
        for key in ('rt_cfg_audit', 'rt_audit_hint', 'rt_audit_invalid') + tuple(g for g, _k in am.GROUPS):
            self.assertEqual(len(STR_TABLE_ROUTING[key]), len(LANG_IND), key)
            self.assertTrue(all(STR_TABLE_ROUTING[key]), key)
        self.assertTrue(all('{keys}' in t for t in STR_TABLE_ROUTING['rt_audit_invalid']))

    def test_form_and_collect_round_trip(self):
        stored = dict(DEFAULTS, hidden={'x': [1, 'sig']})
        values = am.form(stored)
        self.assertEqual(values['n1_changes'], str(DEFAULTS['n1_changes']))
        values['n1_changes'] = ' 9 '
        new, bad = am.collect(values, stored)
        self.assertEqual(bad, [])
        self.assertEqual(new['n1_changes'], 9)
        self.assertEqual(new['hidden'], {'x': [1, 'sig']})
        self.assertTrue(am.changed(new, stored))
        self.assertFalse(am.changed(am.collect(am.form(stored), stored)[0], stored))

    def test_bad_values_are_reported_not_clamped(self):
        stored = dict(DEFAULTS)
        values = am.form(stored)
        low, high = LIMITS['p1_max_hops']
        values.update(p1_max_hops=str(high + 1), a2_bad_pct='x', n3_dead_h='', window_days=str(low - 1 or -1))
        new, bad = am.collect(values, stored)
        self.assertEqual(sorted(bad), ['a2_bad_pct', 'n3_dead_h', 'p1_max_hops', 'window_days'])
        self.assertEqual(new['p1_max_hops'], DEFAULTS['p1_max_hops'])

    def test_store_keeps_hidden_written_meanwhile(self):
        cfg = FakeCfg(dict(DEFAULTS, hidden={}))
        new, _bad = am.collect(dict(am.form(DEFAULTS), a3_dead_days='12'), cfg.value)
        cfg.value = dict(cfg.value, hidden={'later': [5, 's']})     # the engine hid one in between
        am.store(cfg, new)
        self.assertEqual(cfg.value['a3_dead_days'], 12)
        self.assertEqual(cfg.value['hidden'], {'later': [5, 's']})
        self.assertEqual(am.load(cfg)['a3_dead_days'], 12)

    def test_load_without_stored_value(self):
        self.assertEqual(am.form(am.load(FakeCfg(None))), {k: str(DEFAULTS[k]) for k in am.KEYS})

    def test_apply_to_engine(self):
        engine = MagicMock()
        popt = MagicMock()
        popt.get_statistics.return_value.route_audit = engine
        self.assertTrue(am.apply_to_engine(popt, dict(DEFAULTS, n4_dests=7)))
        self.assertEqual(engine.configure.call_args[0][0]['n4_dests'], 7)
        self.assertFalse(am.apply_to_engine(None, DEFAULTS))
        hub = MagicMock(spec=[])                                    # hub without an audit engine yet
        popt.get_statistics.return_value = hub
        self.assertFalse(am.apply_to_engine(popt, DEFAULTS))
        popt.get_statistics.side_effect = RuntimeError('no statistics')
        self.assertFalse(am.apply_to_engine(popt, DEFAULTS))


@unittest.skipUnless(os.environ.get('DISPLAY'), 'needs a display (xvfb-run)')
class TestTab(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            cls.root = tk.Tk()
        except tk.TclError:
            raise unittest.SkipTest('Tk not available')
        cls.root.withdraw()

    @classmethod
    def tearDownClass(cls):
        cls.root.destroy()

    def setUp(self):
        self.saved = POPT_CFG.get_CFG_by_key(CFG_KEY)
        POPT_CFG.set_CFG_by_key(CFG_KEY, dict(DEFAULTS, hidden={'id1': [2, 'sig']}))
        self.addCleanup(POPT_CFG.set_CFG_by_key, CFG_KEY, self.saved)

    def build(self, fail=False):
        from gui.routing.tab_config import ConfigTab
        top = tk.Toplevel(self.root)
        self.addCleanup(top.destroy)
        nb = ttk.Notebook(top)
        nb.pack(fill=tk.BOTH, expand=True)
        window = MagicMock()
        window.popt = MagicMock()
        self.engine = window.popt.get_statistics.return_value.route_audit

        def command(name, on_done, draft, base):      # routing.config_apply (S2 facade, NETROM-121)
            if fail:
                on_done(None, RuntimeError('disk full'))
            else:
                on_done(dict(ok=True, cfg=base, overwritten=[], warnings=[]), None)
        window.command = command
        window.port_choices.return_value = {0: ('P0', 'KISS')}
        tab = ConfigTab(nb, window)
        nb.add(tab, text='cfg')
        top.update()
        return tab

    def test_tab_shows_stored_thresholds(self):
        tab = self.build()
        texts = [tab._nb.tab(i, 'text') for i in range(tab._nb.index('end'))]
        self.assertIn(STR_TABLE_ROUTING['rt_cfg_audit'][POPT_CFG.get_guiCFG_language()], texts)
        self.assertEqual({k: v.get() for k, v in tab._audit.items()}, {k: str(DEFAULTS[k]) for k in am.KEYS})

    def test_bad_value_blocks_saving(self):
        tab = self.build()
        tab._audit['n5_diff_pct'].set('500')
        self.assertIn('disabled', tab._save_btn.state())
        self.assertIn(STR_TABLE_ROUTING['rt_audit_n5_diff_pct'][POPT_CFG.get_guiCFG_language()],
                      tab._check.get('1.0', tk.END))
        tab._save()
        self.assertEqual(POPT_CFG.get_CFG_by_key(CFG_KEY)['n5_diff_pct'], DEFAULTS['n5_diff_pct'])
        tab._audit['n5_diff_pct'].set('15')
        self.assertNotIn('disabled', tab._save_btn.state())

    def test_save_stores_keeps_hidden_and_tells_the_engine(self):
        tab = self.build()
        tab._audit['n1_changes'].set('8')
        tab._save()
        stored = POPT_CFG.get_CFG_by_key(CFG_KEY)
        self.assertEqual(stored['n1_changes'], 8)
        self.assertEqual(stored['hidden'], {'id1': [2, 'sig']})
        self.assertEqual(self.engine.configure.call_args[0][0]['n1_changes'], 8)
        self.assertEqual(tab._audit_base['n1_changes'], 8)

    def test_failed_routing_save_takes_the_thresholds_back(self):
        tab = self.build(fail=True)
        tab._audit['n1_changes'].set('8')
        tab._save()
        self.assertEqual(POPT_CFG.get_CFG_by_key(CFG_KEY)['n1_changes'], DEFAULTS['n1_changes'])
        self.engine.configure.assert_not_called()

    def test_unchanged_thresholds_are_not_written(self):
        tab = self.build()
        before = POPT_CFG.get_CFG_by_key(CFG_KEY)
        tab._save()
        self.assertIs(POPT_CFG.get_CFG_by_key(CFG_KEY), before)
        self.engine.configure.assert_not_called()

    def test_reload_reads_the_stored_value(self):
        tab = self.build()
        POPT_CFG.set_CFG_by_key(CFG_KEY, dict(DEFAULTS, p2_silent_min=45))
        tab._reload()
        self.assertEqual(tab._audit['p2_silent_min'].get(), '45')


if __name__ == '__main__':
    unittest.main()
