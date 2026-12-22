"""
PRIO 67 stage 2 (DEV-Security): right-click actions of the security window tables. A menu copies, opens,
filters or shows - nothing bans, deletes or sends; masked hosts get no address action. RFC 5737 addresses.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import unittest

from gui.security import row_menus as rmenu
from tests.test_security_gui import TestWindow


class TestHelpers(unittest.TestCase):
    def test_host_of(self):
        self.assertEqual(rmenu.host_of('192.0.2.7'), '192.0.2.7')
        self.assertEqual(rmenu.host_of(' 192.0.2.7/32 '), '192.0.2.7')
        self.assertEqual(rmenu.host_of('2001:db8::1'), '2001:db8::1')
        for shown in ('192.0.2.0/24', 'host-1a2b3c', '–', '', None, 'MD2ABC'):
            self.assertEqual(rmenu.host_of(shown), '', shown)

    def test_masked_host_has_no_address_action(self):
        self.assertFalse(rmenu.has_host({'ip': 'host-1a2b3c'}))
        self.assertFalse(rmenu.has_host({'ip': '–'}))
        self.assertTrue(rmenu.has_host({'ip': '198.51.100.4'}))

    def test_is_call(self):
        self.assertTrue(rmenu.is_call('MD2ABC-7'))
        for shown in ('', '–', '*', 'two words'):
            self.assertFalse(rmenu.is_call(shown), shown)

    def test_rule_of_kind_label(self):
        from gui.security import model
        label = f"{model.GROUP_SYMBOL.get(model.group_of('crc_error'), '·')} {model.kind_label('crc_error')}"
        self.assertEqual(rmenu.rule_of_kind_label(label), 'axip_garbage')
        self.assertEqual(rmenu.rule_of_kind_label(model.kind_label('crc_error')), 'axip_garbage')
        self.assertEqual(rmenu.rule_of_kind_label('· something else'), '')
        self.assertEqual(rmenu.rule_of_kind_label(''), '')

    def test_no_dangerous_entries(self):
        """ user rule: nothing in the menus sends, deletes or bans directly ('Ban this IP …' opens the form) """
        import inspect
        src = inspect.getsource(rmenu)
        for word in ('admin.', '.ban(', '.unban(', '.delete', '.remove(', '.send('):
            self.assertNotIn(word, src, word)


class TestWindowMenus(TestWindow):
    def _labels(self, tree, iid, column=''):
        from gui.gui_classes.guiCL_row_menu import menu_of
        menu = menu_of(tree.tree, create=False)
        self.assertIsNotNone(menu)
        return {label: (enabled, payload) for kind, label, enabled, payload in menu.lines(iid, column)
                if kind != 'sep'}

    def test_every_table_has_a_menu(self):
        from gui.gui_classes.guiCL_row_menu import menu_of
        from gui.routing.common import SortableTree
        for key in ('overview', 'bans', 'calls', 'owncalls', 'events', 'traffic', 'audit', 'notices', 'rules',
                    'stats'):
            tab = self.win.tabs.get(key)
            if tab is None:
                continue
            for name, obj in vars(tab).items():
                if isinstance(obj, SortableTree):
                    self.assertIsNotNone(menu_of(obj.tree, create=False), f'{key}.{name}')

    def test_events_row_rule_and_service(self):
        from gui.security.model import tr
        self.win.show('events')
        tab = self.win.tabs['events']
        self.assertTrue(self.wait(lambda: len(tab._tree.tree.get_children()) >= 1))
        iid = tab._tree.tree.get_children()[0]
        lines = self._labels(tab._tree, iid)
        for key in ('sec_menu_filter_ip', 'sec_menu_show_ban', 'sec_menu_ban_ip', 'sec_menu_events_service',
                    'sec_menu_rule_of_event'):
            self.assertTrue(lines[tr(key)][0], key)
        selection = tuple(tab._tree.tree.selection())
        callback, value = lines[tr('sec_menu_rule_of_event')][1]
        self.assertEqual(tuple(tab._tree.tree.selection()), selection)    # building the menu selects nothing
        callback(value)
        rules = self.win.tabs['rules']
        self.assertIs(self.win.visible_tab(), rules)
        self.assertTrue(self.wait(lambda: rules._rules.tree.selection() == ('axip_garbage',)))

    def test_service_filter_from_traffic(self):
        from gui.security.model import tr
        self.win.show('events')
        callback = rmenu.events_of_service(self.win, None, of_iid=lambda i: i.split('|', 1)[0])[2]
        callback('axip|1')
        self.assertEqual(self.win.tabs['events']._service.get(), 'axip')
        self.assertTrue(tr('sec_menu_events_service'))


del TestWindow          # the imported base class runs in its own module


if __name__ == '__main__':
    unittest.main()
