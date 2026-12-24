"""Statistics window, selection of links/ports/partners (R48, user find in live use with about 20 links): the
check boxes stood in one row, ran out of the window on the right and could not be used. Now a short bar
('Selection: 5 of 40 ▾  All  a, b, c …') and a picker with search, a list that scrolls, All / None / Top 5;
a click on a row of the entity table takes the entity into the charts or out. Tested with 40 invented links
at 1280x720 in all 11 languages."""
import time
import tkinter as tk
import unittest
from types import SimpleNamespace
from unittest import mock

import test_statistics_link_views as lv
from cfg.constant import LANG_IND
from core.statistics.hub import StatisticsHub
from core.statistics.types import PanelDef, ViewDef
from gui.plots.statistic.entity_picker import CHECK_ON, EntityPicker, summary
from stats_facade_fake import stats_facade

MANY = [f'MD{n % 10}{chr(65 + n // 10)}{chr(65 + n % 26)}X' for n in range(40)]     # invented calls
LANG = 'gui.guiToplevelBase.POPT_CFG.get_guiCFG_language'


class ManyLinks(lv.FakeLinkProvider):
    def views(self):
        return super().views() + [ViewDef('table', 'stat_v_table', [
            PanelDef('timeseries', ['rtt_mean'], {'by_entity': True}), PanelDef('table', ['rtt_hist'])])]


class TestSummary(unittest.TestCase):
    def test_short_list_whole(self):
        self.assertEqual(summary(['a', 'b', 'c']), 'a, b, c')

    def test_long_list_cut_with_rest(self):
        text = summary([f'MD{i}AAA' for i in range(30)], limit=30)
        self.assertLessEqual(len(text), 40)
        self.assertTrue(text.endswith(')'))
        self.assertIn('(+', text)

    def test_first_label_too_long(self):
        self.assertEqual(summary(['x' * 100], limit=10), 'x' * 9 + '…')

    def test_empty(self):
        self.assertEqual(summary([]), '')


class _Base(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.root.withdraw()
        self.links = mock.patch.object(lv, 'LINKS', list(MANY))
        self.links.start()
        self.prov = ManyLinks()
        self.hub = StatisticsHub(None, factories=())
        self.hub.register(self.prov)
        core = SimpleNamespace(get_statistics=lambda: self.hub)
        self.root_win = SimpleNamespace(main_win=self.root, toplevel_manager=SimpleNamespace(),
                                        get_PH_mainGUI=lambda: core,
                                        get_ui_client=lambda: stats_facade(core))

    def tearDown(self):
        if hasattr(self, 'win'):
            self.win.destroy_win()
        if hasattr(self, 'hub'):
            self.hub.stop(timeout=2.0)
            self.links.stop()
            self.root.destroy()

    def make(self, geometry='1280x720+0+0'):
        from gui.plots.statistic.window import StatWindow
        self.win = StatWindow(self.root_win)
        self.win.geometry(geometry)
        return self.win

    def pump(self, until, timeout=5.0):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            self.root.update()
            if until():
                return True
            time.sleep(0.02)
        return False

    def open(self, view='rtt'):
        self.assertTrue(self.win.model.select('routing', view))
        self.assertTrue(self.pump(lambda: self.win._pending == 0 and self.win._entity_list))
        self.root.update()


class TestBar(_Base):
    def test_bar_fits_1280_with_40_links_in_every_language(self):
        for lang in range(len(LANG_IND)):
            with mock.patch(LANG, return_value=lang):
                self.make()
                try:
                    self.open()
                    bar = self.win._ent_bar
                    self.assertEqual(len(self.win._entity_list), 40)
                    width = sum(c.winfo_reqwidth() for c in bar.winfo_children() if c is not self.win._ent_summary)
                    self.assertLess(width, 600, f'lang {lang}: the bar without the summary stays short')
                    self.assertLessEqual(bar.winfo_width(), self.win.winfo_width())
                    self.assertLessEqual(self.win._ent_summary.winfo_rootx() - self.win.winfo_rootx(),
                                         self.win.winfo_width())
                    self.assertIn('5', self.win._ent_btn.cget('text'))
                    self.assertIn('40', self.win._ent_btn.cget('text'))
                finally:
                    self.win.destroy_win()
                    del self.win

    def test_five_preselected(self):
        self.make()
        self.open()
        self.assertEqual(self.win._selected_entities(), MANY[:5])
        self.assertIn(MANY[0], self.win._ent_summary.cget('text'))


class TestPicker(_Base):
    def picker(self):
        self.make()
        self.open()
        self.win._open_picker()
        self.root.update()
        return self.win._picker

    def ticked(self, picker):
        return [iid for iid in picker.tree.get_children('') if picker.tree.item(iid, 'text').startswith(CHECK_ON)]

    def test_lists_all_40_and_scrolls(self):
        picker = self.picker()
        self.assertEqual(len(picker.tree.get_children('')), 40)
        self.assertEqual(self.ticked(picker), MANY[:5])
        self.assertLess(picker.winfo_height(), 720, 'the picker fits the screen, its list scrolls')
        first, last = picker.tree.yview()
        self.assertLess(last - first, 1.0)

    def test_search(self):
        picker = self.picker()
        picker.search_var.set(MANY[17][:4].lower())
        shown = picker.tree.get_children('')
        self.assertIn(MANY[17], shown)
        self.assertTrue(all(MANY[17][:4] in eid for eid in shown))

    def test_toggle_applies_and_picker_stays_open(self):
        picker = self.picker()
        picker._toggle(MANY[30])
        self.assertEqual(self.win.model.entities(), sorted(MANY[:5] + [MANY[30]]))
        self.assertTrue(self.pump(lambda: self.win._pending == 0))
        self.root.update()
        self.assertTrue(picker.winfo_exists(), 'the refresh after a tick does not close the picker')
        self.assertIs(self.win._picker, picker)
        self.assertIn(MANY[30], self.ticked(picker))
        self.assertIn('6', self.win._ent_btn.cget('text'))

    def test_none_keeps_the_charts_and_asks_for_one(self):
        picker = self.picker()
        picker.select_none()
        self.assertEqual(self.win.model.entities(), sorted(MANY[:5]), 'nothing applied')
        self.assertTrue(picker.hint.cget('text'))
        self.assertEqual(self.ticked(picker), [])
        picker._toggle(MANY[9])
        self.assertEqual(self.win.model.entities(), [MANY[9]])
        self.assertFalse(picker.hint.cget('text'))

    def test_all_and_top(self):
        picker = self.picker()
        picker.select_all()
        self.assertIsNone(self.win.model.entities(), 'all ticked = no filter')
        self.assertTrue(self.pump(lambda: self.win._pending == 0))
        picker.select_top()
        self.assertEqual(self.win.model.entities(), sorted(MANY[:5]))

    def test_closes_with_another_view(self):
        picker = self.picker()
        self.open('dist')
        self.assertFalse(picker.winfo_exists())
        self.assertIsNone(self.win._picker)

    def test_standalone_on_change_needs_one(self):
        self.make()
        got = []
        picker = EntityPicker(self.win, [('a', 'A'), ('b', 'B')], {'a'}, lambda k: k, got.append)
        picker._toggle('a')
        self.assertEqual(got, [])
        picker._toggle('b')
        self.assertEqual(got, [['b']])
        picker.close()
        picker.close()                      # twice: no error


class TestTableClick(_Base):
    def test_row_click_toggles_the_link(self):
        self.make()
        self.open('table')
        table = self.win._widgets[1]
        self.assertIsNotNone(table._on_row)
        self.assertEqual(self.win._selected_entities(), MANY[:5])
        table._on_row(MANY[1])
        self.assertEqual(self.win.model.entities(), sorted(MANY[:5][:1] + MANY[2:5]))
        self.assertTrue(self.pump(lambda: self.win._pending == 0))
        table._on_row(MANY[20])
        self.assertIn(MANY[20], self.win.model.entities())

    def test_row_click_by_event(self):
        self.make()
        self.open('table')
        self.assertTrue(self.pump(lambda: self.win._pending == 0))
        table = self.win._widgets[1]
        tree = table.tree.tree
        self.root.update()
        first = tree.get_children('')[0]
        key = table._keys[first]
        x, y, _w, h = tree.bbox(first)
        tree.event_generate('<ButtonRelease-1>', x=x + 5, y=y + h // 2)
        self.root.update()
        self.assertNotIn(key, self.win.model.entities() or [])

    def test_table_lists_all_and_marks_the_chosen(self):
        self.make()
        self.open('table')
        self.assertTrue(self.pump(lambda: self.win._pending == 0))
        table = self.win._widgets[1]
        tree = table.tree.tree
        self.assertTrue(self.pump(lambda: len(tree.get_children('')) == 40), 'all links, not only the chosen')
        bold = sorted(str(table._keys[i]) for i in tree.get_children('') if 'chosen' in tree.item(i, 'tags'))
        self.assertEqual(bold, sorted(MANY[:5]))
        row = next(i for i in tree.get_children('') if table._keys[i] == MANY[25])
        table._on_row(MANY[25])                     # an unchosen link: into the charts
        self.assertIn(MANY[25], self.win.model.entities())
        self.assertTrue(self.pump(lambda: self.win._pending == 0))
        self.assertTrue(self.pump(lambda: 'chosen' in tree.item(row, 'tags')))

    def test_charts_still_filtered(self):
        self.make()
        self.open('table')
        self.assertTrue(self.pump(lambda: self.win._pending == 0))
        self.assertEqual(self.prov.queries[-1].entity_ids, sorted(MANY[:5]))

    def test_last_entity_is_not_removed(self):
        self.make()
        self.open('table')
        self.win._apply_entities([MANY[3]])
        self.win._widgets[1]._on_row(MANY[3])
        self.assertEqual(self.win.model.entities(), [MANY[3]])

    def test_table_without_entity_type_has_no_click(self):
        from gui.plots.statistic.panels import TablePanel
        self.make()
        panel = TablePanel(self.win, {'id': 't', 'columns': [{'id': 'a', 'title_key': 'a', 'unit': 'text'}]},
                           lambda k: k)
        self.assertIsNone(panel._on_row)


if __name__ == '__main__':
    unittest.main()
