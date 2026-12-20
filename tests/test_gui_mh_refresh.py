import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""PRIO 28: the MH table follows the MH list, keeps sort, filter, selection and scroll; display limit."""
import tkinter as tk
import tkinter.ttk  # noqa: F401
import unittest
from types import SimpleNamespace

from gui.guiMH.guiMH import MHWin
from gui.gui_classes.conn_hist_model import MH_MAX_ROWS


def ent(call, port=0):
    return SimpleNamespace(own_call=call, port_id=port, port='P', axip_add=('', 0), pac_n=1, rej_n=0, route=[],
                           axip_fail=0, first_seen=None, last_seen=None)


class _Var:
    def __init__(self, value=''):
        self.value = value

    def get(self):
        return self.value


class _MH:
    def __init__(self, entries):
        self.entries = entries
        self.asked = []

    def get_sort_mh_entry(self, flag_str, reverse):
        self.asked.append((flag_str, reverse))
        return {e.own_call: e for e in (reversed(self.entries) if reverse else self.entries)}


def fake(entries, port=''):
    mh = _MH(entries)
    f = SimpleNamespace(_rev_ent=True, _mh_sort=('last', False), _port_filter_var=_Var(port),
                        get_mh=lambda: mh, _get_userDB=lambda: SimpleNamespace(get_locator=lambda c: '',
                                                                               get_distance=lambda c: 0),
                        _tree_data=[], _old_mh_data=None, built=[])
    f._update_tree = lambda: f.built.append([r[0][0] for r in f._tree_data])
    f._update_map = lambda: None
    f._update_dx_his = lambda *_a: None
    f._on_filter_select = lambda *_a: None
    for name in ('_refresh_mh', '_format_tree_ent', '_update_mh', '_sort_entry', '_on_port_filter_select'):
        setattr(f, name, getattr(MHWin, name).__get__(f))
    return f, mh


class TestRefresh(unittest.TestCase):
    def setUp(self):
        import gui.guiMH.guiMH as gm
        self._conv = gm.conv_time_DE_str
        gm.conv_time_DE_str = lambda _t: ''

    def tearDown(self):
        import gui.guiMH.guiMH as gm
        gm.conv_time_DE_str = self._conv

    def test_new_station_appears(self):
        f, mh = fake([ent('MD1TES')])
        f._refresh_mh()
        mh.entries.append(ent('MD2XYZ'))
        f._refresh_mh()
        f._refresh_mh()                                   # unchanged: no rebuild
        self.assertEqual(f.built, [['MD1TES'], ['MD1TES', 'MD2XYZ']])

    def test_sort_direction_kept_by_refresh_and_port_filter(self):
        f, mh = fake([ent('MD1TES', 0), ent('MD2XYZ', 1)])
        f._sort_entry('call')
        self.assertEqual(mh.asked[-1], ('call', True))
        f._refresh_mh()
        f._port_filter_var.value = '1'
        f._on_port_filter_select()
        self.assertEqual(mh.asked[-2:], [('call', True), ('call', True)])
        self.assertEqual(f.built[-1], ['MD2XYZ'])         # filter applied to the table
        f._sort_entry('call')
        self.assertEqual(mh.asked[-1], ('call', False))

    def test_display_limit(self):
        f, _mh = fake([ent(f'MD{i}TES') for i in range(MH_MAX_ROWS + 5)])
        f._refresh_mh()
        self.assertEqual(len(f._tree_data), MH_MAX_ROWS)


class TestTreeKeepsSelection(unittest.TestCase):
    def test_selection_and_scroll_survive_rebuild(self):
        try:
            root = tk.Tk()
        except tk.TclError as e:
            self.skipTest(f'no display: {e}')
        try:
            tv = tk.ttk.Treeview(root, columns=('mh_call', 'x'), height=3)
            tv.pack()
            rows = [((f'MD{i}TES', str(i)), False) for i in range(30)]
            for r in rows:
                tv.insert('', 'end', values=r[0])
            tv.selection_set(tv.get_children()[12])
            tv.yview_moveto(0.4)
            root.update()
            top = tv.yview()[0]
            f = SimpleNamespace(_tree=tv, _tree_data=rows, _aprs_icon_tab_16={},
                                _root_win=SimpleNamespace(get_AIS_mainGUI=lambda: SimpleNamespace(
                                    get_symbol_fm_node_tab=lambda c: None)))
            MHWin._update_tree(f)
            root.update()
            self.assertEqual([tv.set(i, 'mh_call') for i in tv.selection()], ['MD12TES'])
            self.assertAlmostEqual(tv.yview()[0], top, places=2)
        finally:
            root.destroy()


if __name__ == '__main__':
    unittest.main()
