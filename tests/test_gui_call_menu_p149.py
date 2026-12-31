"""
PRIO 149 (user 28.12., before the release): right-click actions on calls from ONE helper,
gui/gui_classes/call_menu.py.
(1) "Mit Station verbinden": New connection opens prefilled (call, port of the row) - nothing is sent (N5);
    in a remote GUI only from the role operator up (greyed below).
(2) "Route anzeigen": the route audit with the call as search filter of a provider's routes.
(3) "In User-DB öffnen": the shared open_userdb, the same entry the tables had (never twice in one menu).
Inventory: every call table of the list below has its actions; tables of other teams' windows wait in PENDING
until they are hooked on their picked state. Stage 2 (A17, R83, KOORDINATION): MH window (MH, DX alarm, connect
history, beacon tracer), NET/ROM GUI (destinations list and schema, neighbours, L3 heard, heard, refused, links,
IP), route audit, user DB (overview, connect history), monitor list, New connection (favourites, history: route
and user DB - connecting is the window's own).
Calls MD<n>xxx.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import os
import unittest
from types import SimpleNamespace as NS
from unittest import mock

from gui.gui_classes import call_menu as cm
from gui.gui_classes.row_menu_model import resolve, object_lines
from tests.display_ok import display_ok

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, '..')


def tr(key):
    return key


class Manager:
    def __init__(self, audit=None):
        self.calls, self.route_audit_win, self.new_conn_win = [], audit, None

    def open_user_db_win(self, ent_key=''):
        self.calls.append(('userdb', ent_key))

    def open_window(self, key):
        self.calls.append(('open', key))

    def open_new_conn_win(self):
        self.calls.append(('new_conn',))
        self.new_conn_win = NS(preset_ent=lambda call, port: self.calls.append(('preset', call, port)))


def main(manager):
    return NS(toplevel_manager=manager)


def local():
    return mock.patch('gui.guiMain.ui_access.remote', return_value=False)


def remote(role):
    return [mock.patch('gui.guiMain.ui_access.remote', return_value=True),
            mock.patch('gui.guiMain.ui_access.client_of', return_value=NS(role=role))]


class TestCall(unittest.TestCase):
    def test_clean_call_and_port(self):
        self.assertEqual(cm.clean_call(' md2abc-7* '), 'MD2ABC-7')
        self.assertEqual(cm.clean_call('ALIAS:MD3XYZ via MD4QWE'), 'MD3XYZ')
        self.assertEqual(cm.clean_call(''), '')
        self.assertEqual([cm._port(v) for v in ('3', 3, '3 HF', '', '-', 'x')], [3, 3, 3, -1, -1, -1])

    def test_unknown_action(self):
        with self.assertRaises(ValueError):
            cm.call_entries(None, 'call', ('send',))


class TestActions(unittest.TestCase):
    def test_connect_prefilled_nothing_sent(self):
        m = Manager()
        with local():
            self.assertTrue(cm.connect_to(main(m), 'md2abc-7*', 3))
        self.assertEqual(m.calls, [('new_conn',), ('preset', 'MD2ABC-7', 3)])

    def test_connect_without_port_keeps_port_0(self):
        m = Manager()
        with local():
            cm.connect_to(main(m), 'MD2ABC')
        self.assertEqual(m.calls[-1], ('preset', 'MD2ABC', 0))

    def test_connect_remote_by_role(self):
        for role, ok in (('viewer', False), ('operator', True), ('admin', True), ('', False)):
            m = Manager()
            patches = remote(role)
            for p in patches:
                p.start()
            try:
                with self.subTest(role=role):
                    self.assertIs(cm.may_connect(main(m)), ok)
                    self.assertIs(cm.connect_to(main(m), 'MD2ABC'), ok)
                    self.assertEqual(bool(m.calls), ok)
            finally:
                for p in reversed(patches):
                    p.stop()

    def test_route_uses_show_call_where_offered(self):
        got = []
        m = Manager(audit=NS(show_call=got.append))
        self.assertIs(cm.show_route(main(m), 'md2abc*'), m.route_audit_win)
        self.assertEqual((m.calls, got), ([('open', 'route_audit')], ['MD2ABC']))

    def test_route_search_on_a_provider(self):
        shown = []
        model = NS(area='overview', providers=lambda: [{'id': 'off', 'available': False},
                                                         {'id': 'netrom', 'available': True}])
        m = Manager(audit=NS(model=model, show_area=lambda area, search='': shown.append((area, search))))
        cm.show_route(main(m), 'MD2ABC')
        self.assertEqual(shown, [('netrom', 'MD2ABC')])     # the overview has no search: the first provider
        model.area = 'ax25'
        model.providers = lambda: [{'id': 'netrom', 'available': True}, {'id': 'ax25', 'available': True}]
        cm.show_route(main(m), 'MD3XYZ')
        self.assertEqual(shown[-1], ('ax25', 'MD3XYZ'))     # the open provider stays

    def test_userdb(self):
        m = Manager()
        cm.show_userdb(main(m), 'md2abc-7*')
        self.assertEqual(m.calls, [('userdb', 'MD2ABC-7')])

    def test_actions_never_raise(self):
        broken = NS(toplevel_manager=NS(open_window=mock.Mock(side_effect=RuntimeError('p149')),
                                        open_user_db_win=mock.Mock(side_effect=RuntimeError('p149'))))
        with local(), self.assertLogs('PoPT', level='WARNING'):
            self.assertIsNone(cm.show_route(broken, 'MD2ABC'))
            cm.show_userdb(broken, 'MD2ABC')
        self.assertIsNone(cm.show_route(NS(), 'MD2ABC'))
        with local():
            self.assertFalse(cm.connect_to(NS(), 'MD2ABC'))
            self.assertFalse(cm.connect_to(main(Manager()), ''))


class TestEntries(unittest.TestCase):
    def setUp(self):
        # P149: the calls of these rows have a User-DB entry (greyed without: test_gui_userdb_known_p149_r83)
        p = mock.patch('gui.UserDB.userdb_known.known', return_value=True)
        p.start()
        self.addCleanup(p.stop)

    def lines(self, entries, values):
        return resolve(entries, dict(values, **{'#iid': '0', '#col': 'call'}), tr)

    def test_row_entries(self):
        m = Manager()
        entries = cm.call_entries(main(m), 'mh_call', port_column='mh_port')
        with local():
            lines = self.lines(entries, {'mh_call': 'md2abc-7', 'mh_port': '2'})
            self.assertEqual([(lab, ok) for _k, lab, ok, _p in lines],
                             [('cm_connect', True), ('cm_show_route', True), ('rm_open_userdb', True)])
            lines[0][3][0](lines[0][3][1])
            lines[2][3][0](lines[2][3][1])
        self.assertEqual(m.calls, [('new_conn',), ('preset', 'MD2ABC-7', 2), ('userdb', 'MD2ABC-7')])

    def test_empty_call_greyed(self):
        with local():
            lines = self.lines(cm.call_entries(main(Manager()), 'call'), {'call': ''})
        self.assertEqual([ok for _k, _l, ok, _p in lines], [False, False, False])

    def test_viewer_connect_greyed(self):
        patches = remote('viewer')
        for p in patches:
            p.start()
        self.addCleanup(lambda: [p.stop() for p in reversed(patches)])
        lines = self.lines(cm.call_entries(main(Manager()), 'call'), {'call': 'MD2ABC'})
        self.assertEqual([ok for _k, _l, ok, _p in lines], [False, True, True])
        items = object_lines(cm.call_items(main(Manager()), 'MD2ABC'), tr)
        self.assertEqual([ok for _k, _l, ok, _p in items], [False, True, True])

    def test_tree_entries_in_the_routing_form(self):
        m = Manager()
        calls = {'n1': 'ALIAS:MD2ABC-7', 'n2': ''}
        entries = cm.tree_entries(main(m), lambda iid: calls[iid], 'node', ('connect', 'userdb'),
                                  port_of=lambda iid: 4)
        self.assertEqual([(e[0], e[1]) for e in entries], [('action', 'cm_connect'), ('action', 'rm_open_userdb')])
        with local():
            self.assertEqual([e[3]({'node': calls['n1']}) for e in entries], [True, True])
            self.assertEqual([e[3]({'node': ''}) for e in entries], [False, False])
            entries[0][2]('n1')
            entries[1][2]('n1')
        self.assertEqual(m.calls, [('new_conn',), ('preset', 'MD2ABC-7', 4), ('userdb', 'MD2ABC-7')])

    def test_object_items(self):
        m = Manager()
        with local():
            items = object_lines(cm.call_items(main(m), 'md2abc', ('connect', 'userdb'), port=1), tr)
            self.assertEqual([lab for _k, lab, _e, _p in items], ['cm_connect', 'rm_open_userdb'])
            items[0][3]()
        self.assertEqual(m.calls[-1], ('preset', 'MD2ABC', 1))
        self.assertEqual([ok for _k, _l, ok, _p in object_lines(cm.call_items(main(m), ''), tr)],
                         [False, False, False])

    def test_texts(self):
        from cfg.string_tab_mon import STR_TABLE_MON as T
        for key in ('cm_connect', 'cm_show_route', 'rm_open_userdb'):
            with self.subTest(key=key):
                self.assertEqual(len(T[key]), 11)
                self.assertEqual(len(set(T[key])), 11)


# the call tables (file, marker in the source, actions): hooked here
INVENTORY = (
    ('gui/guiMain/frames/guiMain_TabbedSideFrame.py', "call_menu.call_entries(\n            self._root_class, 'mh_call', "
                                                       "('connect', 'route')", ('connect', 'route')),
    ('gui/plots/statistic/window.py', "call_menu.KEYS['userdb']", ('userdb',)),
    # stage 2 (A17)
    ('gui/guiMH/guiMH.py', "*calls('mh_call', 'mh_port')", ('connect', 'route')),
    ('gui/guiMH/guiMH.py', "*calls('call', 'port')", ('connect', 'route')),
    ('gui/guiMH/guiMH.py', "*calls('call', actions=('route',))", ('route',)),
    ('gui/routing/node_menu.py', "call_menu.tree_entries(window, lambda call: call, column, CALL_ACTIONS)",
     ('connect', 'userdb')),
    ('gui/routing/node_menu.py', "call_menu.call_items(window, call, CALL_ACTIONS)", ('connect', 'userdb')),
    ('gui/routing/tab_nodes.py', "table_calls(window, self.nodes, 'node', 'port')", ('connect', 'userdb')),
    ('gui/routing/tab_heard.py', "self._calls(window, self.l3mh)", ('connect', 'userdb')),
    ('gui/routing/tab_heard.py', "self._calls(window, self.heard)", ('connect', 'userdb')),
    ('gui/routing/tab_heard.py', "self._calls(window, self.refused)", ('connect', 'userdb')),
    ('gui/routing/tab_links.py', "table_calls(window, self.table, 'call', 'port')", ('connect', 'userdb')),
    ('gui/routing/tab_ip.py', "table_calls(window, self.table) +", ('connect', 'userdb')),
    ('gui/route_audit/window.py', "self._call_entries(self._table, 'target')", ('connect', 'userdb')),
    ('gui/UserDB/guiUserDBoverview.py', "call_menu.call_entries(self._root_win, 'uDB_call', ('connect', 'route'))",
     ('connect', 'route')),
    ('gui/UserDB/guiUserDB_connHistory.py', "call_menu.call_entries(self._popt_root, 'call', ('connect', 'route')",
     ('connect', 'route')),
    ('gui/guiMain/frames/guiMain_MonTreeFrame.py',
     "call_menu.call_entries(self._gui_root, 'from', ('connect', 'route'))", ('connect', 'route')),
    ('gui/guiNewConnWin.py', "call_menu.call_items(self._main, call, NEW_CONN_CALL_ACTIONS)", ('route', 'userdb')),
)
# waiting for their owners' picked state (coordinated by post; move a line to INVENTORY when hooked)
PENDING = ()                    # stage 2 complete (A17, R83)


class TestInventory(unittest.TestCase):
    def test_hooked_tables(self):
        for path, marker, _actions in INVENTORY:
            with self.subTest(path=path):
                with open(os.path.join(ROOT, path), encoding='utf-8') as f:
                    self.assertIn(marker, f.read())

    def test_pending_files_exist(self):
        for path, _owner, actions in PENDING:
            self.assertTrue(os.path.exists(os.path.join(ROOT, path)), path)
            self.assertTrue(set(actions) <= set(cm.ACTIONS))


class TestNewConnMenu(unittest.TestCase):
    """ New connection's lists: route and user DB at the target of the row, greyed for a local target """

    def setUp(self):
        # P149: the calls of these rows have a User-DB entry (greyed without: test_gui_userdb_known_p149_r83)
        p = mock.patch('gui.UserDB.userdb_known.known', return_value=True)
        p.start()
        self.addCleanup(p.stop)


    def menu_of(self, dest, port, local_word='LOKAL'):
        import gui.guiNewConnWin as nc
        m = Manager()
        added = []
        menu = NS(add_separator=lambda: added.append(('sep',)),
                  add_command=lambda label, command, state: added.append((label, command, state)))
        fake = NS(_main=main(m), _getTabStr=lambda k: local_word if k == 'gtab_newcon_local' else k)
        tree = NS(set=lambda iid, col: {'dest': dest, 'port': port}[col])
        nc.NewConnWin._add_call_items(fake, menu, tree, 'r1')
        return m, added

    def test_route_and_userdb(self):
        m, added = self.menu_of('MD2ABC-3', '1 (MD-Port)')
        self.assertEqual([a[0] for a in added], ['sep', 'cm_show_route', 'rm_open_userdb'])
        self.assertEqual([a[2] for a in added[1:]], ['normal', 'normal'])
        added[2][1]()
        self.assertEqual(m.calls, [('userdb', 'MD2ABC-3')])

    def test_local_target_greyed(self):
        _m, added = self.menu_of('MD3BOX', 'LOKAL')
        self.assertEqual([a[2] for a in added[1:]], ['disabled', 'disabled'])


class TestStage2Entries(unittest.TestCase):
    """ the NET/ROM GUI's row form: the call and the port of the row reach New connection, user DB the call """

    def table(self, rows):
        return NS(tree=NS(set=lambda iid, col: rows[iid][col]))

    def test_table_calls_connect_with_port_and_userdb(self):
        from gui.routing import node_menu
        m = Manager()
        win = main(m)
        entries = node_menu.table_calls(win, self.table({'r1': {'call': 'MD2ABC-7', 'port': '3'}}), 'call', 'port')
        keys = [e[1] for e in entries]
        self.assertEqual(keys, ['cm_connect', 'rm_open_userdb'])
        with local(), mock.patch('gui.netmap.open.connect_dialog', lambda w, call, port: m.calls.append(
                ('connect', call, port)) or True):
            entries[0][2]('r1')
        entries[1][2]('r1')
        self.assertEqual(m.calls, [('connect', 'MD2ABC-7', 3), ('userdb', 'MD2ABC-7')])

    def test_alias_and_empty_rows(self):
        from gui.routing import node_menu
        entries = node_menu.table_calls(main(Manager()), self.table({}), 'node')
        with local():
            self.assertTrue(entries[0][3]({'node': 'DBX:MD3NOD-2'}))
            self.assertFalse(entries[0][3]({'node': ''}))
        with remote('viewer')[0], remote('viewer')[1]:
            self.assertFalse(entries[0][3]({'node': 'MD3NOD'}))             # a remote viewer: greyed

    def test_destination_menus_have_both(self):
        from gui.routing import node_menu
        win = NS(toplevel_manager=Manager(), check_route=lambda c: None, show=lambda *a, **k: None,
                 monitor_node=lambda c: None, station_monitor=lambda c: None)
        with mock.patch.object(node_menu, 'l4_row_entries', lambda *a, **k: []), \
                mock.patch.object(node_menu, 'l4_choice', lambda w: ((), {})):
            rows = [e[1] for e in node_menu.row_entries(win, tr) if len(e) > 1]
            objs = [e[1] for e in node_menu.object_entries(win, 'MD3NOD') if len(e) > 1]
        for keys in (rows, objs):
            self.assertIn('cm_connect', keys)
            self.assertEqual(keys.count('rm_open_userdb'), 1)

    def test_routing_menus_translate_cm(self):
        import inspect
        from gui.routing import common, tab_network
        self.assertIn("'cm_'", inspect.getsource(common.SortableTree.row_menu))
        self.assertIn("'cm_')", inspect.getsource(tab_network))


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class TestStatisticsTable(unittest.TestCase):
    def setUp(self):
        import tkinter as tk
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no Tk: {ex}')
        self.root.withdraw()
        self.addCleanup(self.root.destroy)

    def test_call_table_has_userdb(self):
        from gui.plots.statistic.panels import TablePanel
        from gui.plots.statistic.window import StatWindow
        m = Manager()
        fake = NS(_root_win=main(m))
        panel = TablePanel(self.root, {'id': 't', 'title_key': 'x', 'columns': [
            {'id': 'call', 'title_key': 'call', 'unit': 'text'}]}, tr, call_actions=StatWindow._call_actions(fake))
        panel.set_data(NS(rows=[['MD2ABC-7']], total=None))
        self.assertTrue(cm.has_call_menu(panel.tree.tree))
        lines = panel.tree.menu.lines('0', 'call')
        hit = [p for _k, lab, _e, p in lines if lab == panel.tree._getTabStr('rm_open_userdb')]
        self.assertEqual(len(hit), 1)
        hit[0][0](hit[0][1])
        self.assertEqual(m.calls, [('userdb', 'MD2ABC-7')])


if __name__ == '__main__':
    unittest.main()
