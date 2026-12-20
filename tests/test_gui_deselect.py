"""GUI-50: one way to deselect in the schema and routing tables (gui/gui_classes/guiCL_tables.py)."""
import unittest
from types import SimpleNamespace as NS

from gui.gui_classes.guiCL_tables import DESELECT_DELAY_MS, bind_deselect, clear_selection, deselect_on_click


class FakeTree:
    def __init__(self, sel=(), region='cell', row='a'):
        self.sel, self.region, self.row, self.binds, self.focused = tuple(sel), region, row, {}, False
        self.tags = ('.t', 'Treeview', '.', 'all')
        self.planned, self.cancelled = {}, []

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

    def bindtags(self, tags=None):
        if tags is None:
            return self.tags
        self.tags = tuple(tags)

    def bind_class(self, _tag, seq, fnc):
        self.binds[seq] = fnc

    def bind(self, seq, fnc, add=None):
        self.binds['widget' + seq] = fnc

    def after(self, ms, fnc):
        ident = f'after#{len(self.planned)}'
        self.planned[ident] = (ms, fnc)
        return ident

    def after_cancel(self, ident):
        self.cancelled.append(ident)
        self.planned.pop(ident, None)

    def run_planned(self):
        for ident in list(self.planned):
            self.planned.pop(ident)[1]()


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
    def test_own_bindtag_after_the_widget(self):
        tree = FakeTree()
        tag = bind_deselect(tree)
        self.assertEqual(tree.tags[:3], ('.t', tag, 'Treeview'))       # table <Double-1> runs first
        bind_deselect(tree)
        self.assertEqual(tree.tags.count(tag), 1)

    def test_click_on_selected_row_deselects_after_the_delay(self):
        tree, cleared = FakeTree(sel=('a',)), []
        bind_deselect(tree, on_clear=lambda: cleared.append(1))
        self.assertEqual(tree.binds['<Button-1>'](NS(x=1, y=1, state=0)), 'break')
        self.assertEqual(tree.sel, ('a',))                               # not yet
        self.assertEqual([ms for ms, _f in tree.planned.values()], [DESELECT_DELAY_MS])
        self.assertGreater(DESELECT_DELAY_MS, 500)                       # Tk double click time
        tree.run_planned()
        self.assertEqual((tree.sel, cleared, tree.focused), ((), [1], True))

    def test_double_click_on_selected_row_keeps_it(self):
        """GUI-56: tab_heard/tab_config <Double-1> handlers need the selected row."""
        tree = FakeTree(sel=('a',))
        bind_deselect(tree)
        seen = []
        tree.binds['<Button-1>'](NS(x=1, y=1, state=0))                  # first press of the double click
        seen.append(tree.selection())                                    # the table's own <Double-1>
        tree.binds['<Double-1>'](NS(x=1, y=1, state=0))
        tree.run_planned()
        self.assertEqual(seen, [('a',)])
        self.assertEqual(tree.sel, ('a',))
        self.assertEqual(len(tree.cancelled), 1)

    def test_press_on_other_row_is_left_to_tk(self):
        tree = FakeTree(sel=('a',), row='b')
        bind_deselect(tree)
        self.assertIsNone(tree.binds['<Button-1>'](NS(x=1, y=1, state=0)))
        self.assertEqual((tree.sel, tree.planned), (('a',), {}))

    def test_escape_at_once(self):
        tree = FakeTree(sel=('a',))
        bind_deselect(tree)
        tree.binds['<Escape>'](NS())
        self.assertEqual(tree.sel, ())

    def test_destroy_cancels_a_planned_deselect(self):
        tree = FakeTree(sel=('a',))
        bind_deselect(tree)
        tree.binds['<Button-1>'](NS(x=1, y=1, state=0))
        tree.binds['widget<Destroy>'](NS())
        self.assertEqual(tree.planned, {})

    def test_clear_without_selection(self):
        tree, cleared = FakeTree(), []
        clear_selection(tree, lambda: cleared.append(1))
        self.assertEqual(cleared, [1])


class TestSchemaFrame(unittest.TestCase):
    def _fake(self, prev=None, current=None, own=None):
        calls = {'filter': [], 'show': []}
        root = NS(set_mon_filter=lambda cfg: calls['filter'].append(cfg),
                  mon_filter=NS(to_config=lambda: current))
        fake = NS(_mon_prev=prev, _mon_set=own, _gui_root=root, _view='view', _tr=lambda k: k,
                  _mon_btn=NS(configure=lambda **kw: calls.setdefault('btn', kw)),
                  _detail_var=NS(set=lambda v: calls.setdefault('detail', v)),
                  _hint_var=NS(set=lambda v: calls.setdefault('hint', v)),
                  canvas=NS(show=lambda view, path: calls['show'].append(path)))
        return fake, calls

    def test_cleared_resets_path_and_restores_filter(self):
        from gui.schema.frame import SystemSchemaFrame
        fake, calls = self._fake(prev={'calls': ['OLD']}, current={'calls': ['MD2XYZ']}, own={'calls': ['MD2XYZ']})
        SystemSchemaFrame._selection_cleared(fake)
        self.assertEqual(calls['show'], [None])
        self.assertEqual(calls['filter'], [{'calls': ['OLD']}])
        self.assertEqual((calls['detail'], calls['hint'], calls['btn']),
                         ('sy_select_hint', 'sy_monitor_reset', {'state': 'disabled'}))
        self.assertIsNone(fake._mon_prev)

    def test_filter_changed_by_the_user_stays(self):
        """GUI-56: the user edited the filter after 'monitor: only this station' - deselect keeps it."""
        from gui.schema.frame import SystemSchemaFrame
        fake, calls = self._fake(prev={'calls': ['OLD']}, current={'calls': ['MD3ABC']}, own={'calls': ['MD2XYZ']})
        SystemSchemaFrame._selection_cleared(fake)
        self.assertEqual(calls['filter'], [])
        self.assertEqual(calls['hint'], '')
        self.assertIsNone(fake._mon_prev)
        self.assertIsNone(fake._mon_set)

    def test_monitor_only_remembers_both_filters(self):
        from gui.schema.frame import SystemSchemaFrame
        state = {'cfg': {'enabled': False, 'calls': ''}}
        root = NS(mon_filter=NS(to_config=lambda: dict(state['cfg'])),
                  set_mon_filter=lambda cfg: state.update(cfg=cfg))
        fake = NS(_mon_prev=None, _mon_set=None, _gui_root=root, _demo=False, _tr=lambda k: k,
                  _conn=lambda: NS(call='MD2XYZ'), _hint_var=NS(set=lambda v: None))
        SystemSchemaFrame._monitor_only(fake)
        self.assertEqual(fake._mon_prev, {'enabled': False, 'calls': ''})
        self.assertEqual(fake._mon_set, state['cfg'])
        self.assertNotEqual(fake._mon_set, fake._mon_prev)

    def test_cleared_without_own_filter_leaves_the_monitor(self):
        from gui.schema.frame import SystemSchemaFrame
        fake, calls = self._fake()
        SystemSchemaFrame._selection_cleared(fake)
        self.assertEqual(calls['filter'], [])
        self.assertNotIn('hint', calls)


class ListTree:
    """Treeview stand-in for _fill_conns: rows in order, a selection, and a record of deletions."""
    def __init__(self):
        self.rows, self.values, self.sel, self.deleted = [], {}, (), []

    def selection(self):
        return self.sel

    def get_children(self, _parent=''):
        return tuple(self.rows)

    def exists(self, iid):
        return iid in self.rows

    def item(self, iid, values=None):
        self.values[iid] = values

    def index(self, iid):
        return self.rows.index(iid)

    def move(self, iid, _parent, index):
        self.rows.remove(iid)
        self.rows.insert(index, iid)

    def insert(self, _parent, index, iid=None, values=None):
        if iid in self.rows:
            raise RuntimeError('Item already exists')
        self.rows.insert(index, iid)
        self.values[iid] = values

    def delete(self, *iids):
        for iid in iids:
            self.rows.remove(iid)
            self.deleted.append(iid)
            self.sel = tuple(x for x in self.sel if x != iid)


class TestConnList(unittest.TestCase):
    """GUI-59: alternate clicks on two stations - the newest click must win over a refresh of the list."""
    def _frame(self, conns, selected=''):
        cleared = []
        fake = NS(_tree=ListTree(), _view=NS(conns=conns), _conn_sig=None, _selected=selected,
                  _selection_cleared=lambda: cleared.append(1))
        return fake, cleared

    @staticmethod
    def _conn(uid, call, since=60):
        return NS(uid=uid, call=call, port=0, kind='l2', since=since)

    def test_refresh_keeps_rows_and_the_users_click(self):
        from gui.schema.frame import SystemSchemaFrame
        conns = [self._conn('A', 'TEST01'), self._conn('B', 'MD2XYZ')]
        fake, _ = self._frame(conns, selected='A')
        SystemSchemaFrame._fill_conns(fake)
        fake._tree.sel = ('B',)                   # user clicked B, <<TreeviewSelect>> not handled yet
        fake._view = NS(conns=[self._conn('B', 'MD2XYZ', 200), self._conn('A', 'TEST01', 200)])
        SystemSchemaFrame._fill_conns(fake)       # a tick refreshes the list first
        self.assertEqual(fake._selected, 'B')     # before: 'A' was selected again, its path stayed
        self.assertEqual(fake._tree.sel, ('B',))
        self.assertEqual(fake._tree.deleted, [])  # in place, no rebuild
        self.assertEqual(fake._tree.rows, ['B', 'A'])
        self.assertEqual(fake._tree.values['A'][3], '00:03:20')

    def test_ended_connection_clears(self):
        from gui.schema.frame import SystemSchemaFrame
        fake, cleared = self._frame([self._conn('A', 'TEST01')], selected='A')
        SystemSchemaFrame._fill_conns(fake)
        fake._view = NS(conns=[self._conn('B', 'MD2XYZ')])
        SystemSchemaFrame._fill_conns(fake)
        self.assertEqual((fake._selected, cleared, fake._tree.rows), ('', [1], ['B']))

    def test_duplicate_uid_is_one_row(self):
        from gui.schema.frame import SystemSchemaFrame
        fake, _ = self._frame([self._conn('A', 'TEST01'), self._conn('A', 'TEST01')])
        SystemSchemaFrame._fill_conns(fake)
        self.assertEqual(fake._tree.rows, ['A'])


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
