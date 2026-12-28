import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""RM4: right-click menus in the routing window (KOORDINATION>GUI-17, NETROM>GUI-3 B).
Opening does not change the selection; an action acts on the row under the mouse (selects it first);
sending actions only where they exist already (Ziele menu, dialogs); copy as shown."""
import tkinter as tk
import unittest
from unittest import mock

from gui.routing.common import SortableTree
from cfg.string_tab import STR_TABLE


def labels(menu, iid):
    return [lbl for kind, lbl, _en, _p in menu.lines(iid) if kind != 'sep']


def line(menu, iid, label):
    return next(x for x in menu.lines(iid) if x[1] == label)


def run(menu, iid, label):
    kind, _lbl, enabled, payload = line(menu, iid, label)
    assert enabled, label
    menu._run(kind, payload)


class TkCase(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as e:
            self.skipTest(f'no display: {e}')
        self.root.withdraw()

    def tearDown(self):
        self.root.destroy()


class TestSortableTree(TkCase):
    def test_action_acts_on_row_under_mouse(self):
        t = SortableTree(self.root, [('call', 'Call', 80), ('port', 'Port', 40)])
        t.set_rows([('MD1TES', ('ALIAS:MD1TES', 1), ()), ('MD2XYZ', ('MD2XYZ', 2), ())])
        t.tree.selection_set('MD2XYZ')
        seen = []
        menu = t.row_menu([('action', 'Do it', lambda iid: seen.append((iid, t.selected()))),
                           ('copy', 'rm_copy_call', 'call', None)])
        menu.build('MD1TES')
        self.assertEqual(t.tree.selection(), ('MD2XYZ',))                 # opening: selection unchanged
        run(menu, 'MD1TES', 'Do it')
        self.assertEqual(seen, [('MD1TES', 'MD1TES')])                     # acts on the row, selects it first
        run(menu, 'MD1TES', t._getTabStr('rm_copy_call'))
        self.assertEqual(self.root.clipboard_get(), 'ALIAS:MD1TES')

    def test_old_context_menu_api(self):
        t = SortableTree(self.root, [('call', 'Call', 80)])
        t.set_rows([('A', ('A',), ()), ('B', ('B',), ())])
        got = []
        menu = t.context_menu([('Ping', got.append)])
        run(menu, 'B', 'Ping')
        self.assertEqual(got, ['B'])
        self.assertEqual(t.selected(), 'B')


class _Win:
    def __init__(self, own=('MD1TES', 'MD1TES-2')):
        self._own = list(own)
        self.check_route = mock.Mock()
        self.show = mock.Mock()
        self.l4_connect = mock.Mock()
        self.popt = None

    def own_station_calls(self):
        return self._own

    def admin(self):
        return None


class TestHeardTab(TkCase):
    def make(self, own=('MD1TES', 'MD1TES-2')):
        from gui.routing.tab_heard import HeardTab
        win = _Win(own)
        tab = HeardTab(self.root, win)
        snap = {'l3heard': {'entries': [
                    {'call': 'TEST01', 'port_id': 1, 'last': 0, 'rx_bytes': 0, 'tx_bytes': 0},
                    {'call': 'TEST02', 'port_id': 2, 'last': 0, 'rx_bytes': 0, 'tx_bytes': 0}], 'max': 10, 'start': 0},
                'heard_nodes': [], 'peers': [], 'auto': {}, 'nodes': [{'call': 'TEST01'}]}
        tab.update_snapshot(snap)
        return tab, win

    def test_l3mh_like_destinations(self):
        tab, win = self.make()
        m = tab.l3mh.menu
        get = tab._getTabStr
        check = get('rt_btn_check_route')
        self.assertTrue(line(m, 'TEST01', check)[2])
        self.assertFalse(line(m, 'TEST02', check)[2])                     # not in the node table: greyed
        run(m, 'TEST01', check)
        win.check_route.assert_called_once_with('TEST01')
        run(m, 'TEST02', get('rt_btn_trace'))
        win.show.assert_called_once_with('network', 'trace', select='TEST02')
        kind, _lbl, enabled, subs = line(m, 'TEST01', get('rt_btn_l4_connect'))
        self.assertEqual((kind, enabled), ('cascade', True))              # PRIO 165: a submenu of the own calls
        self.assertEqual([x[1] for x in subs], ['MD1TES', 'MD1TES-2'])
        sub = next(x for x in line(m, 'TEST02', get('rt_btn_l4_connect'))[3] if x[1] == 'MD1TES-2')
        m._run(sub[0], sub[3])
        win.l4_connect.assert_called_once_with('MD1TES-2', 'TEST02')
        self.assertIn(get('rt_btn_add_as_link'), labels(m, 'TEST01'))
        run(m, 'TEST01', get('rm_copy_call'))
        self.assertEqual(self.root.clipboard_get(), 'TEST01')

    def test_single_own_station(self):
        tab, _win = self.make(own=('MD1TES',))
        self.assertIn(tab._getTabStr('rt_btn_l4_connect'), labels(tab.l3mh.menu, 'TEST01'))


class TestNoNewSendKinds(TkCase):
    def test_links_and_circuits_without_disconnect(self):
        from gui.routing import tab_links, tab_circuits
        forbidden = {text for k in ('rt_btn_disconnect', 'rt_btn_cir_disc', 'rt_btn_enable_toggle',
                                    'rt_btn_measure', 'rt_btn_block', 'rt_btn_unblock', 'rt_btn_check_via')
                     for text in STR_TABLE[k]}                          # all languages
        win = mock.MagicMock()
        links = tab_links.LinksTab(self.root, win)
        cir = tab_circuits.CircuitsTab(self.root, win)
        for tab in (links, cir):
            tab.table.set_rows([('X|1', ['MD1TES'] * len(tab.table.tree['columns']), ())])
            self.assertFalse(forbidden & set(labels(tab.table.menu, 'X|1')), type(tab).__name__)


class TestStrings(unittest.TestCase):
    def test_rt_copy(self):
        for k in ('rt_copy_user', 'rt_copy_l3_partner', 'rt_copy_dest', 'rt_copy_link', 'rt_copy_ip', 'rt_copy_gw'):
            self.assertEqual(len(STR_TABLE[k]), 11, k)


if __name__ == '__main__':
    unittest.main()
