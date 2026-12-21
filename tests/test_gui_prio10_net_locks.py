import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""PRIO 10 P10-3/P10-4 (sketch DEV-GUI/berichte/SKIZZE_PRIO10_SPERREN.md §2d): lock marks on the link edges of
the routing net view, line 'Sperren' in the router box of the system schema, double-click -> routing window,
tab Destinations sorted by locks. Data: snapshot part 'locks' of DEV-NetRom (core/routing/locks.py)."""
import unittest
from types import SimpleNamespace as NS

from core.routing.locks import build
from fnc.str_fnc import get_strTab
from gui.routing.topology import build_network, mark_link_locks
from gui.schema import model as m
from gui.schema import sources as src

PEERS = [{'call': 'MD1TES-7', 'no_export_via': ['MD2XYZ-3'], 'no_transit_with': ['TEST01-1']},
         {'call': 'MD2XYZ-3', 'lock_export_all': True},
         {'call': 'TEST01-1'},
         {'call': 'TEST02-1'}]


class Check:
    cfg = {'blocked': [('TEST03-1', 'TEST02-1')]}
    pairs = {}


def locks():
    return build(PEERS, check=Check())


def snap():
    return {'status': {'node_call': 'MD1TES'},
            'peers': [{'call': p['call'], 'typ': 'I', 'link_state': 'up', 'enabled': True} for p in PEERS],
            'nodes': [], 'locks': locks()}


class TestNetEdges(unittest.TestCase):
    def test_marks_on_the_link_edges(self):
        s = snap()
        net = mark_link_locks(build_network(s), s['locks'])
        marks = {e.b: e.lock for e in net.edges if e.kind == 'link'}
        self.assertEqual(marks['MD1TES-7'], 'E< T')        # export filter over MD2XYZ-3, transit with TEST01-1
        self.assertEqual(marks['MD2XYZ-3'], 'E< E>')       # auto link: export all, both directions
        self.assertEqual(marks['TEST01-1'], 'T')           # other side of the transit lock
        self.assertEqual(marks['TEST02-1'], '')            # R1 (blocked way) belongs to the destination edge

    def test_without_locks(self):
        s = snap()
        for value in (None, {}, 'garbage'):
            net = mark_link_locks(build_network(s), value)
            self.assertEqual({e.lock for e in net.edges}, {''}, value)


class TestRouterBox(unittest.TestCase):
    def test_counts(self):
        self.assertEqual(src.lock_counts(locks()), {'E': 2, 'T': 1, 'R': 1, 'P': 0})
        self.assertIsNone(src.lock_counts(None))
        self.assertEqual(src.lock_counts({'entries': [None, {'kind': 'x'}]}), {'E': 0, 'T': 0, 'R': 0, 'P': 0})

    def test_wanted_part(self):
        self.assertIn('locks', src.ROUTING_PARTS)

    def _router(self, lock_counts):
        inp = {'ts': 1.0, 'router': {'enabled': True, 'links': 2, 'links_up': 2, 'nodes': 5, 'circuits': 0,
                                     'locks': lock_counts}}
        return m.build_view(inp).nodes['router']

    def test_line_only_with_locks(self):
        node = self._router({'E': 2, 'T': 1, 'R': 3, 'P': 0})
        self.assertEqual(node.lines[-1], 'sy_locks E2 T1 R3')
        self.assertIn('sy_locks_hint', node.notes)
        self.assertEqual(node.state, m.OK)                  # locks are information, not a fault
        for empty in (None, {'E': 0, 'T': 0, 'R': 0, 'P': 0}, 'x'):
            node = self._router(empty)
            self.assertEqual(len(node.lines), 3, empty)
            self.assertEqual(node.notes, [], empty)

    def test_texts(self):
        for key in ('sy_locks', 'sy_locks_hint'):
            texts = [get_strTab(key, lang) for lang in (0, 1, 2)]
            self.assertTrue(all(t and t != key for t in texts), key)
            self.assertEqual(len(set(texts)), 3, key)


class TestDoubleClick(unittest.TestCase):
    def _open(self, node_id, compact=False):
        from gui.schema.frame import SystemSchemaFrame
        calls = []
        manager = NS(open_RoutingTab_win=lambda *a, **k: calls.append((a, k)))
        frame = NS(_gui_root=NS(toplevel_manager=manager), _compact=compact)
        SystemSchemaFrame._on_open(frame, node_id)
        return calls

    def test_router_opens_destinations_sorted_by_locks(self):
        self.assertEqual(self._open('router'), [(('operation', 'nodes'), {'sort': 'locks'})])

    def test_other_boxes_and_compact_view(self):
        self.assertEqual(self._open('digi'), [])
        self.assertEqual(self._open('router', compact=True), [])


class TestSortByLocks(unittest.TestCase):
    def setUp(self):
        import tkinter as tk
        try:
            self.root = tk.Tk()
        except tk.TclError:
            self.skipTest('Tk not available')
        self.root.withdraw()

    def tearDown(self):
        self.root.destroy()

    def test_locks_first_and_kept_on_refresh(self):
        from gui.routing.common import SortableTree
        tree = SortableTree(self.root, [('call', 'rt_col_call', 80, 'w'), ('locks', 'rt_col_locks', 70, 'center')])
        rows = [('A', ('TEST01-1', ''), ()), ('B', ('TEST02-1', 'R1'), ()), ('C', ('TEST03-1', 'P1'), ())]
        tree.set_rows(rows)
        tree.set_sort('locks', reverse=True)
        self.assertEqual(list(tree.tree.get_children('')), ['B', 'C', 'A'])
        tree.set_rows(rows + [('D', ('MD1TES-7', 'R2 P1'), ())])
        self.assertEqual(list(tree.tree.get_children(''))[-1], 'A')


if __name__ == '__main__':
    unittest.main()
