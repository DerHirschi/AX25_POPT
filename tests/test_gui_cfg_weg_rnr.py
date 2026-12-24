"""Gap audit r53 (KOORDINATION>GUI-2-66 point 4): port_cfgs.*.parm_rnr_courtesy and its 6 fine values in the port
settings, protocol tab, main page, group "RNR courtesy" (protocol_model.EXPERT_RNR; the expert page was full).
Types and limits from the schema group ax25.courtesy; round trip form <-> cfg <-> driver
(ax25/ax25_l3/rnr_courtesy.courtesy_cfg), unchanged port byte-identical, limits refused per field, texts in 11
languages. Fit: test_gui_settings_pages_fit, test_gui_fit_r42_langs, test_gui_port_expert_fit_themes."""
import cli  # noqa: F401  (import order: avoids circular imports)
import pickle
import unittest

from ax25.ax25_l3.rnr_courtesy import courtesy_cfg
from fnc.str_fnc import get_strTab
from gui.settings.port_settings import model, protocol_model as pm
from test_port_settings_protocol_r35 import port_cfg, saved


class TestRnrFields(unittest.TestCase):
    def test_all_seven_from_the_schema_group(self):
        keys = {key for _f, key in pm.EXPERT_RNR}
        self.assertEqual(len(keys), 7)
        for field, key in pm.EXPERT_RNR:
            entry = pm.entry_of(key)
            self.assertEqual(entry['group'], 'ax25.courtesy', key)
            self.assertIn((field, key), pm.FIELDS)
            self.assertNotIn((field, key), pm.EXPERT)                      # main page, not the expert part

    def test_round_trip_to_the_driver(self):
        cfg = saved(port_cfg())
        before = pickle.dumps(cfg, 2)
        new, errors = model.collect(cfg, model.form_from_cfg(cfg))
        self.assertEqual(errors, [])
        self.assertEqual(pickle.dumps(new, 2), before)                      # unchanged: byte-identical
        form = model.form_from_cfg(cfg)
        form['protocol'].update(rnr=True, rnr_hold_s='20', rnr_max_s='0', rnr_rr_min_s='60', rnr_active_s='300',
                                rnr_ui=True, rnr_own=True)
        new, errors = model.collect(cfg, form)
        self.assertEqual(errors, [])
        self.assertEqual(courtesy_cfg(new), {'rnr_courtesy': True, 'rnr_courtesy_hold_s': 20,
                                             'rnr_courtesy_max_s': 0, 'rnr_courtesy_rr_min_s': 60,
                                             'rnr_courtesy_active_s': 300, 'rnr_courtesy_ui': True,
                                             'rnr_courtesy_own': True})
        back = model.form_from_cfg(new)['protocol']
        self.assertEqual((back['rnr'], back['rnr_hold_s'], back['rnr_max_s']), (True, '20', '0'))
        self.assertFalse(pm.expert_changed(new))                            # on the main page: expert stays shut

    def test_limits(self):
        cfg = port_cfg()
        for field in ('rnr_hold_s', 'rnr_max_s', 'rnr_rr_min_s', 'rnr_active_s'):
            low, high = pm.range_of(field)
            for bad in (str(low - 1), str(high + 1), 'x'):
                with self.subTest(field=field, bad=bad):
                    form = model.form_from_cfg(cfg)
                    form['protocol'][field] = bad
                    new, errors = model.collect(cfg, form)
                    self.assertEqual([f for f, _e, _a in errors], [field])
                    self.assertEqual(new[pm.KEY_OF[field]], cfg[pm.KEY_OF[field]])

    def test_texts(self):
        keys = ['t2e_grp_rnr'] + [f't2e_{f}' for f, _k in pm.EXPERT_RNR] + [f't2e_{f}_tip' for f, _k in pm.EXPERT_RNR]
        for key in keys:
            texts = [get_strTab(key, lang) for lang in range(11)]
            self.assertTrue(all(t and t != key for t in texts), key)
            self.assertGreater(len(set(texts)), 5, key)


if __name__ == '__main__':
    unittest.main()
