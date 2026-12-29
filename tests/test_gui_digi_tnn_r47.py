import cli  # noqa: F401  (import order: avoids circular imports)
"""R47 (KOORDINATION>GUI-2-36, DEV-NetRom e01feedcb): the TNN options of digi_cfg (downlink_path, collision_ssid,
ssid_port_ui_only, ui_port_ssid, alias_any_ssid) on the third tab 'Like TNN' of the digipeater settings, all as
before by default; short tooltips (the onward path too), texts in 11 languages.
The page fit (all languages, themes, +10 %) is in test_gui_settings_pages_fit (filled_config has digi stations).
Invented calls MD<n>xxx."""
import os
import tkinter as tk
import unittest

from cfg.default_config import getNew_digi_cfg
from gui.settings import digi_model as model
from tests.display_ok import display_ok

BOOLS = ('collision_ssid', 'ssid_port_ui_only', 'ui_port_ssid', 'alias_any_ssid')
TEXTS = ('cfg_digi_page_tnn', 'cfg_digi_tnn', 'cfg_digi_downlink', 'cfg_digi_downlink_tip', 'cfg_digi_downlink_full',
         'cfg_digi_downlink_entry', 'cfg_digi_collision_ssid', 'cfg_digi_collision_ssid_tip', 'cfg_digi_ssid_ui_only',
         'cfg_digi_ssid_ui_only_tip', 'cfg_digi_ui_port_ssid', 'cfg_digi_ui_port_ssid_tip', 'cfg_digi_alias_any_ssid',
         'cfg_digi_alias_any_ssid_tip', 'cfg_digi_tnn_hint')


class TestTnnModel(unittest.TestCase):
    def test_defaults_as_before(self):
        form = model.form_from_cfg(getNew_digi_cfg())
        self.assertEqual(form['downlink_path'], 'full')
        self.assertEqual([form[key] for key in BOOLS], [False] * 4)
        cfg, errors = model.collect(form, getNew_digi_cfg())
        self.assertEqual(errors, [])
        self.assertFalse(model.is_changed(cfg, getNew_digi_cfg()))

    def test_saved(self):
        form = model.form_from_cfg(getNew_digi_cfg())
        form.update(downlink_path='entry', **{key: True for key in BOOLS})
        cfg, errors = model.collect(form, getNew_digi_cfg())
        self.assertEqual(errors, [])
        self.assertEqual(cfg['downlink_path'], 'entry')
        self.assertEqual([cfg[key] for key in BOOLS], [True] * 4)
        self.assertTrue(model.is_changed(cfg, getNew_digi_cfg()))
        self.assertEqual(model.form_from_cfg(cfg)['downlink_path'], 'entry')

    def test_bad_stored_path_shown_as_full(self):
        self.assertEqual(model.form_from_cfg(dict(getNew_digi_cfg(), downlink_path='x'))['downlink_path'], 'full')

    def test_texts_in_every_language(self):
        from cfg.string_tab_config import _build
        table = _build()
        for key in TEXTS:
            with self.subTest(key=key):
                self.assertEqual(len(table[key]), 11)
                self.assertTrue(all(text.strip() for text in table[key]))
        for key in [k for k in TEXTS if k.endswith('_tip')]:
            self.assertTrue(all(len(text) <= 200 for text in table[key]), key)     # short tooltips


@unittest.skipUnless(display_ok(), 'no display')
class TestTnnTab(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError:
            self.skipTest('Tk not available')
        self.root.withdraw()
        self.addCleanup(self.root.destroy)

    def tab(self, **cfg):
        from gui.settings.guiDigiSettings import DIGI_cfg_Tab
        tab = DIGI_cfg_Tab(self.root, dict(getNew_digi_cfg(), digi_enabled=True, **cfg))
        tab.pack()
        self.root.update()
        return tab

    def widgets(self, tab):
        page = tab.nametowidget(tab._pages.tabs()[2])
        out = {}
        for widget in _walk(page):
            if widget.winfo_class() in ('TCheckbutton', 'TRadiobutton'):
                var = str(widget.cget('variable'))
                key = [k for k, v in tab._vars.items() if str(v) == var][0]
                out.setdefault(key, []).append(widget)
        return out

    def test_third_tab_holds_the_options(self):
        tab = self.tab()
        self.assertEqual(len(tab._pages.tabs()), 3)
        widgets = self.widgets(tab)
        self.assertEqual(sorted(widgets), sorted(BOOLS + ('downlink_path',)))
        self.assertEqual(len(widgets['downlink_path']), 2)

    def test_greyed(self):
        tab = self.tab()
        widgets = self.widgets(tab)
        tab._vars['managed_digi'].set(False)
        tab._set_states()
        for key, managed in (('downlink_path', True), ('collision_ssid', True), ('ui_port_ssid', True),
                             ('ssid_port_ui_only', False), ('alias_any_ssid', False)):
            with self.subTest(key=key):
                self.assertEqual(widgets[key][0].instate(['disabled']), managed)
        tab._vars['digi_enabled'].set(False)
        tab._set_states()
        self.assertTrue(all(w.instate(['disabled']) for ws in widgets.values() for w in ws))

    def test_saved_from_the_tab(self):
        tab = self.tab()
        tab._vars['downlink_path'].set('entry')
        for key in BOOLS:
            tab._vars[key].set(True)
        cfg, errors = tab.get_cfg_fm_vars(getNew_digi_cfg())
        self.assertEqual(errors, [])
        self.assertEqual((cfg['downlink_path'], [cfg[key] for key in BOOLS]), ('entry', [True] * 4))
        self.assertEqual(self.tab(downlink_path='entry')._vars['downlink_path'].get(), 'entry')


def _walk(widget):
    for child in widget.winfo_children():
        yield child
        yield from _walk(child)


if __name__ == '__main__':
    unittest.main()
