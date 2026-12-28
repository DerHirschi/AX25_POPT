"""PRIO 130 (user 28.12., screenshot): in the message center the entry 'more ...' below the bulletins could not be
unfolded - folder_model showed MAX_RUBRICS rubrics and folded the rest into one node without children; a click showed
only the joint list. Now 'more ...' unfolds into the remaining rubrics (each its own list, counts new/total kept),
clicked itself it still shows all of them. The window moves a rubric between the bulletins and 'more ...' when
another rubric comes or goes, in name order. Window parts over the fake facade of test_gui_msgcenter_window.
Invented rubric names, calls MD<n>xxx only."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import gc
import unittest

from gui.msgcenter import data_model as dm
from gui.msgcenter import folder_model as fm
from test_gui_msgcenter_window import FakeFacade, _Base


def rubrics(n, first=0):
    return {f'R{i:02d}': (i % 2, 3) for i in range(first, first + n)}


class TestModel(unittest.TestCase):
    def test_more_unfolds_into_the_rest(self):
        tree = fm.build_tree(rubrics=rubrics(40))
        top = [t for t in tree if t.parent == 'pms_bl']
        self.assertEqual(len(top), fm.MAX_RUBRICS + 1)
        self.assertEqual(top[-1].id, fm.MORE_RUBRICS)
        under = [t for t in tree if t.parent == fm.MORE_RUBRICS]
        self.assertEqual([t.id for t in under], [f'rubric:R{i:02d}' for i in range(30, 40)])
        self.assertEqual([t.text for t in under][:2], ['R30', 'R31'])
        more = top[-1]
        self.assertEqual((more.new, more.total), (sum(t.new for t in under), sum(t.total for t in under)))
        self.assertEqual((under[1].new, under[1].total, under[1].count), (1, 3, 1))     # rubric: new is shown
        ids = [t.id for t in tree]
        self.assertLess(ids.index(fm.MORE_RUBRICS), ids.index('rubric:R30'))             # parents first

    def test_rest_rubric_has_its_own_list(self):
        self.assertEqual(dm.list_args('rubric:R35')['rubric'], 'R35')
        self.assertEqual(dm.list_args('rubric:R35')['folder'], 'pms_bl')
        self.assertNotIn('rubric', dm.list_args(fm.MORE_RUBRICS))                        # the joint list stays
        self.assertEqual(fm.folder_of('rubric:R35'), 'pms_bl')
        self.assertEqual(fm.actions_for('rubric:R35', 1), fm.actions_for('pms_bl', 1))

    def test_few_rubrics_no_more(self):
        tree = fm.build_tree(rubrics=rubrics(fm.MAX_RUBRICS))
        self.assertNotIn(fm.MORE_RUBRICS, [t.id for t in tree])


class ManyRubrics(FakeFacade):
    names = [f'R{i:02d}' for i in range(35)]

    def rubrics(self):
        return [{'rubric': n, 'count': 2, 'new': 1} for n in self.names]


class TestWindow(_Base):
    def setUp(self):
        gc.collect()        # Tk variables of the last window go in this thread, not in the reader's helper thread
        super().setUp()
        ManyRubrics.names = [f'R{i:02d}' for i in range(35)]
        self.read_cls = ManyRubrics

    def test_more_is_a_closed_branch_with_the_rest(self):
        win = self.open()
        tree = win._tree
        self.assertTrue(tree.exists(fm.MORE_RUBRICS))
        self.assertFalse(tree.item(fm.MORE_RUBRICS, 'open'))
        self.assertEqual(tree.get_children(fm.MORE_RUBRICS), tuple(f'rubric:R{i:02d}' for i in range(30, 35)))
        self.assertIn('(5)', tree.item(fm.MORE_RUBRICS, 'text'))                        # new of the five
        win.show('rubric:R33')
        self.pump(win)
        self.assertTrue(tree.item(fm.MORE_RUBRICS, 'open'))
        self.assertEqual(tree.selection(), ('rubric:R33',))

    def test_a_new_rubric_moves_one_under_more(self):
        win = self.open()
        tree = win._tree
        self.assertEqual(tree.parent('rubric:R29'), 'pms_bl')
        ManyRubrics.names = ['A00'] + ManyRubrics.names         # sorts first: R29 is the 31st now
        win.show_tree(dm.tree_from({'folders': win_folders(), 'rubrics': ManyRubrics(None).rubrics()}, True))
        self.assertEqual(tree.parent('rubric:R29'), fm.MORE_RUBRICS)
        self.assertEqual(tree.get_children(fm.MORE_RUBRICS)[0], 'rubric:R29')
        self.assertEqual(tree.get_children('pms_bl')[0], 'rubric:A00')
        ManyRubrics.names = ManyRubrics.names[1:]               # and back when it is gone
        win.show_tree(dm.tree_from({'folders': win_folders(), 'rubrics': ManyRubrics(None).rubrics()}, True))
        self.assertEqual(tree.parent('rubric:R29'), 'pms_bl')
        self.assertFalse(tree.exists('rubric:A00'))
        bulletins = [i for i in tree.get_children('pms_bl') if i != fm.MORE_RUBRICS]
        self.assertEqual(bulletins, sorted(bulletins))

    def test_deeper_rows_counted_in_the_tree_width(self):
        win = self.open()
        tree = win._tree
        tree.item('rubric:R34', text='W' * 30)        # level 4 (pms > bulletins > more > rubric)
        tree.item('rubric:R00', text='W' * 30)        # level 3, same text
        need = win.tree_need()
        tree.item('rubric:R34', text='R34')
        self.assertGreater(need, win.tree_need())               # the 4th level row decides, not cut off


def win_folders():
    return FakeFacade(None).folders()


if __name__ == '__main__':
    unittest.main()
