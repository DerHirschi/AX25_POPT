import cli  # noqa: F401  (import order: avoids circular imports)
"""R46 S1 (KOORDINATION>GUI-2-35, DEV-AX25 fa894f022): the digi_cfg list digi_ssids (SSIDs 1-15 the digi also works
for when the station call has no SSID; empty = every SSID with a port of that number) has a field on the second
tab ('more') of the digipeater settings: text "1, 7", saved as a sorted list; an unchanged text is not written back.
The page fit (all languages, themes, +10 %) is in test_gui_settings_pages_fit (filled_config has digi stations).
Invented calls MD<n>xxx."""
import os
import tkinter as tk
import unittest
from tkinter import ttk

from cfg.default_config import getNew_digi_cfg
from gui.settings import digi_model as model


class TestDigiSsidsModel(unittest.TestCase):
    def test_default_empty(self):
        self.assertEqual(getNew_digi_cfg()['digi_ssids'], [])
        self.assertEqual(model.form_from_cfg({})['digi_ssids'], '')

    def test_parse(self):
        for text, want in (('', []), ('7', [7]), ('7, 1 15', [1, 7, 15]), ('3;3,3', [3]), (' 1 , 2 ', [1, 2])):
            self.assertEqual(model.parse_ssids(text), want, text)
        for text in ('0', '16', 'x', '1, -2', '1.5'):
            self.assertIsNone(model.parse_ssids(text), text)

    def test_saved_sorted(self):
        cfg, errors = model.collect(dict(model.form_from_cfg({}), digi_ssids='15, 7'), {})
        self.assertEqual((errors, cfg['digi_ssids']), ([], [7, 15]))
        self.assertTrue(model.is_changed(cfg, {}))

    def test_shown_and_unchanged(self):
        old = dict(getNew_digi_cfg(), digi_ssids=[1, 7])
        form = model.form_from_cfg(old)
        self.assertEqual(form['digi_ssids'], '1, 7')
        cfg, errors = model.collect(form, old)
        self.assertEqual((errors, cfg['digi_ssids']), ([], [1, 7]))
        self.assertFalse(model.is_changed(cfg, old))

    def test_odd_stored_value_stays_when_untouched(self):
        old = dict(getNew_digi_cfg(), digi_ssids=[20])
        cfg, errors = model.collect(model.form_from_cfg(old), old)
        self.assertEqual((errors, cfg['digi_ssids']), ([], [20]))

    def test_error(self):
        cfg, errors = model.collect(dict(model.form_from_cfg({}), digi_ssids='7, 16'), {})
        self.assertEqual(errors, [('digi_ssids', 'cfg_err_digi_ssids', (1, 15))])
        self.assertEqual(cfg['digi_ssids'], [])

    def test_cleared(self):
        old = dict(getNew_digi_cfg(), digi_ssids=[3])
        cfg, errors = model.collect(dict(model.form_from_cfg(old), digi_ssids=' '), old)
        self.assertEqual((errors, cfg['digi_ssids']), ([], []))

    def test_texts_in_every_language(self):
        from cfg.string_tab import STR_TABLE
        for key in ('cfg_digi_ssids', 'cfg_digi_ssids_tip', 'cfg_err_digi_ssids'):
            self.assertEqual(len(STR_TABLE[key]), 11, key)
            self.assertTrue(all(str(t).strip() for t in STR_TABLE[key]), key)
        for text in STR_TABLE['cfg_err_digi_ssids']:
            self.assertEqual(text.format(1, 15).count('15'), 1, text)


@unittest.skipUnless(os.environ.get('DISPLAY'), 'no display')
class TestDigiSsidsField(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError:
            self.skipTest('Tk not available')
        self.root.withdraw()
        self.addCleanup(self.root.destroy)

    def test_field_on_more_tab_and_greyed_with_digi_off(self):
        from gui.settings.guiDigiSettings import DIGI_cfg_Tab
        tab = DIGI_cfg_Tab(self.root, dict(getNew_digi_cfg(), digi_ssids=[7]))
        tab.pack()
        self.root.update()
        self.assertEqual(tab._vars['digi_ssids'].get(), '7')
        entry = [w for w in _walk(tab) if w.winfo_class() == 'TEntry'
                 and str(w.cget('textvariable')) == str(tab._vars['digi_ssids'])]
        self.assertEqual(len(entry), 1)
        self.assertIn(str(entry[0].master.master), str(tab._pages.tabs()[1]))
        tab._vars['digi_enabled'].set(False)
        tab._set_states()
        self.assertTrue(entry[0].instate(['disabled']))
        tab._vars['digi_enabled'].set(True)
        tab._set_states()
        self.assertFalse(entry[0].instate(['disabled']))
        tab._vars['digi_ssids'].set('1 15')
        cfg, errors = tab.get_cfg_fm_vars(dict(getNew_digi_cfg(), digi_ssids=[7]))
        self.assertEqual((errors, cfg['digi_ssids']), ([], [1, 15]))


def _walk(widget):
    for child in widget.winfo_children():
        yield child
        yield from _walk(child)


if __name__ == '__main__':
    unittest.main()
