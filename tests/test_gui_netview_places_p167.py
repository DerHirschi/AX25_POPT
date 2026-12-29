import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""PRIO 167 (user 29.12., remote GUI on the big station): Netz › Netzübersicht, tab list, froze the GUI 17 s per
snapshot - not the drawing: every row asked the User-DB place over a blocking core_query (userdb.locations is
local_only, the remote core refuses it, and a refusal was not cached). Now the places of all rows are asked in
batches without waiting (core_query_async), a refusal is kept for POSITION_TTL, the answer shows the list again.
Table: tests/routing_shape.py x10 (calls MD<n>xxx); the facade answers 100 ms later like a slow remote core."""
import math
import os
import time
import unittest
from types import SimpleNamespace
from unittest import mock

import core.routing.routing_ui_port as rup
from routing_shape import make_engine, publish
from tests.display_ok import display_ok

LIST_MAX = 0.5          # s: one update_snapshot of the list (Tk thread) at x10
DELAY = 0.1             # s: the answer of the facade (remote core)
_SNAP = {}


def snapshot(factor):
    if factor not in _SNAP:
        from gui.routing.routing_window import RoutingWindow
        from gui.routing.tab_network import NetworkTab
        eng = make_engine(factor)
        publish(eng)
        parts = sorted({'status'} | set(NetworkTab.parts))
        _SNAP[factor] = RoutingWindow._as_snapshot(
            rup._routing_snapshot(SimpleNamespace(get_routing_engine=lambda: eng), parts))
    return _SNAP[factor]


class TestListDoesNotWait(unittest.TestCase):
    FACTOR = 10

    def setUp(self):
        if not display_ok():
            raise unittest.SkipTest('needs a display (xvfb-run)')
        import tkinter as tk
        from gui.routing import tab_network
        self.tk, self.mod = tk, tab_network
        self.root = tk.Tk()
        self.addCleanup(self.root.destroy)
        self.root.geometry('1200x800')
        self.asked = []
        self.ok = False

    def facade(self, _owner, name, done, **args):
        self.assertEqual(name, 'userdb.locations')
        self.assertLessEqual(len(args['calls']), self.mod.LOCATIONS_BATCH)
        self.asked.append(list(args['calls']))
        self.root.after(int(DELAY * 1000), lambda: done(self.ok, '' if self.ok else 'refused (local only)',
                                                         {c: [52.0, 11.0, 'JO52AA'] for c in args['calls']}
                                                         if self.ok else None))
        return len(self.asked)

    def blocking(self, *_a, **_k):
        raise AssertionError('the network tab waited for the core in the Tk thread')

    def pump(self, seconds):
        end = time.perf_counter() + seconds
        while time.perf_counter() < end:
            self.root.update()
            time.sleep(0.01)

    def run_tab(self):
        snap = snapshot(self.FACTOR)
        with mock.patch.object(self.mod.POPT_CFG, 'get_guiPARM_main_param_by_key', return_value=None), \
                mock.patch.object(self.mod, 'core_query_async', self.facade, create=True), \
                mock.patch.object(self.mod, 'core_query', self.blocking, create=True):
            tab = self.mod.NetworkTab(self.root, SimpleNamespace(own_station_calls=lambda: ['MD1ABC'], popt=None))
            tab.pack(fill='both', expand=True)
            self.root.update()
            tab._views.select(0)
            self.root.update()
            took = []
            for _round in range(2):
                tab.dirty = True
                t0 = time.perf_counter()
                tab.update_snapshot(snap)
                took.append(time.perf_counter() - t0)
                self.pump(DELAY + 0.3)
            return tab, snap, took

    def test_refused_places_list_fast_and_asked_once(self):
        tab, snap, took = self.run_tab()
        rows = len(tab._net.nodes)
        self.assertLess(max(took), LIST_MAX, took)
        keys = len({k for c in tab._net.nodes for k in (c, c.split('-')[0])})
        self.assertEqual(len(self.asked), math.ceil(keys / self.mod.LOCATIONS_BATCH))     # round 2: none
        self.assertGreater(rows, 1000)
        self.assertGreater(rows * DELAY, 5 * LIST_MAX)          # counter-check: asked per row it would hang
        self.assertEqual(tab._places_pending, set())
        first = tab._list.tree.get_children('')[0]
        self.assertEqual(tab._list.tree.set(first, 'loc'), tab._getTabStr('rt_no_location'))
        self.assertEqual(len(snap['nodes']), sum(1 for n in tab._net.nodes.values() if n.kind == 'dest'))

    def test_answered_places_shown_after_the_answer(self):
        self.ok = True
        tab, _snap, took = self.run_tab()
        self.assertLess(max(took), LIST_MAX, took)
        first = tab._list.tree.get_children('')[0]
        self.assertEqual(tab._list.tree.set(first, 'loc'), 'JO52AA')


class _Tab:
    def __init__(self, parts):
        self.parts, self.dirty, self.shown = parts, False, []

    def update_snapshot(self, snap):
        self.shown.append(snap['time'])


def _window(tabs):
    from gui.routing.routing_window import RoutingWindow
    win = RoutingWindow.__new__(RoutingWindow)
    win._tabs, win._kept_snaps, win._tab_snap_time, win._pending_select = tabs, {}, {}, {}
    win._next_data, win.snap, win._failed_said = 5.0, None, False
    win._snap_diag = lambda: SimpleNamespace(shown=lambda *a: None, empty=lambda *a: None, missing=lambda *a: None)
    win._pace = lambda _s: None
    return win


class TestKeptSnapshots(unittest.TestCase):
    """ PRIO 167 (user): a tab switch draws at once from a kept snapshot; the first ask holds every tab's parts """
    def test_switch_draws_from_kept_without_asking(self):
        net, links = _Tab(('nodes', 'peers')), _Tab(('peers',))
        win = _window({('network', 'net'): net, ('operation', 'links'): links})
        self.assertEqual(win.all_parts(), {'status', 'nodes', 'peers'})
        both = {'time': 1.0, 'parts': frozenset({'status', 'nodes', 'peers'})}
        win._show_snapshot(links, both)                     # the first ask (all parts), shown on links
        newer = {'time': 2.0, 'parts': frozenset({'status', 'peers'})}
        win._show_snapshot(links, newer)
        self.assertTrue(win._show_kept(net))                # the switch: all parts kept, no ask needed
        self.assertEqual(net.shown, [1.0])
        self.assertEqual(win._next_data, 0.0)               # and the fresh one asked at once
        self.assertTrue(win._show_kept(links) is False)     # it shows the newest already
        self.assertEqual(links.shown, [1.0, 2.0])

    def test_kept_sets_bounded(self):
        from gui.routing import routing_window as rw
        win = _window({})
        for i in range(rw.KEPT_SNAPS + 5):
            win._keep({'time': float(i), 'parts': frozenset({f'p{i}'})})
        self.assertEqual(len(win._kept_snaps), rw.KEPT_SNAPS)
        self.assertNotIn(frozenset({'p0'}), win._kept_snaps)


if __name__ == '__main__':
    unittest.main()
