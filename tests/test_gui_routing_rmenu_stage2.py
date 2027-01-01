import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""PRIO 67 stage 2 (routing window): call columns get 'show node in network', 'only this node in the monitor'
and 'station monitor'; Netz › Netzübersicht uses the table menu (list) and the object menu (schema). The new
entries only show or filter: nothing sends, disconnects or deletes (N5); the entries that were there before
(route check, trace, L4 connect) stay. Opening a menu does not change the selection. Calls are MD<n>xxx."""
import tkinter as tk
import unittest
from types import SimpleNamespace
from unittest import mock

from cfg.string_tab import STR_TABLE
from gui.gui_classes.row_menu_model import object_lines
from gui.routing import node_menu
from gui.routing.common import SortableTree

FORBIDDEN = ('rt_btn_delete', 'rt_btn_disconnect', 'rt_btn_send', 'rt_btn_clear')


def tr(key):
    return key


class _Win:
    def __init__(self, own=('MD1NOD',)):
        self._own = list(own)
        self.show_node = mock.Mock()
        self.monitor_node = mock.Mock()
        self.station_monitor = mock.Mock()
        self.check_route = mock.Mock()
        self.show = mock.Mock()
        self.l4_connect = mock.Mock()

    def own_station_calls(self):
        return self._own


class TkCase(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as e:
            self.skipTest(f'no display: {e}')
        self.root.withdraw()

    def tearDown(self):
        self.root.destroy()

    @staticmethod
    def labels(menu, iid, enabled_only=False):
        return [lbl for kind, lbl, en, _p in menu.lines(iid) if kind != 'sep' and (en or not enabled_only)]

    @staticmethod
    def run_entry(menu, iid, label):
        kind, _lbl, enabled, payload = next(x for x in menu.lines(iid) if x[1] == label)
        assert enabled, label
        menu._run(kind, payload)


class TestStrings(unittest.TestCase):
    def test_new_keys_in_every_language(self):
        for key in ('rt_rm_show_node', 'rt_rm_monitor_node'):
            texts = STR_TABLE[key]
            self.assertEqual(len(texts), len(STR_TABLE['rt_btn_trace']), key)
            self.assertTrue(all(t.strip() for t in texts), key)


class TestCallEntries(TkCase):
    def make(self):
        t = SortableTree(self.root, [('time', 'T', 60), ('link', 'Link', 80)])
        t.set_rows([('1', ('12:00:00', 'ALIAS:MD2NBR'), ()), ('2', ('12:00:01', ''), ())])
        t.tree.selection_set('2')
        win = _Win()
        return t, win, t.row_menu(t.call_entries(win, 'link'))

    def test_entries_show_and_filter(self):
        t, win, menu = self.make()
        s = t._getTabStr
        names = [s('rt_rm_show_node'), s('rt_rm_monitor_node'), s('sm_menu')]
        self.assertEqual(self.labels(menu, '1')[:3], names)
        menu.build('1')
        self.assertEqual(t.tree.selection(), ('2',))                     # opening: selection unchanged
        self.run_entry(menu, '1', names[0])
        self.run_entry(menu, '1', names[1])
        self.run_entry(menu, '1', names[2])
        win.show_node.assert_called_once_with('MD2NBR')                   # the call without the alias
        win.monitor_node.assert_called_once_with('MD2NBR')
        win.station_monitor.assert_called_once_with('MD2NBR')
        for key in FORBIDDEN:
            self.assertNotIn(s(key), self.labels(menu, '1'))

    def test_empty_call_is_greyed_out(self):
        t, _win, menu = self.make()
        s = t._getTabStr
        self.assertNotIn(s('rt_rm_show_node'), self.labels(menu, '2', enabled_only=True))
        self.assertNotIn(s('sm_menu'), self.labels(menu, '2', enabled_only=True))
        self.assertIn(s('rm_copy_rows'), self.labels(menu, '2', enabled_only=True))   # base menu stays

    def test_without_show_node(self):
        t = SortableTree(self.root, [('call', 'Call', 80)])
        self.assertEqual([e[1] for e in t.call_entries(_Win(), 'call', show_node=False)],
                         ['rt_rm_monitor_node', 'sm_menu'])


class TestNodeMenuRows(TkCase):
    def test_list_menu_of_the_network(self):
        t = SortableTree(self.root, [('call', 'Call', 120), ('kind', 'Kind', 60)])
        t.set_rows([('MD1NOD', ('NOD:MD1NOD', 'own'), ()), ('MD3FAR', ('FAR:MD3FAR', 'node'), ())])
        win = _Win(own=('MD1NOD', 'MD1NOD-2'))
        s = t._getTabStr
        menu = t.row_menu(node_menu.row_entries(win, s, routable=lambda v: v.get('#iid') != 'MD1NOD'))
        labels = self.labels(menu, 'MD3FAR')
        self.assertEqual(labels[:3], [s('rt_btn_check_route'), s('rt_btn_trace'), s('rt_btn_l4_connect')])
        subs = next(x for x in menu.lines('MD3FAR') if x[1] == s('rt_btn_l4_connect'))[3]   # PRIO 165: submenu
        self.assertEqual([x[1] for x in subs], ['MD1NOD', 'MD1NOD-2'])
        self.assertIn(s('rt_rm_monitor_node'), labels)
        self.assertIn(s('rm_copy_cell'), labels)                          # base menu of the table
        self.run_entry(menu, 'MD3FAR', s('rt_btn_check_route'))
        win.check_route.assert_called_once_with('MD3FAR')
        kind, _lbl, _en, payload = subs[1]
        menu._run(kind, payload)
        win.l4_connect.assert_called_once_with('MD1NOD-2', 'MD3FAR')
        self.run_entry(menu, 'MD3FAR', s('sm_menu'))
        win.station_monitor.assert_called_once_with('MD3FAR')
        self.run_entry(menu, 'MD3FAR', s('rm_copy_call'))
        self.assertEqual(self.root.clipboard_get(), 'MD3FAR')
        own = self.labels(menu, 'MD1NOD', enabled_only=True)              # the own node: no route check / connect
        self.assertNotIn(s('rt_btn_check_route'), own)
        self.assertNotIn(s('rt_btn_l4_connect'), own)                    # its submenu greyed
        self.assertIn(s('rt_rm_monitor_node'), own)

    def test_no_own_station_greys_connect(self):
        t = SortableTree(self.root, [('call', 'Call', 120)])
        t.set_rows([('MD3FAR', ('MD3FAR',), ())])
        s = t._getTabStr
        menu = t.row_menu(node_menu.row_entries(_Win(own=()), s))
        self.assertNotIn(s('rt_btn_l4_connect'), self.labels(menu, 'MD3FAR', enabled_only=True))


class TestNodeMenuObject(unittest.TestCase):
    def lines(self, win, call='MD3FAR'):
        return object_lines(node_menu.object_entries(win, call), tr)

    def test_schema_node(self):
        win = _Win()
        lines = self.lines(win)
        self.assertEqual([lbl for kind, lbl, _e, _p in lines if kind != 'sep'],
                         ['rt_btn_check_route', 'rt_btn_trace', 'rt_btn_l4_connect', 'rt_rm_monitor_node',
                          'sm_menu', 'rm_show_lagebild', 'cm_connect', 'rm_open_userdb',   # PRIO 149 stage 2
                          'rm_copy_call'])     # R71 B1 (GUI-2, with DEV-GUI)
        by = {lbl: (kind, payload) for kind, lbl, _e, payload in lines}
        by['rt_btn_l4_connect'][1]()
        win.l4_connect.assert_called_once_with('MD1NOD', 'MD3FAR')
        by['rt_rm_monitor_node'][1]()
        win.monitor_node.assert_called_once_with('MD3FAR')
        self.assertEqual(by['rm_copy_call'], ('copy', 'MD3FAR'))

    def test_several_own_stations_cascade_and_none(self):
        lines = self.lines(_Win(own=('MD1NOD', 'MD1NOD-2')))
        cascade = next(x for x in lines if x[0] == 'cascade')
        self.assertEqual([lbl for _k, lbl, _e, _p in cascade[3]], ['MD1NOD', 'MD1NOD-2'])
        none = next(x for x in self.lines(_Win(own=())) if x[1] == 'rt_btn_l4_connect')
        self.assertFalse(none[2])
        self.assertEqual(object_lines(node_menu.object_entries(_Win(), ''), tr), [])

    def test_canvas_skips_the_own_node(self):
        from gui.routing.tab_network import NetworkTab
        net = SimpleNamespace(nodes={'MD1NOD': SimpleNamespace(kind='own'), 'MD3FAR': SimpleNamespace(kind='node')})
        fake = SimpleNamespace(_net=net, _win=_Win(), _canvas_call=lambda: 'MD1NOD')
        fake._routable = lambda call: NetworkTab._routable(fake, call)
        self.assertEqual(NetworkTab._canvas_entries(fake), [])
        fake._canvas_call = lambda: 'MD3FAR'
        self.assertEqual(NetworkTab._canvas_entries(fake)[0][1], 'rt_btn_check_route')
        fake._canvas_call = lambda: ''
        self.assertEqual(NetworkTab._canvas_entries(fake), [])


class TestWindowActions(TkCase):
    def test_show_node_and_monitor_node(self):
        from gui.routing.routing_window import RoutingWindow
        from gui.routing.tab_monitor import MonitorTab
        monitor = MonitorTab(self.root, SimpleNamespace())
        fake = SimpleNamespace(show=mock.Mock(), monitor=monitor)
        RoutingWindow.monitor_node(fake, 'md2nbr')
        self.assertEqual(monitor._filter.get(), 'MD2NBR')
        fake.show.assert_called_once_with('diag', 'monitor')
        RoutingWindow.show_node(fake, 'MD3FAR')
        fake.show.assert_called_with('network', 'net', select='MD3FAR')
        fake.show.reset_mock()
        RoutingWindow.show_node(fake, '')
        RoutingWindow.monitor_node(fake, '')
        fake.show.assert_not_called()

    def test_station_monitor_opens_the_window(self):
        from gui.routing.routing_window import RoutingWindow
        opened = []
        fake = SimpleNamespace(_gui_root=SimpleNamespace(toplevel_manager=SimpleNamespace(
            open_station_monitor=opened.append)))
        RoutingWindow.station_monitor(fake, 'NBR:MD2NBR')
        self.assertEqual(opened, ['MD2NBR'])

    def test_monitor_table_has_the_menu(self):
        from gui.routing.tab_monitor import MonitorTab
        win = _Win()
        tab = MonitorTab(self.root, win)
        tab.table.tree.insert('', tk.END, iid='7', values=('12:00:00', 'RX', 'MD2NBR', 'P1', 'L3', 'x'))
        labels = self.labels(tab.table.menu, '7')
        self.assertIn(tab._getTabStr('rt_rm_monitor_node'), labels)
        self.run_entry(tab.table.menu, '7', tab._getTabStr('rt_rm_show_node'))
        win.show_node.assert_called_once_with('MD2NBR')


if __name__ == '__main__':
    unittest.main()
