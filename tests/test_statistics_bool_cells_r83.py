"""R83 (user, statistics window > MCast server > overview, table "Channels"): the columns "Private" and "Own station /
RX echo" showed the raw values False / True, and a blue total row (members / active) under the table repeated the
sums of the boxes above. Now:

  * a true/false cell of any statistics table (gui/plots/statistic/panels.TablePanel) and of the route audit's other
    tables shows yes/no translated (stat_win_yes / stat_win_no, 11 languages);
  * the MCast channel table has no total row (tests/test_mcast_snapshot.test_tables: the sums equal the boxes).
Counter-check: before, the cells were 'True' / 'False'. Needs a display."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import tkinter as tk
import unittest

from core.statistics.types import Table
from fnc.str_fnc import get_strTab


class TestYesNoTexts(unittest.TestCase):
    def test_every_language(self):
        for key in ('stat_win_yes', 'stat_win_no'):
            texts = [get_strTab(key, lang) for lang in range(11)]
            self.assertTrue(all(t and t not in ('True', 'False') for t in texts), key)
        self.assertEqual(get_strTab('stat_win_yes', 0), 'Ja')
        self.assertEqual(get_strTab('stat_win_no', 1), 'No')


class TestTableCells(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.root.withdraw()

    def tearDown(self):
        if hasattr(self, 'root'):
            self.root.destroy()

    def test_bool_cells_say_yes_no(self):
        from gui.plots.statistic.panels import TablePanel
        tdef = {'id': 'channels', 'columns': [{'id': 'ch', 'title_key': 'ch', 'unit': 'count'},
                                              {'id': 'private', 'title_key': 'p', 'unit': 'text'},
                                              {'id': 'rx_feed', 'title_key': 'r', 'unit': 'text'}]}
        tr = lambda k: get_strTab(k, 1)        # noqa: E731
        panel = TablePanel(self.root, tdef, tr)
        panel.pack()
        panel.set_data(Table('channels', [[0, False, True], [1, True, False], [2, 0, 1]]))
        tree = panel.tree.tree
        cells = [tuple(tree.item(i, 'values')) for i in tree.get_children('')]
        self.assertEqual(cells, [('0', 'No', 'Yes'), ('1', 'Yes', 'No'), ('2', '0', '1')])      # ints stay numbers


if __name__ == '__main__':
    unittest.main()
