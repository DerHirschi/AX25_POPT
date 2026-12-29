""" PRP-101 (GUI-269): routing_window.l4_calls / own_station_calls never wait in the Tk thread - the query goes out
without waiting (QueryCache.prime), until its answer the L4 row entry is a submenu read when it opens. Without an
async way (stand-ins) the old synchronous read stays. """
import unittest

from gui.guiMain.ui_query_cache import QueryCache
from gui.routing import node_menu
from gui.routing.routing_window import RoutingWindow
from gui.gui_classes.row_menu_model import sub_entries

ANSWER = {'calls': ['MD1ABC', 'MD1ABC-5'], 'node': 'MD1ABC-5', 'sysop': 'MD1ABC'}


def _window(async_way=True):
    win = RoutingWindow.__new__(RoutingWindow)
    win.waited, win.pending = [], {}

    def ask(name, default, **_args):
        win.waited.append(name)                     # a synchronous ask: the Tk thread waits for the core
        return ANSWER if name == 'routing.l4_calls' else ['MD1ABC']

    def ask_async(name, _args, done):
        win.pending[name] = done
        return len(win.pending)
    win._ports_cache = QueryCache(ask, ask_async if async_way else None, lambda _t: None)
    return win


def _subs(entries):
    """ the labels of the L4 submenu as it reads when it opens """
    return [ent[1] for ent in sub_entries(entries[0][2])]


class TestL4CallsAsync(unittest.TestCase):
    def test_no_wait_then_the_answer(self):
        win = _window()
        info = win.l4_calls()
        self.assertEqual(win.waited, [], 'no synchronous ask in the Tk thread')
        self.assertTrue(info['pending'])
        self.assertEqual(set(win.pending), {'routing.l4_calls', 'routing.stations'})
        entries = node_menu.l4_row_entries(win, lambda k: k)
        self.assertEqual(entries[0][0], 'cascade', 'read again when the menu opens')
        self.assertEqual(_subs(entries), [], 'empty (greyed) while no call came')
        win.pending.pop('routing.l4_calls')(True, '', ANSWER)
        self.assertEqual(_subs(entries), ['MD1ABC (rt_l4_role_sysop)', 'MD1ABC-5 (rt_l4_role_node)'])
        info = win.l4_calls()
        self.assertNotIn('pending', info)
        self.assertEqual(info['calls'], ['MD1ABC', 'MD1ABC-5'])
        self.assertEqual(win.waited, [])

    def test_stand_in_without_async_reads_as_before(self):
        win = _window(async_way=False)
        self.assertEqual(win.l4_calls()['calls'], ['MD1ABC', 'MD1ABC-5'])
        self.assertEqual(win.waited, ['routing.l4_calls'], 'counter-check: without query_async the old way')
        entries = node_menu.l4_row_entries(win, lambda k: k)
        self.assertEqual(entries[0][0], 'cascade')                  # two calls: the submenu as in PRIO 165


if __name__ == '__main__':
    unittest.main()
