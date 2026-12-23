import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
""" Converse window, findings C1-C4 of the GUI review (GUI>KOORDINATION-243, KOORDINATION>CONVERSE-50):
C1 two quick adds/removes of admins or filters: the second built on the picture of up to 2 s before and the
first was lost; C2 the trace filter fell back to 'all' when its link left the 500-line buffer; C3 trace on/off
and closing raced in their threads, the trace could stay subscribed after the window closed; C4 a rate field
followed no config change after 'Apply'. Callsigns invented (MD<n>xxx). """
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from tests import test_converse_window_b as wb


class FakeEngine:
    def __init__(self):
        self.subs = []

    def trace_subscribe(self, cb):
        if cb not in self.subs:
            self.subs.append(cb)

    def trace_unsubscribe(self, cb):
        if cb in self.subs:
            self.subs.remove(cb)


class TestWindowR47(wb.TestWindowB):
    # only the tests of this class, not those of TestWindowB again
    test_navigation_and_channel_actions = None
    test_rights_and_protection = None
    test_trace_hides_user_texts_and_saves_hidden = None

    def opened(self):
        win = self.open()
        win._refresh()
        return win

    def test_c1_two_quick_admin_adds_keep_both(self):
        win = self.opened()
        for call in ('md1aaa', 'md1bbb'):          # no refresh in between: the picture still has no admin
            win._admin_call.insert(0, call)
            win._admin_add()
        self.assertTrue(self.pump(lambda: self.store['cfg']['admins'] == ['MD1AAA', 'MD1BBB']),
                        self.store['cfg']['admins'])
        win._refresh()
        tree = win._admins.tree
        for item in list(tree.get_children()):     # two quick removes: none comes back
            tree.selection_set(item)
            win._admin_del()
        self.assertTrue(self.pump(lambda: self.store['cfg']['admins'] == []), self.store['cfg']['admins'])

    def test_c1_two_quick_filter_adds_keep_both(self):
        # regression guard: the filters of the picture are the live list today, so this one was not lost
        # before; the window must not count on that
        win = self.opened()
        for word in ('spamwort', 'werbung'):
            win._f_value.insert(0, word)
            win._filter_add()
        self.assertTrue(self.pump(lambda: [f['value'] for f in self.store['cfg']['guard']['filters']]
                                  == ['spamwort', 'werbung']), self.store['cfg']['guard']['filters'])

    def test_c2_trace_filter_stays_when_the_link_leaves_the_buffer(self):
        win = self.opened()
        win._trace.links = lambda: ['md2nod']
        win._trace_tick()
        win._trace_link.current(1)
        win._trace_pick()
        self.assertEqual(win._trace_filter(), 'md2nod')
        win._trace.links = lambda: []               # its lines left the buffer
        win._trace_tick()
        self.assertEqual(win._trace_filter(), 'md2nod')
        self.assertEqual(win._trace_link.get(), 'md2nod')
        win._trace_link.current(0)
        win._trace_pick()
        self.assertEqual(win._trace_filter(), '')

    def test_c3_trace_switch_and_close_in_any_thread_order(self):
        win = self.opened()
        engine = FakeEngine()
        win._conv = lambda: SimpleNamespace(engine=engine)
        pending = []

        class Held:                                 # the window's threads, run later in any order
            def __init__(self, target=None, **_kw):
                self.target = target

            def start(self):
                pending.append(self.target)

        with patch('gui.converse_win.window.threading.Thread', Held):
            for on in (True, False, True):
                win._trace_on.set(on)
                win._trace_switch()
            for run in pending[-1:] + pending[:-1]:     # the last one started ran first
                run()
            self.assertEqual(engine.subs, [win._trace.add])     # the last switch (on) wins
            del pending[:]
            win._trace_on.set(False)
            win._trace_switch()
            win._trace_on.set(True)
            win._trace_switch()
            win.destroy_win()                       # closed while a subscribe is still on its way
            for run in pending[-1:] + pending[:-1]:
                run()
        self.assertEqual(engine.subs, [])

    def test_c4_rate_field_follows_the_config_after_apply(self):
        win = self.opened()
        win._rate_vars['rate_user'].set('33')
        win._rates_apply()
        self.assertTrue(self.pump(lambda: self.store['cfg']['guard']['rate_user'] == 33))
        win._refresh()
        self.assertEqual(win._rate_vars['rate_user'].get(), '33')
        ok, _text = self.A.lc.set_guard_rules({'rate_user': 44}, None, who='MD1SYS')   # e.g. by /guard
        self.assertTrue(ok)
        self.assertTrue(self.pump(lambda: (win._refresh() or True) and win._rate_vars['rate_user'].get() == '44'),
                        win._rate_vars['rate_user'].get())


if __name__ == '__main__':
    unittest.main()
