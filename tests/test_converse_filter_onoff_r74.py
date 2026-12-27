import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
""" R74 L4 (GUI audit R72, GUI-2-246): a protection filter of the converse window is switched off and on again
without deleting it - before only add and remove, on=False only by hand. The real window of
tests/test_converse_window_b with its store: "On/off" on the selected rule, the list shows "off", the others stay. """
import unittest

from gui.converse_win import model
from tests import test_converse_window_b as wb


class TestFilterOnOff(wb.TestWindowB):
    test_navigation_and_channel_actions = None
    test_rights_and_protection = None
    test_trace_hides_user_texts_and_saves_hidden = None

    def filters(self):
        return self.store['cfg']['guard']['filters']

    def test_switch_a_rule_off_and_on(self):
        win = self.open()
        win._refresh()
        for word in ('spamwort', 'werbung'):
            win._f_value.insert(0, word)
            win._filter_add()
        self.assertTrue(self.pump(lambda: len(self.filters()) == 2), self.filters())
        win._refresh()
        tree = win._filters.tree
        tree.selection_set(tree.get_children()[1])
        win._filter_toggle()
        self.assertTrue(self.pump(lambda: self.filters()[1].get('on') is False), self.filters())
        self.assertIs(self.filters()[0].get('on', True), True)                     # the other one stays on
        win._refresh()
        values = [tree.item(i, 'values') for i in tree.get_children()]
        self.assertEqual(values[1][-1], win._tr('cw_off'))
        self.assertEqual(values[0][-1], '')
        tree.selection_set(tree.get_children()[1])
        win._filter_toggle()
        self.assertTrue(self.pump(lambda: self.filters()[1].get('on') is True), self.filters())
        self.assertEqual([f['value'] for f in self.filters()], ['spamwort', 'werbung'])     # nothing deleted

    def test_without_a_selection_it_says_so(self):
        win = self.open()
        win._refresh()
        win._filter_toggle()
        self.assertEqual(win._action.cget('text'), win._tr('cw_select_member'))


class TestModel(unittest.TestCase):
    def test_filter_toggled(self):
        rules = [{'kind': 'word', 'value': 'a'}, {'kind': 'word', 'value': 'b', 'on': False}]
        self.assertEqual([r.get('on') for r in model.filter_toggled(rules, 0)], [False, False])
        self.assertEqual([r.get('on', True) for r in model.filter_toggled(rules, 1)], [True, True])
        self.assertNotIn('on', rules[0])                                           # a copy
        self.assertIsNone(model.filter_toggled(rules, 2))

    def test_text_in_all_languages(self):
        from fnc.str_fnc import get_strTab
        self.assertEqual(len({get_strTab('cw_filter_toggle', lang) for lang in range(11)} - {''}) >= 8, True)


if __name__ == '__main__':
    unittest.main()
