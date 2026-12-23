"""
Number fields of the network inventory (gui/settings/net_inventory_model.py, gap audit R43 KOORDINATION>DB-29):
every limit key has a field, ranges and errors, unknown and switch keys are kept. Tk-free.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import unittest

from cfg.net_inventory_cfg import LIMITS, SWITCHES, getNew_net_inventory_cfg
from gui.settings import net_inventory_model as nm


class TestModel(unittest.TestCase):

    def setUp(self):
        self.cfg = dict(getNew_net_inventory_cfg(), enabled=True, src_aprs_is=True)
        self.form = nm.form_from_cfg(self.cfg)

    def test_every_limit_key_has_a_field(self):
        self.assertEqual(sorted(nm.KEYS), sorted(LIMITS))
        self.assertEqual(len(nm.KEYS), len(set(nm.KEYS)))
        for key in nm.KEYS:
            self.assertTrue(nm.label(key, 0) and nm.label(key, 1), key)
            self.assertTrue(nm.help_text(key, 0) and nm.help_text(key, 1), key)
        for lang in (0, 1):
            self.assertNotIn(nm.keep_hint(lang), nm.help_text('keep_event_d', lang))   # once on the tab
            self.assertTrue(nm.help_text('keep_event_d', lang).strip())
            self.assertIn('0', nm.keep_hint(lang))
        self.assertEqual(nm.unit('pull_s'), 's')
        self.assertEqual(nm.unit('buffer_max'), '')

    def test_unchanged(self):
        self.assertEqual(nm.collect(self.form, self.cfg), (self.cfg, []))
        self.assertFalse(nm.has_changes(self.form, self.cfg))

    def test_edges(self):
        for key in nm.KEYS:
            low, high = LIMITS[key]
            for value, ok in ((low, True), (high, True), (low - 1, False), (high + 1, False)):
                form = dict(self.form, **{key: f' {value} '})
                new, errors = nm.collect(form, self.cfg)
                if ok:
                    self.assertEqual(errors, [], (key, value))
                    self.assertEqual(new[key], value)
                else:
                    self.assertEqual([e[:2] for e in errors], [(key, 'ni_err_range')], (key, value))
                    self.assertEqual(new, self.cfg)         # nothing to save

    def test_text_and_several_errors(self):
        form = dict(self.form, pull_s='x', keep_event_d='', tx_pause_ms='1.5')
        new, errors = nm.collect(form, self.cfg, lang=0)
        self.assertEqual(sorted(e[0] for e in errors), ['keep_event_d', 'pull_s', 'tx_pause_ms'])
        self.assertEqual(errors[0][2][0], nm.label(errors[0][0], 0))
        self.assertEqual(new, self.cfg)

    def test_switches_stay(self):
        form = dict(self.form, keep_station_d='30')
        new, errors = nm.collect(form, self.cfg)
        self.assertEqual(errors, [])
        self.assertEqual({k: new[k] for k in SWITCHES}, {k: self.cfg[k] for k in SWITCHES})
        self.assertEqual(new['keep_station_d'], 30)
        self.assertTrue(nm.has_changes(form, self.cfg))

    def test_old_config(self):
        form = nm.form_from_cfg({})
        new, errors = nm.collect(form, {})
        self.assertEqual((new, errors), (getNew_net_inventory_cfg(), []))


if __name__ == '__main__':
    unittest.main()
