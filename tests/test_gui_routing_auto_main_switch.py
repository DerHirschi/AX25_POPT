import cli  # noqa: F401  (import order: avoids circular imports)
"""KOORDINATION>NETROM-97 (user wish R43): the global AutoRoute switch (routing['auto']['enabled'], before only
in the side frame Set > GL) gets a place in Routing > Configuration > Autorouting. Same key; saved with the draft,
the engine applies it on the config load like ROUTING AUTO ON|OFF. Tooltip from param_doc 'auto.enabled'. The fit
of the tab at 1280x720 / 1536x810 in all languages is checked by test_gui_routing_fit (every tab of ConfigTab)."""
import os
import tkinter as tk
import unittest
from tkinter import ttk
from unittest.mock import MagicMock

from cfg.constant import LANG_IND
from cfg.popt_config import POPT_CFG
from cfg.string_tab_routing import STR_TABLE_ROUTING
from core.routing import param_doc
from gui.routing import param_tips as pt
from gui.routing.auto_model import collect_auto
from tests.display_ok import display_ok


class TestModel(unittest.TestCase):
    def test_label_in_every_language(self):
        texts = STR_TABLE_ROUTING['rt_auto_enabled']
        self.assertEqual(len(texts), len(LANG_IND))
        self.assertTrue(all(t.startswith('AutoRoute') for t in texts))

    def test_tooltip_key_is_documented_and_points_here(self):
        key = pt.auto_key('enabled')
        self.assertIn(key, pt.gui_keys())
        self.assertTrue(pt.tip(key, 0) and pt.tip(key, 1))
        doc = param_doc.doc(key)
        self.assertIn('Autorouting', doc.gui[0])
        self.assertNotIn('Hauptfenster', doc.gui[0])

    def test_collect_takes_the_switch(self):
        base = dict(enabled=True, ports={0: 1})
        self.assertIs(collect_auto(base, {0: 1}, dict(enabled=False))['enabled'], False)
        self.assertIs(collect_auto(base, {0: 1}, {})['enabled'], True)       # no value: stays as stored


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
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
        saved = POPT_CFG.get_routing_cfg()
        self.addCleanup(POPT_CFG.set_routing_cfg, saved)

    def build(self, enabled: bool):
        from gui.routing.tab_config import ConfigTab
        routing = POPT_CFG.get_routing_cfg()
        routing['auto'] = dict(routing.get('auto', {}) or {}, enabled=enabled)
        POPT_CFG.set_routing_cfg(routing)
        top = tk.Toplevel(self.root)
        self.addCleanup(top.destroy)
        nb = ttk.Notebook(top)
        nb.pack(fill=tk.BOTH, expand=True)
        window = MagicMock()
        window.popt = MagicMock()
        self.submitted = []

        def command(name, on_done, draft, base):      # routing.config_apply (S2 facade, NETROM-121)
            self.assertEqual(name, 'routing.config_apply')
            self.submitted.append(draft)
            on_done(dict(ok=True, cfg=draft, overwritten=[], warnings=[]), None)
        window.command = command
        window.port_choices.return_value = {0: ('P0', 'KISS')}
        tab = ConfigTab(nb, window)
        nb.add(tab, text='cfg')
        top.update()
        return tab

    def test_shows_the_stored_state(self):
        self.assertIs(self.build(False)._auto_enabled.get(), False)
        self.assertIs(self.build(True)._auto_enabled.get(), True)

    def test_switch_off_is_saved_with_the_draft(self):
        tab = self.build(True)
        tab._auto_enabled.set(False)
        tab._mark()
        self.assertNotIn('disabled', tab._save_btn.state())
        tab._save()
        self.assertEqual(len(self.submitted), 1)
        self.assertIs(self.submitted[0]['auto']['enabled'], False)

    def test_untouched_switch_keeps_the_state(self):
        tab = self.build(False)
        self.assertIs(tab._collect()['auto']['enabled'], False)


if __name__ == '__main__':
    unittest.main()
