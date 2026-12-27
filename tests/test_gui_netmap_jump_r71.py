import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""PRIO 101 R71 (N177) B1/B2: 'im Lagebild zeigen' and Netz > Netz-Lagebild -
  * gui.netmap.open.show_in_lagebild(owner, call): the route audit on the Lagebild frame with call marked
    ('ALIAS:CALL' -> CALL); without a main window or when the audit throws: None, never raises;
  * the menu bar has Netz > Netz-Lagebild (action net_lagebild, module node) - no own window, the audit;
  * the entry in the MH window tables, the routing menus (gui/routing/node_menu.py, agreed with DEV-GUI) and the
    route table of the audit; greyed when net.graph is not in this core;
  * in the audit window the route target opens its own Lagebild frame with the surroundings of the call.
Counter checks: an empty call opens the frame without changing its filter; no helper, no error.
Invented calls only."""
import unittest
from types import SimpleNamespace
from unittest import mock

from gui.netmap import open as nm_open
import tests.test_route_audit_take_r7 as _take


class _Audit:
    def __init__(self, fail=False):
        self.shown = []
        self.fail = fail

    def show_area(self, area, search=''):
        if self.fail:
            raise RuntimeError('broken')
        self.shown.append((area, search))
        return True


class _Manager:
    def __init__(self, audit):
        self.route_audit_win = audit
        self.opened = []

    def open_window(self, key):
        self.opened.append(key)


class TestHelper(unittest.TestCase):
    def main(self, fail=False):
        return SimpleNamespace(toplevel_manager=_Manager(_Audit(fail)))

    def test_opens_the_audit_on_the_lagebild(self):
        main = self.main()
        self.assertIs(nm_open.show_in_lagebild(main, 'NODE3:md3nod'), main.toplevel_manager.route_audit_win)
        self.assertEqual(main.toplevel_manager.opened, ['route_audit'])
        self.assertEqual(main.toplevel_manager.route_audit_win.shown, [('net_lagebild', 'MD3NOD')])

    def test_from_a_window_that_knows_the_main_window(self):
        main = self.main()
        child = SimpleNamespace(_root_win=main)
        from gui.guiMain.ui_access import ROOT_ATTRS
        if '_root_win' not in ROOT_ATTRS:
            self.skipTest('ROOT_ATTRS without _root_win')
        nm_open.show_in_lagebild(child, 'MD3NOD')
        self.assertEqual(main.toplevel_manager.route_audit_win.shown, [('net_lagebild', 'MD3NOD')])

    def test_counter_check_never_raises(self):
        self.assertIsNone(nm_open.show_in_lagebild(SimpleNamespace(), 'MD3NOD'))      # no main window
        self.assertIsNone(nm_open.show_in_lagebild(None, 'MD3NOD'))
        main = self.main(fail=True)
        with self.assertLogs('PoPT', 'WARNING'):
            nm_open.show_in_lagebild(main, 'MD3NOD')                                     # the audit throws

    def test_menu_entry_netz_lagebild(self):
        from gui.guiMain import menubar_model
        from gui import gui_modules
        found = [(head, label) for head, label, action, _acc in menubar_model.entries() if action == 'net_lagebild']
        self.assertEqual(found, [('mb_network', 'nm_nav_lagebild')])
        menu = gui_modules.OWNER['menu']
        self.assertEqual(menu['net_lagebild'], 'node')


class TestRoutingMenu(unittest.TestCase):
    def window(self):
        return SimpleNamespace(own_station_calls=lambda: ['MD1OWN'], toplevel_manager=_Manager(_Audit()))

    def test_row_and_object_entries(self):
        from gui.routing import node_menu
        win = self.window()
        # the enable check of a row entry runs when the menu opens: inside the patch as well (outside it asked the
        # real has_query('net.graph'), True only when another test had imported core.netgraph.netgraph_ui_port)
        with mock.patch.object(nm_open, 'lagebild_available', return_value=True):
            rows = node_menu.row_entries(win, lambda k: k)
            objs = node_menu.object_entries(win, 'MD3NOD')
            row = next(e for e in rows if e[1:2] == ('rm_show_lagebild',))
            self.assertTrue(row[3]({}))
        row[2]('MD3NOD')
        obj = next(e for e in objs if e[1:2] == ('rm_show_lagebild',))
        obj[2]()
        self.assertEqual(win.toplevel_manager.route_audit_win.shown, [('net_lagebild', 'MD3NOD')] * 2)

    def test_counter_check_greyed_without_net_graph(self):
        from gui.routing import node_menu
        win = self.window()
        with mock.patch.object(nm_open, 'lagebild_available', return_value=False):
            row = next(e for e in node_menu.row_entries(win, lambda k: k) if e[1:2] == ('rm_show_lagebild',))
            obj = next(e for e in node_menu.object_entries(win, 'MD3NOD') if e[1:2] == ('rm_show_lagebild',))
            self.assertFalse(row[3]({}))
        self.assertIsNone(obj[2])
        with mock.patch.object(nm_open, 'show_in_lagebild', side_effect=RuntimeError('x')):
            row[2]('MD3NOD')                                     # never raises


class RouteAuditJump(_take.TakeTest):
    for _n in [n for n in dir(_take.TakeTest) if n.startswith('test_')]:
        locals()[_n] = None                     # the parent's tests run in their own module
    del _n

    def test_route_target_in_the_own_lagebild(self):
        tree = self.win._table.tree
        tree.insert('', 'end', iid='r71', values=['NODE3:MD3NOD'] + [''] * (len(tree.cget('columns')) - 1))
        with mock.patch.object(nm_open, 'lagebild_available', return_value=True):
            labels = [line[1] for line in self.win._table.menu.lines('r71')]
        self.assertIn(self.win._getTabStr('rm_show_lagebild'), labels)
        self.win._show_in_lagebild('r71')
        self.root.update()
        self.assertEqual(self.win._nav.selection(), ('net_lagebild',))
        frame = self.win._net_frames['net_lagebild']
        self.assertEqual((frame.dest_var.get(), frame.near_var.get()), ('MD3NOD', 'MD3NOD'))

    def test_bbs_findings_reach_the_fwd_frame(self):
        # R71 C4: counted from the audit's open suggestions of kind 'bbs' by params['box']; hidden ones not
        sug = lambda kind, box: SimpleNamespace(kind=kind, params={'box': box, 'partner': ''})
        self.win._sug = {'open': [sug('bbs', 'MD2BBS'), sug('bbs', 'md2bbs'), sug('bbs', ''), sug('ax25', 'MD2BBS')],
                         'hidden': [sug('bbs', 'MD3BBS')]}
        self.assertEqual(self.win._bbs_findings(), (3, {'MD2BBS': 2}))
        self.assertTrue(self.win.show_area('net_fwd'))
        frame = self.win._net_frames['net_fwd']
        self.assertEqual(frame.findings, (3, {'MD2BBS': 2}))
        with mock.patch.object(self.win, 'show_area') as show:
            frame.to_findings()
        show.assert_called_once_with('suggestions')


class TestQueueColumn(unittest.TestCase):
    def test_queue_text(self):
        import time
        from gui.netmap.frames import _queue_text
        self.assertEqual(_queue_text({'n': 3, 'oldest': time.time() - 7200}), '3 (2.0 h)')
        self.assertEqual(_queue_text({'n': 0, 'oldest': None}), '0')
        self.assertEqual(_queue_text(None), '-')                  # a BBS before 02597d8e9
        self.assertEqual(_queue_text({'n': 'x'}), '-')


if __name__ == '__main__':
    unittest.main()
