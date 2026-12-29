"""
PRIO 163: the editing of the dialog "Bulletin themes" (gui/bbs_gui/bbs_settings/themes_model.py, Tk-free) against
the rules of the sketch (DEV-BBS/planung/SKIZZE_P163_THEMEN.md 4) and the checks of bbs_themes.norm.
"""
import unittest

from bbs import bbs_themes as bt
from gui.bbs_gui.bbs_settings import themes_model as tm


def _value():
    return {'themes': [{'id': 'SAT', 'label': '', 'match': ['AMSAT', 'SAT*']},
                       {'id': 'DX', 'label': 'DX und mehr', 'match': ['DX*']},
                       {'id': 'DIVERS', 'label': '', 'match': []}], 'default': 'DIVERS'}


class TestEdit(unittest.TestCase):
    def test_load_value_roundtrip_and_changed(self):
        edit = tm.ThemesEdit(_value())
        self.assertEqual(edit.value(), _value())
        self.assertFalse(edit.changed())
        self.assertEqual(edit.errors(), [])
        self.assertEqual(edit.saved_ids, {'SAT', 'DX', 'DIVERS'})

    def test_empty_is_no_themes(self):
        for value in (None, {}, {'themes': []}):
            edit = tm.ThemesEdit(value)
            self.assertEqual(edit.value(), {})
            self.assertEqual(edit.errors(), [])

    def test_default_missing_takes_the_last(self):
        edit = tm.ThemesEdit({'themes': [{'id': 'A', 'match': []}, {'id': 'B', 'match': []}], 'default': 'X'})
        self.assertEqual(edit.default, 'B')

    def test_add_goes_before_the_default_at_the_end(self):
        edit = tm.ThemesEdit(_value())
        self.assertEqual(edit.add('wx', 'Wetter'), '')
        self.assertEqual(edit.ids(), ['SAT', 'DX', 'WX', 'DIVERS'])
        self.assertTrue(edit.changed())
        self.assertEqual(edit.add('WX'), 'bbs_err_themes_id_twice')
        self.assertEqual(edit.add('a b'), 'bbs_err_themes_id')
        self.assertEqual(edit.add('LONG', 'x' * (bt.LABEL_MAX + 1)), 'bbs_err_themes_label')

    def test_add_first_theme_is_the_default(self):
        edit = tm.ThemesEdit()
        self.assertEqual(edit.add('ALLES'), '')
        self.assertEqual(edit.value(), {'themes': [{'id': 'ALLES', 'label': '', 'match': []}], 'default': 'ALLES'})

    def test_many_themes_refused(self):
        edit = tm.ThemesEdit({'themes': [{'id': f'T{n}', 'match': []} for n in range(bt.THEMES_MAX)],
                              'default': 'T0'})
        self.assertEqual(edit.add('ONEMORE'), 'bbs_err_themes_many')

    def test_delete_default_refused_others_go(self):
        edit = tm.ThemesEdit(_value())
        self.assertEqual(edit.delete(2), 'bbs_th_err_del_default')
        self.assertEqual(edit.delete(0), '')
        self.assertEqual(edit.ids(), ['DX', 'DIVERS'])
        self.assertEqual(edit.delete(9), 'bbs_th_err_none')

    def test_move_and_ends(self):
        edit = tm.ThemesEdit(_value())
        self.assertEqual(edit.move(0, -1), 0)
        self.assertEqual(edit.move(0, 1), 1)
        self.assertEqual(edit.ids(), ['DX', 'SAT', 'DIVERS'])
        self.assertEqual(edit.move(2, 1), 2)

    def test_set_id_follows_default_and_saved_flag(self):
        edit = tm.ThemesEdit(_value())
        self.assertTrue(edit.id_saved(2))
        self.assertEqual(edit.set_id(2, 'rest'), '')
        self.assertEqual(edit.default, 'REST')
        self.assertFalse(edit.id_saved(2))
        self.assertEqual(edit.set_id(0, 'DX'), 'bbs_err_themes_id_twice')
        edit.mark_saved()
        self.assertTrue(edit.id_saved(2))
        self.assertFalse(edit.changed())

    def test_entries(self):
        edit = tm.ThemesEdit(_value())
        self.assertEqual(edit.add_entry(0, ' keps '), '')
        self.assertEqual(edit.add_entry(0, 'KEPS'), '')                      # twice: once
        self.assertEqual(edit.add_entry(0, '@local'), '')
        self.assertEqual(edit.add_entry(0, 'TOOLONGRUB'), 'bbs_err_themes_match')
        self.assertEqual(edit.add_entry(0, '*SAT'), 'bbs_err_themes_match')
        self.assertEqual(edit.themes[0]['match'], ['AMSAT', 'SAT*', 'KEPS', '@LOCAL'])
        self.assertEqual(edit.remove_entries(0, ['keps', 'NONE']), 1)
        self.assertEqual(edit.errors(), [])

    def test_assign_moves_the_rubric_by_name_only(self):
        edit = tm.ThemesEdit(_value())
        self.assertEqual(edit.assign(1, ['amsat', 'QRP']), '')
        self.assertEqual(edit.themes[0]['match'], ['SAT*'])                  # by name out, the pattern stays
        self.assertEqual(edit.themes[1]['match'], ['DX*', 'AMSAT', 'QRP'])
        self.assertEqual(edit.assign(1, ['SAT*']), 'bbs_err_themes_match')    # a pattern is no rubric

    def test_match_max(self):
        edit = tm.ThemesEdit({'themes': [{'id': 'A', 'match': [f'R{n}' for n in range(bt.MATCH_MAX)]}],
                              'default': 'A'})
        self.assertEqual(edit.add_entry(0, 'ONEMORE'), 'bbs_err_themes_match_many')
        self.assertEqual(edit.assign(0, ['ONEMORE']), 'bbs_err_themes_match_many')

    def test_match_entry_of_agrees_with_norm(self):
        for word in ('AMSAT', 'SAT*', '@LOCAL', 'A1', 'x', '*SAT', 'TOOLONGRUB', '', 'ÄÖ', 'TOOLONGP*', 7):
            ok = bool(tm.match_entry_of(word))
            cfg, errors = bt.norm({'themes': [{'id': 'A', 'match': [word]}], 'default': 'A'})
            self.assertEqual(ok, not errors, word)

    def test_new_id(self):
        edit = tm.ThemesEdit(_value())
        self.assertEqual(tm.new_id(edit), 'NEU')
        edit.add('NEU')
        self.assertEqual(tm.new_id(edit), 'NEU2')

    def test_factory_is_valid(self):
        edit = tm.ThemesEdit(tm.factory())
        self.assertEqual(edit.errors(), [])
        self.assertEqual(edit.default, bt.DEFAULT_ID)

    def test_label_from_text_table(self):
        edit = tm.ThemesEdit(_value())
        self.assertEqual(edit.label(0, lambda key: {'bbs_theme_sat': 'Satellit'}.get(key, key)), 'Satellit')
        self.assertEqual(edit.label(1, None), 'DX und mehr')
        self.assertEqual(edit.label(9), '')


class TestRows(unittest.TestCase):
    def setUp(self):
        self.edit = tm.ThemesEdit(_value())
        counts = {'AMSAT': 4, 'SATNEWS': 2, 'DXNEWS': 3, 'QRP': 5, 'ALL': 1}
        self.pv = bt.preview(self.edit.value(), counts, group_of=lambda tid: f'popt.bulletin.{tid.lower()}')

    def test_theme_rows_with_counts(self):
        rows = tm.theme_rows(self.pv, self.edit, None)
        self.assertEqual(rows[0], (1, 'SAT', 'SAT', 6, False))
        self.assertEqual(rows[2][1], 'DIVERS')
        self.assertTrue(rows[2][4])
        self.assertEqual(rows[2][3], 6)                     # QRP + ALL fall to the default theme

    def test_theme_rows_without_preview(self):
        self.assertEqual([r[3] for r in tm.theme_rows({}, self.edit)], ['', '', ''])

    def test_entry_rows_hits_and_lost(self):
        rows = tm.entry_rows(self.pv, self.edit, 0)
        self.assertEqual(rows[0][:2], ('AMSAT', 4))
        self.assertEqual(rows[1][0], 'SAT*')
        self.assertIn('SATNEWS', rows[1][2])
        self.edit.add_entry(1, 'AMSAT')                     # an earlier theme has it: lost_to
        pv = bt.preview(self.edit.value(), {'AMSAT': 4})
        rows = tm.entry_rows(pv, self.edit, 1)
        self.assertEqual(rows[-1][0], 'AMSAT')
        self.assertEqual(rows[-1][3], ['SAT'])
        self.assertEqual(tm.entry_rows(pv, self.edit, 7), [])

    def test_free_rows_and_filter(self):
        self.assertEqual(tm.free_rows(self.pv), [('ALL', 1), ('QRP', 5)])
        self.assertEqual(tm.free_rows(self.pv, 'q'), [('QRP', 5)])
        self.assertEqual(tm.free_rows({'ok': False, 'errors': []}), [])

    def test_tree_rows(self):
        rows = tm.tree_rows(self.pv, self.edit, None)
        self.assertEqual(len(rows), 3)
        self.assertTrue(rows[2][0].startswith('3 DIVERS'))
        self.assertIn('(D)', rows[2][0])
        self.assertEqual(rows[0][1], 'popt.bulletin.sat')
        self.assertIn('AMSAT  4', rows[0][2])

    def test_offline_preview(self):
        pv = tm.offline_preview(self.edit.value())
        self.assertTrue(pv['ok'])
        self.assertEqual(pv['free'], [])
        self.assertEqual(len(pv['themes']), 3)


if __name__ == '__main__':
    unittest.main()
