"""
A7 housekeeping, settings part (doc/protokolle/bbs_housekeeping.md 3 and 7): the Tk-free model hk_model and the
way of its errors to the right tab and label - the same check as bbs.cfg_apply (bbs_cfg_check.check_all).
Invented values only.
"""
import cli  # noqa: F401  (import order)

import unittest

from bbs import bbs_cfg_check as chk
from bbs import bbs_housekeeping as hk
from gui.bbs_gui.bbs_settings import bbs_settings_save as bss
from gui.bbs_gui.bbs_settings import hk_model as hm


class TestModel(unittest.TestCase):
    def test_defaults_round_trip(self):
        form = hm.form_from_cfg({})
        self.assertEqual(form['hk_pn_read_days'], '90')
        self.assertIs(form['hk_dry_run'], True)
        new, errors = hm.collect({'user': 'MD1BBS'}, form)
        self.assertEqual(errors, [])
        self.assertEqual(new['user'], 'MD1BBS')
        self.assertEqual(hk.merged(new['bbs_hk_cfg']), dict(hk.HK_DEFAULTS))
        self.assertEqual(chk.check_all(new, {})[0], [])

    def test_kept_keys_and_rules(self):
        cfg = {'bbs_hk_cfg': {'hk_portion': 100}}
        form = hm.form_from_cfg(cfg)
        form['hk_rules'] = 'from MD9* 7\n\nsubject daily report 3\n'
        form['hk_dry_run'] = False
        new, errors = hm.collect(cfg, form)
        self.assertEqual(errors, [])
        area = new['bbs_hk_cfg']
        self.assertEqual(area['hk_portion'], 100)               # shown since N1: the stored value
        self.assertEqual(area['hk_rules'], [{'match': 'from', 'value': 'MD9*', 'days': 7},
                                            {'match': 'subject', 'value': 'daily report', 'days': 3}])
        self.assertIs(area['hk_dry_run'], False)
        self.assertEqual(hm.form_from_cfg(new)['hk_rules'], 'from MD9* 7\nsubject daily report 3')
        self.assertEqual(cfg, {'bbs_hk_cfg': {'hk_portion': 100}})          # a copy

    def test_errors_reported_never_cut(self):
        form = hm.form_from_cfg({})
        form.update(hk_pn_read_days='99999', hk_archive_keep='x', hk_rules='to MD2* seven\nfrom\nre ab 3')
        new, errors = hm.collect({}, form)
        fields = [e[0] for e in errors]
        self.assertIn('bbs_hk_cfg.hk_pn_read_days', fields)
        self.assertIn('bbs_hk_cfg.hk_archive_keep', fields)
        self.assertIn('bbs_hk_cfg.hk_rules', fields)               # the line without days
        self.assertIn('bbs_hk_cfg.hk_rules.days', fields)
        self.assertIn('bbs_hk_cfg.hk_rules.match', fields)
        self.assertEqual(new['bbs_hk_cfg']['hk_pn_read_days'], 99999)
        for field in fields:
            self.assertEqual(bss.tab_of(field), 'hk_settings')
        read = next(e for e in errors if e[0] == 'bbs_hk_cfg.hk_pn_read_days')
        self.assertTrue(bss.error_line(read, 0).startswith('PN gelesen: '))
        self.assertTrue(bss.field_label('bbs_hk_cfg.hk_rules.value', 1).startswith('Special lifetimes'))

    def test_same_check_as_the_save_path(self):
        form = hm.form_from_cfg({})
        form['hk_trash_days'] = '-1'
        new, errors = hm.collect({}, form)
        saved = [e for e in chk.check_all(new, {})[0] if e[0].startswith('bbs_hk_cfg')]
        self.assertEqual([e[0] for e in saved], [e[0] for e in errors])

    def test_part_counts_a_wrong_value_as_a_change(self):
        self.assertNotEqual(hm.part({'bbs_hk_cfg': {'hk_bl_days': 'x'}}), hm.part({}))
        self.assertEqual(hm.part({'bbs_hk_cfg': {'hk_bl_days': 60}}), hm.part({}))


class TestLimitsN1(unittest.TestCase):
    """ Luecken-Audit R82 N1: the return limits and the portions have fields (were only in the spec table) """
    KEYS = ('hk_return_lines', 'hk_return_per_day', 'hk_portion', 'hk_max_portions')

    def test_shown_with_defaults(self):
        form = hm.form_from_cfg({})
        self.assertEqual([form[k] for k in self.KEYS], ['10', '20', '200', '50'])
        self.assertEqual(set(self.KEYS), set(hm.RETURN_FIELDS + hm.PORTION_FIELDS))
        self.assertTrue(set(self.KEYS) <= set(hm.FIELDS))

    def test_saved_and_out_of_range_reported(self):
        form = hm.form_from_cfg({})
        form.update(hk_return_lines='0', hk_return_per_day='5', hk_portion='50', hk_max_portions='9')
        new, errors = hm.collect({}, form)
        self.assertEqual(errors, [])
        self.assertEqual([new['bbs_hk_cfg'][k] for k in self.KEYS], [0, 5, 50, 9])
        form.update(hk_return_lines='51', hk_portion='9', hk_max_portions='0', hk_return_per_day='201')
        new, errors = hm.collect({}, form)
        self.assertEqual(sorted(e[0] for e in errors), sorted(f'bbs_hk_cfg.{k}' for k in self.KEYS))
        self.assertEqual(new['bbs_hk_cfg']['hk_portion'], 9)              # never cut to its range
        for err in errors:
            self.assertEqual(bss.tab_of(err[0]), 'hk_settings')

    def test_texts_in_every_language(self):
        from cfg.string_tab import STR_TABLE
        for key in self.KEYS:
            for kind in ('bbs_lbl_', 'bbs_tip_'):
                row = STR_TABLE[kind + key]
                self.assertEqual(len(row), 11, kind + key)
                self.assertTrue(all(str(t).strip() for t in row), kind + key)
        self.assertTrue(bss.field_label('bbs_hk_cfg.hk_portion', 0).startswith('Mails je Portion'))


if __name__ == '__main__':
    unittest.main()
