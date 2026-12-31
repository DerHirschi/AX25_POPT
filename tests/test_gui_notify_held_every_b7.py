import cli  # noqa: F401  (import order: avoids circular imports)
"""
B7 (KOORDINATION): Settings > Notifications, events page - the gap between two held-mail notices
('held_every_min', 5-1440 min) in the row under the category 'bbs_held'. The row takes a free cell (no other
widget in it, no extra height), the form carries the value, Save writes it. Fit in 11 languages x themes x +10 %:
test_gui_notify_settings_fit_langs_b7. Harness of test_gui_notify_settings_fit.
"""
import unittest
from tkinter import ttk

from test_gui_notify_settings_fit import TestNotifyFits
from tests.display_ok import display_ok


@unittest.skipUnless(display_ok(), 'no display (use xvfb-run)')
class HeldEvery(TestNotifyFits):
    test_every_inner_tab_fits = None
    test_fits_with_ten_percent_wider_fonts = None
    test_inner_tabs = None
    test_hints_are_info_icons = None

    def _events_table(self):
        page = self.tab._inner_pages['notify.events']
        frames = [w for w in page.winfo_children() if isinstance(w, ttk.Frame)] or [page]
        return frames[0]

    def test_row_under_bbs_held_in_a_free_cell(self):
        from gui.settings import notify_model as nm
        table = self._events_table()
        held = [w for w in table.grid_slaves() if isinstance(w, ttk.Label)
                and w.cget('text') == nm.category_label('bbs_held', self.tab._lang)]
        self.assertEqual(len(held), 1)
        info = held[0].grid_info()
        row, col = int(info['row']) + 1, int(info['column'])
        cell = table.grid_slaves(row=row, column=col)
        self.assertEqual(len(cell), 1)                         # the new row only
        entries = [w for w in cell[0].winfo_children() if isinstance(w, ttk.Entry)]
        self.assertEqual(len(entries), 1)
        self.assertEqual(str(entries[0].cget('textvariable')), str(self.tab._vars['held_every_min']))
        rows = [int(w.grid_info()['row']) for w in table.grid_slaves() if w is not cell[0]]
        self.assertLessEqual(row, max(rows))                   # no row below the table's last one: same height

    def test_value_form_and_save(self):
        self.assertEqual(self.tab._vars['held_every_min'].get(), '60')
        self.tab._vars['held_every_min'].set('15')
        self.assertEqual(self.tab._form_now()['held_every_min'], '15')
        self.assertTrue(self.tab.has_changes())
        self.tab.save_config()
        self.assertEqual(self.cfg.get_notify_cfg()['held_every_min'], 15)
        self.assertEqual(self.tab._vars['held_every_min'].get(), '15')

    def test_out_of_range_refused(self):
        self.tab._vars['held_every_min'].set('2000')
        self.tab.save_config()
        self.assertTrue(self.tab.errors)
        self.assertEqual(self.cfg.get_notify_cfg()['held_every_min'], 60)


del TestNotifyFits

if __name__ == '__main__':
    unittest.main()
