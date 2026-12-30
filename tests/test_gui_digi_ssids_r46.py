import cli  # noqa: F401  (import order: avoids circular imports)
from tests.display_ok import display_ok
"""R46 S1 (KOORDINATION>GUI-2-35, DEV-AX25 fa894f022): the digi_cfg list digi_ssids (SSIDs 1-15 the digi also works
for when the station call has no SSID; empty = every SSID with a port of that number) has a field on the second
tab ('more') of the digipeater settings: text "1, 7", saved as a sorted list; an unchanged text is not written back.
R46 S2/S3/S5 (DEV-AX25 140d76ea8): the switch "only on ports of the station" (station_ports_only, both digi kinds)
in the mode group; UI shortening labelled without "too" (the link switch short_via_calls is gone, S4); the port key
parm_digi_max_links in the expert digi group of the protocol tab (0 = no limit).
The page fit (all languages, themes, +10 %) is in test_gui_settings_pages_fit (filled_config has digi stations)
and test_gui_port_settings_scroll (expert part of every type).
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


class TestDigiR46More(unittest.TestCase):
    def test_station_ports_only_saved(self):
        self.assertIs(model.form_from_cfg({})['station_ports_only'], False)
        cfg, errors = model.collect(dict(model.form_from_cfg({}), station_ports_only=True), {})
        self.assertEqual((errors, cfg['station_ports_only']), ([], True))
        self.assertTrue(model.is_changed(cfg, {}))

    def test_short_via_calls_gone(self):
        from cfg.string_tab import STR_TABLE
        self.assertNotIn('short_via_calls', model.BOOL_KEYS)
        self.assertNotIn('also', STR_TABLE['cfg_digi_ui_short_via'][1].lower())
        self.assertNotIn('too', STR_TABLE['cfg_digi_ui_short_via'][1].lower())

    def test_max_links_in_the_protocol_expert_part(self):
        from cfg.default_config import getNew_port_cfg
        from gui.settings.port_settings import protocol_model as pm
        self.assertIn(('digi_max_links', 'parm_digi_max_links'), pm.EXPERT_DIGI)
        self.assertEqual(pm.range_of('digi_max_links'), (0, 100))
        cfg = getNew_port_cfg()
        form = pm.form_of(cfg)
        self.assertEqual(str(form['digi_max_links']), '0')

    def test_max_links_saved_and_checked(self):
        from cfg.default_config import getNew_port_cfg
        from gui.settings.port_settings import model as port_model
        cfg = getNew_port_cfg()
        cfg.update(parm_PortNr=1, parm_PortName='Port', parm_PortTyp='KISSTCP', parm_PortParm=('192.0.2.1', 10093))
        for text, want, err in (('5', 5, None), ('101', 0, 'tn_err_range'), ('x', 0, None)):
            form = port_model.form_from_cfg(cfg)
            form['protocol']['digi_max_links'] = text
            new, errors = port_model.collect(cfg, form)
            mine = [e for e in errors if e[0] == 'digi_max_links']
            if err is None and text.isdigit():
                self.assertEqual((mine, new['parm_digi_max_links']), ([], want), text)
            else:
                self.assertTrue(mine, text)
                self.assertEqual(new.get('parm_digi_max_links', 0), 0, text)

    def test_texts(self):
        from cfg.string_tab import STR_TABLE
        for key in ('cfg_digi_station_ports', 'cfg_digi_station_ports_tip', 'cfg_digi_ui_short_via',
                    'cfg_digi_via_hint', 't2e_digi_max_links', 't2e_digi_max_links_tip'):
            self.assertEqual(len(STR_TABLE[key]), 11, key)
            self.assertTrue(all(str(t).strip() for t in STR_TABLE[key]), key)


@unittest.skipUnless(display_ok(), 'no display')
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
        self.assertIn('station_ports_only', tab._vars)
        tab._vars['digi_ssids'].set('1 15')
        cfg, errors = tab.get_cfg_fm_vars(dict(getNew_digi_cfg(), digi_ssids=[7]))
        self.assertEqual((errors, cfg['digi_ssids']), ([], [1, 15]))


def _walk(widget):
    for child in widget.winfo_children():
        yield child
        yield from _walk(child)


if __name__ == '__main__':
    unittest.main()
