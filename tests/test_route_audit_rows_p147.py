import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""TW-P147-5 / -8 (route audit at the load factors of PRIO 131): the route table of a real ConnHistory (live x1:
120 609 connections over 99 stations) was 475 KB at x20 stations - over the wire bound, a remote window lost its
connection; drawn at once it held the Tk thread 300 ms.

  * stats.cached gives a net client the newest rows that fit into NET_BUDGET of the result bound, rows_total
    says how many there are; a local client gets every row (export)
  * the GUI keeps rows_total (on the Table it builds), the status line says 'newest n of m'
  * the window puts the rows into the Tk table ROWS_CHUNK at a time, one chunk per Tk round
Calls MD<n>xxx; the Tk parts need a display."""
import tkinter as tk
import unittest
from types import SimpleNamespace
from unittest import mock

import core.statistics.stats_ui_port as sp
from core.statistics.types import Table
from core.ui_port import wire
from core.ui_port.clients import registry
from core.ui_port.queries import RESULT_MAX_BYTES
from gui.plots.statistic.facade_hub import from_plain


def route_rows(n):
    """ rows of the route table as the provider gives them (newest first) """
    return [[f'1|MD{i % 9 + 1}{i:04X}|MD9DIG', f'MD{i % 9 + 1}{i:04X}', ['MD9DIG'], 'PORT1', 1.8e9 - i, 1.8e9 - i,
             i % 7, i % 5, 71.4] for i in range(n)]


def size(value) -> int:
    return len(wire.dumps(value).encode('utf-8'))


class NetRows(unittest.TestCase):
    def test_big_table_cut_newest_first(self):
        rows = route_rows(6000)
        value = Table('routes', rows).to_dict()
        self.assertGreater(size(value), RESULT_MAX_BYTES)
        got = sp._net_rows(value)
        self.assertLessEqual(size(got), int(RESULT_MAX_BYTES * sp.NET_BUDGET))
        self.assertEqual(got['rows_total'], 6000)
        self.assertGreater(len(got['rows']), 1000)
        self.assertEqual(got['rows'], rows[:len(got['rows'])])         # only left out, never changed
        self.assertEqual(len(value['rows']), 6000)                      # the cached value stays whole

    def test_small_table_and_other_values_unchanged(self):
        value = Table('routes', route_rows(50)).to_dict()
        self.assertIs(sp._net_rows(value), value)
        for other in (None, [['MD2ABC', 1]], {'value': 1}, {'rows': 'x'}):
            self.assertIs(sp._net_rows(other), other)

    def test_from_net(self):
        core = SimpleNamespace()
        local = registry(core).register('local', 'admin')
        net = registry(core).register('net', 'admin')
        self.assertFalse(sp._from_net(core, None))
        self.assertFalse(sp._from_net(core, local.id))
        self.assertTrue(sp._from_net(core, net.id))
        self.assertTrue(sp._from_net(core, 'unknown-id'))               # fail-closed

    def test_cached_cuts_for_a_net_client_only(self):
        value = Table('routes', route_rows(6000))
        with mock.patch.object(sp, 'lookup', return_value=(value, False)):
            core = SimpleNamespace()
            net = registry(core).register('net', 'admin')
            local = registry(core).register('local', 'admin')
            far = sp._cached(core, 'routes', 'ax25_routes', {}, 30.0, client=net.id)
            here = sp._cached(core, 'routes', 'ax25_routes', {}, 30.0, client=local.id)
        self.assertEqual(far['value']['rows_total'], 6000)
        self.assertLess(len(far['value']['rows']), 6000)
        self.assertEqual(len(here['value']['rows']), 6000)
        self.assertNotIn('rows_total', here['value'])

    def test_gui_keeps_rows_total(self):
        table = from_plain('routes', dict(Table('routes', route_rows(3)).to_dict(), rows_total=900))
        self.assertEqual(table.rows_total, 900)
        self.assertIsNone(from_plain('routes', {'table_id': 'routes', 'rows': []}).rows_total)   # an older core


class _Tree:
    """ SortableTree stand-in: what the feed called """
    def __init__(self):
        self.calls = []

    def keep_only(self, iids):
        self.calls.append(('keep', len(list(iids))))

    def add_rows(self, rows, sort=True):
        self.calls.append(('add', len(rows), sort))


def stand_in():
    from gui.route_audit.window import RouteAuditWindow
    win = RouteAuditWindow.__new__(RouteAuditWindow)
    win._table = _Tree()
    win.later = []
    win.after = lambda ms, fnc: win.later.append((ms, fnc))
    return win


class Feed(unittest.TestCase):
    def rows(self, n):
        return [(i, [f'MD2{i:03X}'], ()) for i in range(n)]

    def run_all(self, win):
        while win.later:
            _ms, fnc = win.later.pop(0)
            fnc()

    def test_chunks_one_per_round_sort_at_the_end(self):
        from gui.route_audit import window as w
        win = stand_in()
        win._feed_rows(self.rows(w.ROWS_CHUNK * 3 + 7))
        self.assertEqual(win._table.calls, [('keep', w.ROWS_CHUNK * 3 + 7), ('add', w.ROWS_CHUNK, False)])
        self.assertEqual([ms for ms, _f in win.later], [w.CHUNK_GAP_MS])
        self.run_all(win)
        self.assertEqual(win._table.calls[2:], [('add', w.ROWS_CHUNK, False), ('add', w.ROWS_CHUNK, False),
                                                ('add', 7, True)])

    def test_small_table_at_once(self):
        win = stand_in()
        win._feed_rows(self.rows(5))
        self.assertEqual(win._table.calls, [('keep', 5), ('add', 5, True)])
        self.assertEqual(win.later, [])

    def test_newer_table_stops_the_old_feed(self):
        from gui.route_audit import window as w
        win = stand_in()
        win._feed_rows(self.rows(w.ROWS_CHUNK * 4))
        old = win.later.pop()
        win._feed_rows(self.rows(3))
        n = len(win._table.calls)
        old[1]()
        self.assertEqual(len(win._table.calls), n)                      # nothing more of the old table

    def test_status_newest_of_all(self):
        from gui.route_audit import window as w
        win = stand_in()
        win._getTabStr = lambda key: {'ra_status': '{} routes', 'ra_status_cut': '{} of {}'}.get(key, key)
        win._pending, win.model, win._export_note = 0, None, ''
        win._status = SimpleNamespace(text='', configure=lambda text: setattr(win._status, 'text', text))
        win._rows, win._rows_total = [[]] * 40, 900
        win._update_status()
        self.assertEqual(win._status.text, '40 of 900')
        win._rows, win._rows_total = [[]] * 40, 0
        win._update_status()
        self.assertEqual(win._status.text, '40 routes')
        win._rows = [[]] * (w.ROWS_SHOWN + 5)
        win._update_status()
        self.assertEqual(win._status.text, f'{w.ROWS_SHOWN} of {w.ROWS_SHOWN + 5}')


class TreeChunks(unittest.TestCase):
    """ the real SortableTree: keep_only and add_rows give the same table as set_rows """

    def test_same_as_set_rows(self):
        try:
            root = tk.Tk()
        except tk.TclError as ex:
            raise unittest.SkipTest(f'no display: {ex}')
        root.withdraw()
        self.addCleanup(root.destroy)
        from gui.routing.common import SortableTree
        a, b = SortableTree(root, [('c', 'C', 60)]), SortableTree(root, [('c', 'C', 60)])
        for t in (a, b):
            t.set_rows([(i, [f'MD3{i:03X}'], ()) for i in range(10)])
            t.set_sort('c', reverse=True)
        rows = [(i, [f'MD4{i:03X}'], ()) for i in range(5, 20)]
        a.set_rows(rows)
        b.keep_only(r[0] for r in rows)
        b.add_rows(rows[:4], sort=False)
        b.add_rows(rows[4:], sort=True)
        self.assertEqual([a.tree.item(i, 'values') for i in a.tree.get_children()],
                         [b.tree.item(i, 'values') for i in b.tree.get_children()])
        self.assertEqual(len(b.tree.get_children()), 15)


if __name__ == '__main__':
    unittest.main()
