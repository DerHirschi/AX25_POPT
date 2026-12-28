import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""PRIO 165 (user 28.12.): "Verbinden (NET/ROM L4)" offers the own calls in a submenu - stations, port calls, the
node call and the BBS sysop call; default the call chosen last, else the sysop call. The chosen call reaches
routing.l4_connect, which checks the same list (fail-closed). The origin node stays the own node (l4.connect)."""
import tkinter as tk
import unittest
from types import SimpleNamespace
from unittest import mock

from core.routing import admin as admin_mod
from core.routing import routing_ui_port as port
from gui.gui_classes.row_menu_model import resolve, object_lines, sub_entries
from gui.routing import node_menu


class _Cfg:
    def __init__(self, stations=('MD1ABC',), port_calls=('MD1ABC-2', 'NO CALL!', ''), sysop='md2xyz'):
        self.stations, self.port_calls, self.sysop = stations, port_calls, sysop

    def get_stat_CFGs(self):
        return {call: {} for call in self.stations}

    def get_all_stationCalls(self):
        return list(self.port_calls)

    def get_BBS_cfg(self):
        return {'sysop': self.sysop}


def _admin(cfg, node='MD1ABC-5'):
    adm = admin_mod.RoutingAdmin.__new__(admin_mod.RoutingAdmin)
    adm.e = SimpleNamespace(node_call=node)
    return adm, mock.patch.object(admin_mod.RoutingAdmin, '_cfg', staticmethod(lambda: cfg))


class TestOwnCalls(unittest.TestCase):
    def test_all_sources_valid_only(self):
        adm, patch = _admin(_Cfg())
        with patch:
            got = adm.l4_own_calls()
        self.assertEqual(got, {'calls': ['MD1ABC', 'MD1ABC-2', 'MD1ABC-5', 'MD2XYZ'],
                               'node': 'MD1ABC-5', 'sysop': 'MD2XYZ'})

    def test_no_sysop_no_ports(self):
        class Broken(_Cfg):
            def get_all_stationCalls(self):
                raise RuntimeError('no ports yet')
        adm, patch = _admin(Broken(sysop=''), node='')
        with patch:
            self.assertEqual(adm.l4_own_calls(), {'calls': ['MD1ABC'], 'node': '', 'sysop': ''})

    def test_invalid_sysop_left_out(self):
        adm, patch = _admin(_Cfg(sysop='TOOLONGCALL'))
        with patch:
            got = adm.l4_own_calls()
        self.assertEqual(got['sysop'], '')
        self.assertNotIn('TOOLONGCALL', got['calls'])


class TestFacade(unittest.TestCase):
    def setUp(self):
        self.seen = []
        own = {'calls': ['MD1ABC', 'MD1ABC-5', 'MD2XYZ'], 'node': 'MD1ABC-5', 'sysop': 'MD2XYZ'}

        def l4_connect(own_call, dest):
            self.seen.append((own_call, dest))
            return SimpleNamespace(ch_index=2), 'ok'
        engine = SimpleNamespace(l4_connect=l4_connect, admin=SimpleNamespace(l4_own_calls=lambda: dict(own)))
        self.core = SimpleNamespace(get_routing_engine=lambda: engine)
        self.role = mock.patch('core.ui_port.conn_port._client_role', return_value='admin')
        self.role.start()

    def tearDown(self):
        self.role.stop()

    def test_sysop_call_reaches_connect(self):
        self.assertEqual(port._l4_connect(self.core, 1, 'md2xyz', 'MD9NOD'), [2, 'ok'])
        self.assertEqual(self.seen, [('MD2XYZ', 'MD9NOD')])

    def test_foreign_call_refused(self):
        with self.assertRaises(ValueError):
            port._l4_connect(self.core, 1, 'MD7OTH', 'MD9NOD')
        self.assertEqual(self.seen, [])

    def test_queries(self):
        self.assertEqual(port._routing_stations(self.core), ['MD1ABC', 'MD1ABC-5', 'MD2XYZ'])
        self.assertEqual(port._routing_l4_calls(self.core)['sysop'], 'MD2XYZ')
        none = SimpleNamespace(get_routing_engine=lambda: None)
        self.assertEqual(port._routing_l4_calls(none), {'calls': [], 'node': '', 'sysop': ''})


class _Win:
    def __init__(self, calls=('MD1ABC', 'MD1ABC-5', 'MD2XYZ'), node='MD1ABC-5', sysop='MD2XYZ'):
        self.info = {'calls': list(calls), 'node': node, 'sysop': sysop}
        self.connected = []

    def l4_calls(self):
        return dict(self.info)

    def l4_connect(self, own, dest):
        node_menu.remember_l4(own)          # like RoutingWindow.l4_connect
        self.connected.append((own, dest))


def _rows(entries):
    """the SortableTree.row_menu form (gui/routing/common.py wrap): an action gets the row id"""
    def wrap(ent):
        if ent[0] == 'cascade':
            return 'cascade', ent[1], lambda subs=ent[2]: [wrap(e) for e in sub_entries(subs)]
        if ent[0] != 'action':
            return ent
        return 'action', ent[1], ent[2], '#iid', ent[3] if len(ent) > 3 else None
    return [wrap(e) for e in entries]


def _s(key):
    return {'rt_l4_role_node': 'Node', 'rt_l4_role_sysop': 'Sysop'}.get(key, key)


class TestChoice(unittest.TestCase):
    def setUp(self):
        node_menu.remember_l4('')
        self.addCleanup(node_menu.remember_l4, '')

    def test_default_sysop_then_last(self):
        win = _Win()
        self.assertEqual(node_menu.l4_choice(win)[0], ['MD2XYZ', 'MD1ABC-5', 'MD1ABC'])
        node_menu.remember_l4('MD1ABC')
        self.assertEqual(node_menu.l4_choice(win)[0], ['MD1ABC', 'MD1ABC-5', 'MD2XYZ'])
        node_menu.remember_l4('MD5GON')                     # no longer an own call: back to the sysop call
        self.assertEqual(node_menu.l4_choice(win)[0][0], 'MD2XYZ')

    def test_default_node_without_sysop(self):
        self.assertEqual(node_menu.l4_choice(_Win(sysop=''))[0], ['MD1ABC-5', 'MD1ABC', 'MD2XYZ'])

    def test_labels(self):
        info = _Win().info
        self.assertEqual(node_menu.l4_label('MD2XYZ', info, _s), 'MD2XYZ (Sysop)')
        self.assertEqual(node_menu.l4_label('MD1ABC-5', info, _s), 'MD1ABC-5 (Node)')
        self.assertEqual(node_menu.l4_label('MD1ABC', info, _s), 'MD1ABC')

    def test_row_submenu_passes_chosen_call(self):
        win = _Win()
        entries = _rows(node_menu.row_entries(win, _s))
        lines = resolve(entries, {'#iid': 'MD9NOD', 'call': 'MD9NOD'}, _s)
        kind, _label, enabled, subs = next(x for x in lines if x[1] == 'rt_btn_l4_connect')
        self.assertEqual((kind, enabled), ('cascade', True))
        self.assertEqual([x[1] for x in subs], ['MD2XYZ (Sysop)', 'MD1ABC-5 (Node)', 'MD1ABC'])
        callback, value = subs[1][3]
        callback(value)
        self.assertEqual(win.connected, [('MD1ABC-5', 'MD9NOD')])
        again = resolve(entries, {'#iid': 'MD9NOD', 'call': 'MD9NOD'}, _s)      # read when the menu opens
        subs = next(x for x in again if x[1] == 'rt_btn_l4_connect')[3]
        self.assertEqual(subs[0][1], 'MD1ABC-5 (Node)')

    def test_row_one_call_plain_entry(self):
        entries = _rows(node_menu.row_entries(_Win(calls=('MD1ABC-5',), sysop=''), _s))
        lines = resolve(entries, {'#iid': 'MD9NOD'}, _s)
        self.assertEqual(next(x for x in lines if x[1] == 'rt_btn_l4_connect')[0], 'action')

    def test_object_submenu(self):
        win = _Win()
        win._getTabStr = _s
        lines = object_lines(node_menu.object_entries(win, 'MD9NOD'), _s)
        subs = next(x for x in lines if x[1] == 'rt_btn_l4_connect')[3]
        self.assertEqual(subs[0][1], 'MD2XYZ (Sysop)')
        subs[0][3]()
        self.assertEqual(win.connected, [('MD2XYZ', 'MD9NOD')])

    def test_window_without_query(self):
        win = SimpleNamespace(own_station_calls=lambda: ['MD1ABC'])
        self.assertEqual(node_menu.l4_choice(win)[0], ['MD1ABC'])


class TestModelCascade(unittest.TestCase):
    def test_greyed_when_nothing_to_choose(self):
        entries = [('cascade', 'sub', lambda: [('action', 'a', lambda _v: None, 'call', lambda _v: False)])]
        self.assertEqual(resolve(entries, {'call': 'X'}, str)[0][:3], ('cascade', 'sub', False))
        self.assertEqual(resolve([('cascade', 'sub', [])], {}, str)[0][2], False)


class TestTkRowMenu(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as e:
            self.skipTest(f'no display: {e}')
        self.root.withdraw()
        node_menu.remember_l4('')
        self.addCleanup(node_menu.remember_l4, '')

    def tearDown(self):
        self.root.destroy()

    def test_sortable_tree_cascade(self):
        from gui.routing.common import SortableTree
        tree = SortableTree(self.root, [('call', 'Call', 80)])
        tree.set_rows([('MD9NOD', ('MD9NOD',), ())])
        win = _Win()
        menu = tree.row_menu(node_menu.row_entries(win, _s))
        built = menu.build('MD9NOD')
        built = menu.build('MD9NOD')                        # again: the old submenu goes, one cascade stays
        index = next(i for i in range(built.index(tk.END) + 1) if built.type(i) == 'cascade')
        sub = built.nametowidget(built.entrycget(index, 'menu'))
        self.assertEqual(sub.entrycget(0, 'label'), 'MD2XYZ (Sysop)')
        self.assertEqual(len(built.winfo_children()), 1)
        sub.invoke(2)
        self.assertEqual(win.connected, [('MD1ABC', 'MD9NOD')])
        self.assertEqual(tree.selected(), 'MD9NOD')


if __name__ == '__main__':
    unittest.main()
