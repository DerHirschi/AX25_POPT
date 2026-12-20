"""GUI-50: one way to deselect in the schema and routing tables (gui/gui_classes/guiCL_tables.py)."""
import unittest
from types import SimpleNamespace as NS

from gui.gui_classes.guiCL_tables import bind_deselect, clear_selection, deselect_on_click


class FakeTree:
    def __init__(self, sel=(), region='cell', row='a'):
        self.sel, self.region, self.row, self.binds, self.focused = tuple(sel), region, row, {}, False

    def selection(self):
        return self.sel

    def selection_remove(self, *items):
        self.sel = tuple(i for i in self.sel if i not in items)

    def identify_region(self, _x, _y):
        return self.region

    def identify_row(self, _y):
        return self.row

    def focus_set(self):
        self.focused = True

    def bind(self, seq, fnc, add=None):
        self.binds[seq] = fnc


class TestDecision(unittest.TestCase):
    def test_click_on_the_selected_row(self):
        self.assertTrue(deselect_on_click('cell', 'a', ('a',)))
        self.assertTrue(deselect_on_click('tree', 'a', ('a',)))

    def test_click_on_another_row_selects_it(self):
        self.assertFalse(deselect_on_click('cell', 'b', ('a',)))

    def test_click_below_the_rows(self):
        self.assertTrue(deselect_on_click('nothing', '', ('a',)))
        self.assertFalse(deselect_on_click('nothing', '', ()))

    def test_heading_and_modifiers_keep_the_selection(self):
        self.assertFalse(deselect_on_click('heading', '', ('a',)))
        self.assertFalse(deselect_on_click('separator', '', ('a',)))
        self.assertFalse(deselect_on_click('cell', 'a', ('a',), state=0x0004))     # Control: Tk toggles
        self.assertFalse(deselect_on_click('cell', 'a', ('a',), state=0x0001))     # Shift: Tk extends
        self.assertFalse(deselect_on_click('cell', 'a', ('a', 'b')))               # several rows


class TestBinding(unittest.TestCase):
    def test_press_on_selected_row_clears_and_breaks(self):
        tree, cleared = FakeTree(sel=('a',)), []
        bind_deselect(tree, on_clear=lambda: cleared.append(1))
        self.assertEqual(tree.binds['<Button-1>'](NS(x=1, y=1, state=0)), 'break')
        self.assertEqual((tree.sel, cleared, tree.focused), ((), [1], True))

    def test_press_on_other_row_is_left_to_tk(self):
        tree = FakeTree(sel=('a',), row='b')
        bind_deselect(tree)
        self.assertIsNone(tree.binds['<Button-1>'](NS(x=1, y=1, state=0)))
        self.assertEqual(tree.sel, ('a',))

    def test_escape(self):
        tree = FakeTree(sel=('a',))
        bind_deselect(tree)
        tree.binds['<Escape>'](NS())
        self.assertEqual(tree.sel, ())

    def test_clear_without_selection(self):
        tree, cleared = FakeTree(), []
        clear_selection(tree, lambda: cleared.append(1))
        self.assertEqual(cleared, [1])


class TestSchemaFrame(unittest.TestCase):
    def _fake(self, prev=None):
        calls = {'filter': [], 'show': []}
        root = NS(set_mon_filter=lambda cfg: calls['filter'].append(cfg),
                  mon_filter=NS(to_config=lambda: {'calls': ['OLD']}))
        fake = NS(_mon_prev=prev, _gui_root=root, _view='view', _tr=lambda k: k,
                  _mon_btn=NS(configure=lambda **kw: calls.setdefault('btn', kw)),
                  _detail_var=NS(set=lambda v: calls.setdefault('detail', v)),
                  _hint_var=NS(set=lambda v: calls.setdefault('hint', v)),
                  canvas=NS(show=lambda view, path: calls['show'].append(path)))
        return fake, calls

    def test_cleared_resets_path_and_restores_filter(self):
        from gui.schema.frame import SystemSchemaFrame
        fake, calls = self._fake(prev={'calls': ['OLD']})
        SystemSchemaFrame._selection_cleared(fake)
        self.assertEqual(calls['show'], [None])
        self.assertEqual(calls['filter'], [{'calls': ['OLD']}])
        self.assertEqual((calls['detail'], calls['hint'], calls['btn']),
                         ('sy_select_hint', 'sy_monitor_reset', {'state': 'disabled'}))
        self.assertIsNone(fake._mon_prev)

    def test_cleared_without_own_filter_leaves_the_monitor(self):
        from gui.schema.frame import SystemSchemaFrame
        fake, calls = self._fake()
        SystemSchemaFrame._selection_cleared(fake)
        self.assertEqual(calls['filter'], [])
        self.assertNotIn('hint', calls)


class TestRoutingTabs(unittest.TestCase):
    def test_traffic_back_to_all(self):
        from gui.routing.tab_traffic import TrafficTab
        drawn = []
        empty = NS(selected=lambda: '')
        fake = NS(ports=empty, peers=empty, _view=('port', 1), _snap={},
                  _fill_views=lambda snap: None, _draw=lambda: drawn.append(1))
        TrafficTab._view_from_table(fake, empty, 'port')
        self.assertEqual((fake._view, drawn), (('all', None), [1]))

    def test_network_list_deselect(self):
        from gui.routing.tab_network import NetworkTab
        shown = []
        fake = NS(_list=NS(selected=lambda: ''), _selected='MD1TES', _show_detail=lambda: shown.append(1),
                  _visible_view=lambda: 0)
        NetworkTab._select(fake, '')
        self.assertEqual((fake._selected, shown), ('', [1]))
        NetworkTab._select(fake, '')                       # nothing chosen: nothing to do
        self.assertEqual(shown, [1])


if __name__ == '__main__':
    unittest.main()
